"""Application commands and one local background dispatcher; no HTTP imports."""
from pathlib import Path
from sqlite3 import Error as SQLiteError
import threading
import logging
import uuid

from harness.contracts import TaskConflict
from harness.workspace_store import WorkspaceStore
from harness.ownership import WorkspaceBusy
from .rolling_execution import RollingExecution
from .effective_workspace import EffectiveWorkspace
from .workspace_state import current_service_date, operating_workspace_id
from .task_executor import TaskExecutor
from .input_revision import UNCHANGED, revised_request
from .execution_checkpoints import (DISPATCH_VERSION, inspect_execution, locate_execution,
                                    read_owned_execution, recovery_position)

logger=logging.getLogger(__name__)


class DispatchService:
    def __init__(self,store,root,baseline_factory,engine_factory,session_owned,*,short_memory_reader=None):
        self.store,self.root=store,Path(root)
        self.baseline_factory,self.engine_factory,self.session_owned=baseline_factory,engine_factory,session_owned
        self._lock=threading.RLock()
        self._wake,self._shutdown=threading.Event(),threading.Event()
        self._thread=None
        self._engine=None
        self._engine_lock=threading.Lock()
        self._execution_lock=threading.Lock()
        self._workspaces={}
        self.short_memory_reader=short_memory_reader
        self._memory=None
        # A cold service must not interpret a new request as approval to run
        # pre-existing queued input. Each service instance starts conservative;
        # approval on one instance never grants another instance automatic work.
        self._startup_pending = self.store.queued_task_ids()
        self._queue_review_tokens={}
        from harness.command_runtime import BackgroundCommands
        self.commands=BackgroundCommands(store,self.root,self._execute_command)

    def queue_command(self,owner,task_id,kind,*,command_key,**payload):
        task=self.store.read(owner,task_id)
        if kind not in ('resume','manual'):
            raise ValueError('不支持的后台命令')
        prior=self.commands.existing(owner,command_key,task_id,kind,payload)
        if prior is not None:return prior
        revision=payload.get('expected_revision')
        if isinstance(revision,bool) or not isinstance(revision,int):
            raise ValueError('后台命令须提供任务修订号')
        if revision!=task['revision']:raise TaskConflict('任务修订号已变化，请重新核对')
        if kind=='resume':
            review=self.recovery(owner,task_id)
            if not review['resume_allowed'] or review['expected_next_stage']!=payload.get('expected_next_stage'):
                raise TaskConflict('恢复节点与当前摘要不一致，请重新核对')
        else:
            if task['state'] not in ('needs_manual','awaiting_confirmation'):
                raise TaskConflict('任务当前不接收人工方案')
            from .manual_timetable import HumanTimetable
            HumanTimetable.model_validate(payload.get('proposal'))
        return self._schedule_command(lambda:self.commands.submit(owner,task_id,command_key,kind,payload))

    def _schedule_command(self,create):
        with self._lock:
            if self._shutdown.is_set() and self._thread and self._thread.is_alive():
                raise TaskConflict('后台服务正在停止，请等待退出后重新核对')
            row=create()
            try:self.start()
            except Exception:
                logger.exception('后台命令已持久登记，工作线程启动未确认；返回当前回执')
                row=self.commands.store.read(row['owner'],row['id'])
            self.notify()
            return row

    def _execute_command(self,command):
        kind,owner,task_id,payload=(command[key] for key in ('kind','owner','task_id','payload'))
        if kind=='resume':
            task = self.resume(owner, task_id, **payload)
            if task['state'] == 'recovery_pending':
                raise TaskConflict('恢复执行再次中断，请核对最新恢复摘要后登记新命令')
            return {'task':task}
        # The existing proposal ledger supplies a second idempotency boundary
        # when a caller explicitly continues an interrupted manual validation.
        from harness.command_runtime import CommandInterrupted
        from .execution_control import ExecutionControlError
        try:
            return {'proposal':self.submit_manual(owner,task_id,command_key=command['command_key'],**payload)}
        except (ExecutionControlError, SQLiteError, WorkspaceBusy, OSError) as error:
            raise CommandInterrupted('人工核验运行中断；请核对原提案后显式继续：'+str(error)) from error

    def command_history(self,owner,task_id):
        return self.commands.inspect(owner,task_id)

    def command_detail(self, owner, task_id, command_id):
        command = self.commands.store.read(owner, command_id)
        if command['task_id'] != task_id:
            raise KeyError('命令不属于此任务')
        return self.commands.inspect_command(command)

    def handoff(self, owner, task_id, *, run_id=None, full=False):
        from .operator_observations import read_handoff
        return read_handoff(self.store, self.root, owner, task_id, run_id=run_id, full=full)

    def retry_command(self,owner,task_id,command_id,*,command_revision,task_revision):
        task=self.store.read(owner,task_id)
        if task['state']=='terminated':raise TaskConflict('已终止任务不能继续后台命令')
        command=self.commands.store.read(owner,command_id)
        if command['task_id']!=task_id:raise KeyError('命令不属于此任务')
        if any(isinstance(value,bool) or not isinstance(value,int) for value in (command_revision,task_revision)):
            raise ValueError('须提供已核对的命令和任务修订号')
        if command['kind']=='resume' and command['payload']['expected_revision']!=task['revision']:
            raise TaskConflict('恢复任务已变化，请读取新的恢复摘要并登记新命令')
        return self._schedule_command(lambda:self.commands.retry(owner,command_id,
            command_revision=command_revision,task_revision=task_revision))

    def memory_service(self):
        with self._lock:
            if self._memory is None:
                from railway_agent.memory.service import MemoryService
                self._memory=MemoryService(self.store,short_reader=self.short_memory_reader,candidate_reader=self.candidate)
            return self._memory

    def memory_context(self,owner,task_id,*,query=None,include_knowledge=True):
        task=self.store.read(owner,task_id)
        return self.memory_service().context(owner,task['request']['user_input'] if query is None else query,session_id=task['session_id'],
            task=task,include_knowledge=include_knowledge,enabled=task['request'].get('enable_rag',True))

    def used_memory(self,owner,task_id):
        task=self.store.read(owner,task_id);packet=None
        if task['state'] in ('awaiting_confirmation','completed'):
            packet=self.candidate(owner,task_id).get('l2_result',{}).get('memory_context')
        elif task['run_id'] and 'rolling_request' not in task['request'] and task['request'].get('manual_proposal') is None:
            from .codec import decode_result
            view = inspect_execution(locate_execution(self.root, task))
            if view.state.get('outputs', {}).get('L2'):
                packet = decode_result('L2', view.state['outputs']['L2']).get('memory_context')
        latest=self.store.read(owner,task_id)
        if latest['revision']!=task['revision']:raise TaskConflict('读取记忆来源时任务已变化，请刷新')
        return {'status':'recorded' if packet is not None else 'not_recorded','context':packet,
                'task_revision':task['revision'],'run_id':task['run_id'],'input_version':task['input_version']}

    def workspace(self,workspace_id=None):
        current_id = operating_workspace_id(current_service_date())
        identifier = workspace_id or current_id
        with self._lock:
            if identifier not in self._workspaces:
                if identifier == current_id:
                    trains, stations = self.baseline_factory()
                else:
                    stored=WorkspaceStore(self.store).read(identifier)
                    trains,stations=stored['baseline']['trains'],stored['baseline']['stations']
                from datetime import date
                day=date.fromisoformat(identifier.split(':',1)[1]) if identifier.startswith('operating:') else None
                workspace=EffectiveWorkspace(self.store,self.root,trains,stations,workspace_id=identifier,service_date=day)
                workspace.initialize()
                self._workspaces[identifier]=workspace
            return self._workspaces[identifier]

    def submit(self,owner,session_id,request_key,user_input,*,objective=None,previous_card=None):
        if not self.session_owned(owner,session_id):raise KeyError('Owned conversation required')
        if not isinstance(user_input,str) or not user_input.strip() or len(user_input)>8000:
            raise ValueError('调度原文须为非空字符串且不超过8000字符')
        if objective not in (None,'min_total_delay','min_max_delay','min_avg_delay'):
            raise ValueError('不支持的优化目标')
        request={'user_input':user_input,'enable_rag':True}
        if objective:request['optimization_objective']=objective
        if previous_card:request['previous_accident_card']=previous_card
        workspace=self.workspace()
        return self._enqueue_task(owner,lambda:self.store.enqueue(owner=owner,session_id=session_id,
            workspace_id=workspace.id,request_key=request_key,request=request))

    def submit_rolling(self,owner,data,*,request_key,workspace_id=None):
        rolling = RollingExecution(self.workspace(workspace_id))
        return self._enqueue_task(owner, lambda: rolling.enqueue(owner, data, request_key=request_key))

    def _enqueue_task(self,owner,create):
        with self._lock:
            if self._shutdown.is_set() and self._thread and self._thread.is_alive():
                raise TaskConflict('后台服务正在停止，请等待退出后重新登记')
            task_id=create()
            if not self.wake_background():self.store.record_start_failure(owner,task_id)
            return self.describe_task(self.store.read(owner,task_id))

    def wake_background(self):
        """Wake queued work without turning an already committed action into 500."""
        with self._lock:
            if self._shutdown.is_set() and self._thread and self._thread.is_alive():
                return False
            try:
                self.start()
            except Exception:
                logger.exception('后台线程启动未确认；已持久登记的操作保持有效')
                return False
            finally:
                self.notify()
        return True

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():return
            self._shutdown.clear()
            try:
                self._thread=threading.Thread(target=self._loop,daemon=True,name='karail-dispatch-worker')
                self._thread.start()
            except Exception:
                if self._thread is None or not self._thread.is_alive():
                    self._thread=None
                    self.commands.close_pending('后台线程未能启动，命令尚未执行；请核对后重试')
                raise

    def notify(self):
        self._wake.set()

    def close(self,timeout=2):
        # Service shutdown is not user cancellation. A running computation keeps
        # its ownership until it returns, or is inspected after actual process exit.
        with self._lock:
            self._shutdown.set();self._wake.set();worker=self._thread
        if worker and worker.is_alive() and worker is not threading.current_thread():worker.join(timeout=timeout)
        if not worker or not worker.is_alive():self.commands.close_pending()

    def _executor(self,workspace,*,max_attempts=3):
        def bind(lease):
            from .stage_assembly import DispatchStages, bind_legacy_stages
            with self._engine_lock:
                if self._engine is None:
                    self._engine=self.engine_factory()
                stages=self._engine
            task=self.store.lease_result(lease)
            version = lease.identity.workspace_version
            def memory_provider():
                return self.memory_context(task['owner'], task['id'], include_knowledge=False)

            if isinstance(stages, DispatchStages):
                return stages.bind(workspace, version, memory_provider=memory_provider)
            return bind_legacy_stages(stages, workspace, version, memory_provider=memory_provider)

        return TaskExecutor(self.store,self.root,None,
            service_factory=bind, max_attempts=max_attempts, contract_version=DISPATCH_VERSION)

    def run_once(self):
        if not self._execution_lock.acquire(blocking=False):return None
        try:return self._run_once()
        finally:self._execution_lock.release()

    def _run_once(self):
        for head in self.store.ready_queue_heads():
            with self._lock:
                if head.task_id in self._startup_pending:
                    continue
            workspace = self.workspace(head.workspace_id)
            try:
                with workspace.guard() as guard:
                    self.store.recover_abandoned(guard)
                    lease = self.store.claim_next(guard, 'worker_' + uuid.uuid4().hex, expected_head=head)
                    if lease is not None:
                        return self._run_claimed(workspace, guard, lease)
            except WorkspaceBusy:
                continue
        return None

    def _run_claimed(self, workspace, guard, lease):
        if 'rolling_request' in lease.request:
            return RollingExecution(workspace).start_claimed(guard, lease)
        return self._executor(workspace).start_claimed(guard, lease, seconds=3600)

    def _loop(self):
        try:
            while not self._shutdown.is_set():
                try:
                    result=self.commands.run_next()
                    if result is None:result=self.run_once()
                except Exception:
                    logger.exception('后台调度或命令领取失败；未自动重跑已有执行')
                    result=None
                if result is None:
                    self._wake.wait(.5);self._wake.clear()
        finally:self.commands.close_pending()

    def candidate(self,owner,task_id):
        return self.candidate_record(owner,task_id)['candidate']

    def candidate_record(self,owner,task_id):
        from .candidates import candidate_digest, checkpoint_candidate
        task=self.store.read(owner,task_id)
        if task['state'] not in ('awaiting_confirmation','completed'):raise TaskConflict('任务没有可核对的已准入候选')
        candidate=checkpoint_candidate(self.root,task)
        latest=self.store.read(owner,task_id)
        if (latest['revision'],latest['run_id'])!=(task['revision'],task['run_id']):
            raise TaskConflict('读取候选期间任务已变化，请刷新')
        if candidate_digest(candidate) != task['summary'].get('candidate_sha256'):
            raise TaskConflict('检查点候选与任务台账的摘要不一致')
        return {'task':task,'candidate':candidate}

    def checked_plan(self,owner,session_id):
        tasks=self.store.list(owner,session_id=session_id)
        for task in reversed(tasks):
            if task['state'] not in ('awaiting_confirmation','completed'):continue
            candidate=self.candidate(owner,task['id'])
            l4=candidate['l4_result']
            if ((l4.get('validation_result') or {}).get('is_valid') is not True
                    or l4.get('policy_decision',{}).get('decision')!='accept'):continue
            text='读取已检查候选 '+task['id']+'（'+task['state']+'），本次不重新求解。\n'+l4.get('natural_language_plan','')
            return {'success':True,'mode':'light','ui_action':'render_chat','content':text,'chat_message':text,
                'task_id':task['id'],'candidate_sha256':task['summary'].get('candidate_sha256'),
                'answer_source':'persisted_checked_candidate',
                **{key:l4.get(key) for key in ('policy_decision','validation_result','explanation_admitted',
                    'explanation_validation','llm_response_type')}}
        return None

    def confirm(self,owner,task_id,**command):
        task=self.store.read(owner,task_id)
        result=self.workspace(task['workspace_id']).confirm(owner,task_id,**command)
        result=dict(result,background_ready=self.wake_background())
        return result

    def sync_confirmation(self, owner, task_id, *, expected_revision):
        task = self.store.read(owner, task_id)
        if task['state'] != 'completed' or task['revision'] != expected_revision:
            raise TaskConflict('已提交任务的回执状态已变化，请刷新')
        workspace = self.workspace(task['workspace_id'])
        receipt = workspace.read(task['summary']['committed_version'])
        return workspace.confirm(owner, task_id, expected_revision=expected_revision,
            candidate_sha256=task['summary']['candidate_sha256'], command_key=receipt['command_key'])

    def stop(self,owner,task_id):
        self.store.request_stop(owner,task_id)
        self.commands.cancel_pending(owner,task_id)
        return self.wake_background()

    def refresh(self, owner, session_id=None, *, ids_only=False):
        from harness.ownership import WorkspaceLock

        index = self.store.task_index(owner, session_id=session_id)
        for identifier in {t['workspace_id'] for t in index if t['state'] in ('running', 'stop_requested')}:
            try:
                with WorkspaceLock(self.root / 'locks', identifier).hold() as guard:
                    self.store.recover_abandoned(guard)
            except WorkspaceBusy:
                pass
        # Recovery changes state, never task identity. Read full rows only for detail callers.
        if ids_only:
            return [{'id': task['id']} for task in index]
        return [self.describe_task(task) for task in self.store.list(owner, session_id=session_id)]

    def describe_task(self,task):
        with self._lock:required=task['state']=='queued' and task['id'] in self._startup_pending
        return dict(task,queue_review_required=required,
            input_revision_supported='rolling_request' not in task['request'])

    def queue_review(self,owner,task_id):
        task=self.describe_task(self.store.read(owner,task_id))
        if task['state']!='queued':raise TaskConflict('任务已不在排队状态，请刷新')
        with self._lock:
            import secrets
            token=(self._queue_review_tokens.setdefault((task_id,task['revision']),secrets.token_hex(32))
                   if task['queue_review_required'] else None)
        return {'task_id':task_id,'revision':task['revision'],'review_token':token,'input_version':task['input_version'],
            'approval_required':task['queue_review_required'],'request':task['request'],
            'workspace_id':task['workspace_id'],'current_workspace_version':self.workspace(task['workspace_id']).read()['version'],
            'expected_first_stage':'snapshot' if 'rolling_request' in task['request'] else 'L1',
            'execution_basis':'领取执行时使用最新已确认运行图；仍按原队列顺序等待',
            'message':'服务冷启动前已有排队任务；核对输入后再明确继续，不自动执行'}

    def activate(self,owner,task_id,*,expected_revision=None,review_token=None):
        task=self.store.read(owner,task_id)
        if task['state']!='queued':raise TaskConflict('仅未开始的排队任务可登记执行')
        self.workspace(task['workspace_id'])
        with self._lock:
            if task_id in self._startup_pending:
                if (isinstance(expected_revision,bool) or not isinstance(expected_revision,int)
                        or not isinstance(review_token,str) or not review_token
                        or review_token!=self._queue_review_tokens.get((task_id,expected_revision))):
                    raise TaskConflict('须先读取本次服务的排队恢复摘要，再按该摘要继续')
                self.store.approve_queued_start(owner,task_id,expected_revision=expected_revision)
                self._startup_pending.discard(task_id)
                self._queue_review_tokens.pop((task_id,expected_revision),None)
            elif expected_revision is not None:
                if isinstance(expected_revision,bool) or not isinstance(expected_revision,int) or task['revision']!=expected_revision:
                    raise TaskConflict('排队任务修订号已变化，请刷新')
        if not self.wake_background():self.store.record_start_failure(owner,task_id)
        return self.describe_task(self.store.read(owner,task_id))

    def correct(self,owner,task_id,*,expected_revision,user_input,command_key,objective=UNCHANGED):
        task=self.store.read(owner,task_id)
        prior=self.store.correction_receipt(owner,task_id,command_key)
        if prior is not None:
            if (prior['request']['user_input']!=user_input or
                    (objective is not UNCHANGED and prior['request'].get('optimization_objective')!=objective)):
                raise TaskConflict('纠正命令标识已用于其他内容')
            return task
        request=revised_request(task,user_input,objective=objective)
        result=self.store.request_correction(owner=owner,task_id=task_id,expected_revision=expected_revision,
            request=request,command_key=command_key)
        self.notify()
        return result

    def manual_template(self,owner,task_id):
        from .manual_timetable import ManualTimetable
        task=self.store.read(owner,task_id)
        if task['state'] not in ('needs_manual','awaiting_confirmation'):raise TaskConflict('任务当前不接收人工方案')
        return {'task_revision':task['revision'],'workspace_version':task['workspace_version'],
            'template':ManualTimetable(self.workspace(task['workspace_id'])).template(task)}

    def submit_manual(self,owner,task_id,*,expected_revision,command_key,proposal):
        from .manual_timetable import ManualTimetable
        if isinstance(expected_revision,bool) or not isinstance(expected_revision,int):raise ValueError('人工方案须提供整数任务修订号')
        task=self.store.read(owner,task_id)
        return ManualTimetable(self.workspace(task['workspace_id'])).submit(owner,task_id,
            expected_revision=expected_revision,command_key=command_key,proposal=proposal)

    def manual_attempts(self,owner,task_id):
        from harness.proposal_store import ProposalStore
        return ProposalStore(self.store).list(owner,task_id)

    def revise(self,owner,task_id,*,expected_revision,user_input,objective=UNCHANGED):
        if not isinstance(user_input,str) or not user_input.strip() or len(user_input)>8000:
            raise ValueError('补充／纠正原文须为非空字符串且不超过8000字符')
        task=self.store.read(owner,task_id)
        if 'rolling_request' in task['request']:raise TaskConflict('滚动表单修订请终止后重新登记表单')
        workspace=self.workspace(task['workspace_id'])
        from .codec import decode_result
        view=None
        if task['request'].get('manual_proposal') is not None:
            from .manual_timetable import ManualTimetable
            source=ManualTimetable(workspace).source(task)
        else:view=inspect_execution(locate_execution(self.root, task))
        request=revised_request(task,user_input,objective=objective)
        if view is None:request['previous_accident_card']=source['card']
        elif view.state.get('outputs',{}).get('L1'):
            request['previous_accident_card']=decode_result('L1',view.state['outputs']['L1'])['accident_card'].model_dump(mode='json')
        with workspace.guard() as guard:
            self.store.revise_waiting(guard,owner=owner,task_id=task_id,expected_revision=expected_revision,
                request=request,reason='explicit_human_input_revision')
        self.notify()
        return self.store.read(owner,task_id)

    def execution(self, owner, task_id):
        return read_owned_execution(self.store, self.root, owner, task_id)

    def recovery(self,owner,task_id):
        task, checkpoint, view = self.execution(owner, task_id)
        current = checkpoint is not None and checkpoint.kind != 'manual' and (
            checkpoint.kind != 'dispatch' or not view.state or checkpoint.version == DISPATCH_VERSION)
        mode, next_stage = recovery_position(self.store, checkpoint, view)
        allowed = current and task['state'] == 'recovery_pending' and next_stage is not None
        if current and mode != 'missing_checkpoint' and task.get('pending_correction') and task['state']=='recovery_pending':
            next_stage,allowed='apply_correction',True
        review={'task_id':task_id,'revision':task['revision'],'state':task['state'],'identity':view.state.get('identity'),
                'next_nodes':list(view.next_nodes),'persisted_stages':list(view.state.get('outputs',{})),
                'interrupts':list(view.interrupts),'errors':list(view.errors),
                'workspace_version':task['workspace_version'],
                'pending_correction':task.get('pending_correction'),
                'resume_allowed':allowed,'expected_next_stage':next_stage if allowed else None,
                'recovery_block_reason':'台账已有阶段执行记录，但对应检查点缺失。请核对状态备份。'
                    if mode == 'missing_checkpoint' else None}
        from .operator_observations import recovery_summary
        return recovery_summary(task,review)

    def resume(self,owner,task_id,*,expected_revision,expected_next_stage):
        task=self.store.read(owner,task_id)
        if task['revision']!=expected_revision:raise TaskConflict('恢复摘要已变化，请重新核对')
        if task['state']!='recovery_pending':raise TaskConflict('任务不在待核对恢复状态')
        review=self.recovery(owner,task_id)
        if not review['resume_allowed'] or review['expected_next_stage']!=expected_next_stage:
            raise TaskConflict('恢复节点与摘要不一致或当前不可恢复，请重新查看')
        workspace=self.workspace(task['workspace_id'])
        checkpoint = locate_execution(self.root, task)
        # Both direct application callers and the background command adapter
        # recheck the reviewed revision after acquiring this execution position.
        with self._execution_lock:
            if self.store.read(owner,task_id)['revision']!=expected_revision:
                raise TaskConflict('等待执行位置期间恢复摘要已变化，请重新核对')
            if checkpoint.kind == 'rolling':
                result=RollingExecution(workspace).resume(owner, task_id, expected_revision=expected_revision,
                                                            expected_next_stage=expected_next_stage)
            else:
                executor=self._executor(workspace, max_attempts=checkpoint.max_attempts)
                result=(executor.resume_correction(owner,task_id,expected_revision=expected_revision,seconds=3600) if review.get('pending_correction') else
                        executor.resume(owner,task_id,expected_revision=expected_revision,expected_next_stage=expected_next_stage,seconds=3600))
        self.notify()
        return result
