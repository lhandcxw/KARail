"""Execute the deterministic form workflow against a leased timetable version."""
from datetime import datetime, timedelta
import json
import uuid

from harness.ownership import WorkspaceBusy
from harness.contracts import TaskConflict
from models.workflow_models import AccidentCard
from solver.contract import time_seconds

from .candidate_records import candidate_digest, staged_candidate
from .codec import decode_result, encode_result
from .execution_checkpoints import (
    ROLLING_CHECKPOINT, inspect_execution, locate_execution, open_sequential_workflow, recovery_position,
    rolling_references_enabled,
)
from .execution_scope import execution_stage, task_execution_scope


class RollingExecution:
    def __init__(self, workspace):
        self.workspace = workspace
        self.tasks = workspace.tasks

    def _card(self, data):
        required = ('train_id', 'station_code', 'delay_minutes', 'time')
        if not isinstance(data, dict) or any(key not in data for key in required):
            raise ValueError('须提供车次、站码、非负整数延误分钟和事件时间')
        train_id, station = data['train_id'], data['station_code']
        if not isinstance(train_id, str) or not isinstance(station, str):
            raise ValueError('车次和站码须为字符串')
        train_id, station = train_id.strip().upper(), station.strip().upper()
        train = next((t for t in self.workspace.baseline['trains'] if t['train_id'] == train_id), None)
        if train is None or station not in {s['station_code'] for s in train['schedule']['stops']}:
            raise ValueError('列车不存在或不经过指定车站')
        delay = data['delay_minutes']
        if isinstance(delay, bool) or not isinstance(delay, int) or delay <= 0:
            raise ValueError('delay_minutes 必须是正整数；零延误无需创建扰动任务')
        if data.get('solver', 'fcfs') != 'fcfs':
            raise ValueError('滚动表单当前仅支持FCFS，其他求解器使用 Heavy')
        categories = {'sudden_failure':'突发故障', 'temporary_speed_limit':'临时限速',
                      'section_blockade':'区间封锁', 'section_interrupt':'区间封锁'}
        category = categories.get(data.get('event_type', 'sudden_failure'))
        if category is None:
            raise ValueError('不支持的事件类型')
        seconds = time_seconds(data['time'])
        if seconds >= 86400:
            raise ValueError('当前工作区接口按单个服务日处理；跨日事件需明确服务日后接入')
        return AccidentCard(fault_type='表单延误事件', scene_category=category,
            start_time=datetime.combine(self.workspace.service_date, datetime.min.time()) + timedelta(seconds=seconds),
            expected_duration=delay, location_code=station, affected_train_ids=[train_id],
            affected_train_count=1, is_complete=True, is_in_scope=True, rescheduling_ready=True)

    def _open_rolling(self, *, reference_run=False):
        return open_sequential_workflow(self.workspace.root, 'rolling', callbacks={
            'snapshot': self._rolling_snapshot, 'L3': self._rolling_solve, 'L4': self._rolling_review,
        }, stage_scope=execution_stage, reference_run=reference_run)

    def _rolling_snapshot(self, state):
        from models.preprocess_models import CanonicalDispatchRequest, LocationInfo, CompletenessInfo
        from models.common_enums import RequestSourceType
        card = self._card(state['request']['rolling_request'])
        request = CanonicalDispatchRequest(source_type=RequestSourceType.FORM, raw_text=state['request']['user_input'],
            event_time=card.start_time.isoformat(), expected_duration_minutes=card.expected_duration,
            affected_train_ids=card.affected_train_ids, location=LocationInfo(station_code=card.location_code),
            completeness=CompletenessInfo(can_enter_solver=True))
        snapshot = self.workspace.snapshot_builder(state['identity']['workspace_version'])(request)
        return {'snapshot': encode_result('snapshot', {'network_snapshot':snapshot}), 'card':card.model_dump(mode='json')}

    def _rolling_solve(self, state):
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
        inputs = state['outputs']['snapshot']
        result = Layer3Scheduler().execute(accident_card=AccidentCard.model_validate(inputs['card']),
            network_snapshot=decode_result('snapshot', inputs['snapshot'])['network_snapshot'],
            planner_decision={'recommended_solvers':[{'solver':'fcfs'}], 'optimization_objective':'min_total_delay'},
            enable_rag=False)
        return encode_result('L3', result)

    def _rolling_review(self, state):
        from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
        result = decode_result('L3', state['outputs']['L3'])
        return encode_result('L4', Layer4Evaluation().execute(
            result['skill_execution_result'], result['solver_response'], enable_rag=False, generate_explanation=False))

    def enqueue(self, owner, data, *, request_key):
        self._card(data)
        # Form input is retained verbatim as structured data; no invented user narrative.
        return self.tasks.enqueue(owner=owner, session_id='rolling_'+owner[:16], workspace_id=self.workspace.id,
            request_key=request_key, request={'user_input':json.dumps(data,ensure_ascii=False), 'rolling_request':data})

    def submit_sync(self, owner, data, *, request_key):
        """Synchronous library entry; product HTTP uses DispatchService instead."""
        task_id = self.enqueue(owner, data, request_key=request_key)
        self._drain_terminated()
        return self.tasks.read(owner, task_id)

    def _drain_terminated(self):
        while True:
            try:
                result=self._run_queued_rolling()
            except WorkspaceBusy:
                # A durable queued task is not a failed submission.
                return None
            if result is None or result['state']!='terminated':
                return result

    def _run_queued_rolling(self):
        with self.workspace.guard() as guard:
            self.tasks.recover_abandoned(guard)
            lease = self.tasks.claim_next(guard, 'rolling_'+uuid.uuid4().hex,request_kind='rolling')
            if lease is None:
                return
            return self.start_claimed(guard, lease)

    def start_claimed(self, guard, lease):
        """Start the rolling graph for a lease already acquired by the caller."""
        guard.assert_held(lease.workspace_id)
        return self._execute(guard, lease, 'start')

    def resume(self,owner,task_id,*,expected_revision,expected_next_stage):
        with self.workspace.guard() as guard:
            self.tasks.recover_abandoned(guard)
            task=self.tasks.read(owner,task_id)
            if task['state']!='recovery_pending' or task['revision']!=expected_revision:
                raise TaskConflict('滚动恢复摘要已变化')
            checkpoint = locate_execution(self.workspace.root, task)
            view = inspect_execution(checkpoint)
            mode, next_stage = recovery_position(self.tasks, checkpoint, view)
            if next_stage is None or next_stage != expected_next_stage:
                raise TaskConflict('滚动恢复节点与摘要不一致')
            lease=self.tasks.resume_lease(guard,owner,task_id,'rolling_'+uuid.uuid4().hex,expected_revision=expected_revision)
            return self._execute(guard, lease, mode, saved_view=view if mode == 'reconcile' else None,
                                 reference_run=checkpoint.reference_run)

    def _execute(self, guard, lease, mode, *, saved_view=None, reference_run=False):
        reference_run = reference_run or (mode == 'start' and rolling_references_enabled())
        info = {'checkpoint':ROLLING_CHECKPOINT}
        if reference_run:
            info['rolling_stage_references'] = True
        try:
            view = saved_view
            if view is None:
                with task_execution_scope(self.tasks,lease,seconds=3600), self._open_rolling(reference_run=reference_run) as runtime:
                    self.tasks.set_execution_info(lease, {**info,'workflow_contract':runtime.contract})
                    view = (runtime.start(lease.identity,lease.request) if mode=='start' else runtime.resume(lease.identity))
            if view.next_nodes != ('_review_L4',) or not view.interrupts:
                raise TaskConflict('滚动图未到达可核对的候选边界')
            l4 = decode_result('L4', view.state['outputs']['L4'])
            admitted = l4.get('policy_decision',{}).get('decision') == 'accept' and (l4.get('validation_result') or {}).get('is_valid') is True
            state = 'awaiting_confirmation' if admitted else 'needs_manual'
            summary = {**info, 'workflow_contract':view.state['workflow_contract'],
                       'candidate_sha256':candidate_digest(staged_candidate(view.state)) if admitted else None,
                       'policy_decision':l4.get('policy_decision'), 'validation_result':l4.get('validation_result')}
        except Exception as error:
            state, summary = 'recovery_pending', {**info, 'error':repr(error)}
        self.tasks.finish_run(guard, lease, state, summary)
        return self.tasks.lease_result(lease)
