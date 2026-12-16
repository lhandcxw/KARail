"""Versioned operating timetable, candidate confirmation, and baseline restore."""
import copy
import logging
from types import SimpleNamespace

from harness.contracts import ExecutionIdentity, TaskConflict
from harness.ownership import WorkspaceBusy
from harness.workspace_store import digest
from railway_agent.snapshot_builder import SnapshotBuilder
from solver.rolling_horizon import RollingHorizonScheduler, ScheduleState
from .timetable_projection import effective_train_rows
from .workspace_state import WorkspaceState, current_service_date as current_service_date
from .candidates import candidate_digest, checkpoint_candidate
from .execution_checkpoints import acknowledge_execution_commit, locate_execution

logger = logging.getLogger(__name__)


class EffectiveWorkspace(WorkspaceState):
    def scheduler(self):
        return RollingHorizonScheduler(self.baseline['trains'], self.baseline['stations'], inner_solver='fcfs')

    def snapshot_builder(self, version):
        view = self.read(version)
        try:
            state = ScheduleState.from_dict(view['payload'])
            effective = effective_train_rows(view)
        except ValueError as exc:
            raise TaskConflict(str(exc)) from exc
        schedule = state.last_optimized_schedule
        # Boundary compilation always uses the immutable original clocks.
        base = self.baseline
        class BoundBuilder(SnapshotBuilder):
            _trains_cache = effective
            _stations_cache = copy.deepcopy(base['stations'])
            _station_codes = [s['station_code'] for s in base['stations']]

            @classmethod
            def _build_boundary_context(cls):
                from railway_agent.snapshot_scope import build_boundary_context
                return build_boundary_context(base['trains'], base['stations'])

        def build(request):
            snapshot = BoundBuilder.build_with_fallback(request)
            snapshot.operating_context = {
                'workspace_version': version, 'baseline_sha256': view['baseline_sha256'],
                'schedule': schedule, 'schedule_sha256': digest(schedule),
                'frozen_before_sec': state.frozen_before_sec, 'stage': state.stage}
            return snapshot
        return build

    def bind_services(self, engine, version, *, memory_provider=None):
        """Compatibility adapter for explicit synchronous-engine callers."""
        from .stage_assembly import bind_legacy_stages

        return bind_legacy_stages(engine, self, version, memory_provider=memory_provider)

    @staticmethod
    def identity(task):
        return ExecutionIdentity(task['run_id'], task['id'], task['input_version'], task['workspace_version'])

    def candidate(self, task):
        return checkpoint_candidate(self.root, task)

    def submit_rolling(self, owner, data, *, request_key):
        """Synchronous library adapter for explicitly constructed workspaces."""
        from .rolling_execution import RollingExecution

        return RollingExecution(self).submit_sync(owner, data, request_key=request_key)

    def confirmation_payload(self, task, candidate):
        from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
        from scheduler_comparison.timetable_metrics import summarize_schedule
        previous = self.read(task['workspace_version'])
        context = candidate['network_snapshot'].operating_context or {}
        if context.get('workspace_version') != task['workspace_version'] or context.get('baseline_sha256') != previous['baseline_sha256']:
            raise TaskConflict('候选缺少与共享工作区匹配的输入版本')
        # Re-run the actual program validator and current PolicyEngine. No generation.
        l3 = candidate['l3_result']
        checked = Layer4Evaluation().execute(l3['skill_execution_result'],l3['solver_response'],
                                            enable_rag=False,generate_explanation=False)
        if checked['policy_decision']['decision'] != 'accept' or not checked['validation_result']['is_valid']:
            raise TaskConflict('候选未通过提交前程序验证或PolicyEngine')
        skill = l3['skill_execution_result']
        schedule = skill['optimized_schedule']
        metrics = summarize_schedule(schedule)
        scheduler = self.scheduler()
        old_state = ScheduleState.from_dict(previous['payload'])
        card = candidate['accident_card']
        now = card.start_time.hour*3600 + card.start_time.minute*60 + card.start_time.second
        if now < old_state.frozen_before_sec:
            raise TaskConflict('候选事件时间早于已提交冻结视界')
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
        injection = Layer3Scheduler()._build_delay_injection(card,{})
        order = scheduler._create_dispatch_order(injection,now,old_state.stage+1)
        result = SimpleNamespace(success=True, optimized_schedule=schedule, scheduler_name=skill.get('skill_name',''),
            metrics=SimpleNamespace(total_delay_seconds=metrics['total_delay_seconds'],max_delay_seconds=metrics['max_delay_seconds']))
        updated = scheduler._update_state_from_result(old_state,result,order,now,injection)
        order.solver_used = updated.last_solver_used
        order.total_delay_after_min = updated.last_total_delay_min
        return updated.to_dict()

    def confirm(self, owner, task_id, *, expected_revision, candidate_sha256, command_key):
        command=dict(expected_revision=expected_revision,candidate_sha256=candidate_sha256,command_key=command_key)
        receipt=self._confirmation_receipt(self.tasks.read(owner,task_id),owner,candidate_sha256,command_key)
        if receipt is not None and receipt['checkpoint_acknowledged']:return receipt
        try:return self._confirm_with_lock(owner,task_id,**command)
        except WorkspaceBusy:
            # A later task may own execution while this immutable commit receipt
            # is being retried. Reading that receipt must not re-enter execution.
            receipt=self._confirmation_receipt(self.tasks.read(owner,task_id),owner,candidate_sha256,command_key)
            if receipt is not None:return dict(receipt,checkpoint_sync_deferred=True)
            raise

    def _confirmation_receipt(self,task,owner,candidate_sha256,command_key):
        if task['state']!='completed':return None
        committed=self.read(task['summary']['committed_version'])
        if (committed['task_id']!=task['id'] or committed['actor']!=owner or committed['kind']!='confirmed'
                or committed['command_key']!=command_key or task['summary'].get('candidate_sha256')!=candidate_sha256):
            raise TaskConflict('确认命令与已有提交回执不一致')
        return dict(committed,checkpoint_acknowledged=task['summary'].get('checkpoint_commit_ack',{}).get('recorded') is True)

    def _confirm_with_lock(self, owner, task_id, *, expected_revision, candidate_sha256, command_key):
        with self.guard() as guard:
            task = self.tasks.read(owner,task_id)
            if task['state'] not in ('awaiting_confirmation','completed'):
                raise TaskConflict('任务当前不等待方案确认')
            if task['state']=='completed':
                # A durable confirmation is an immutable receipt, not a new
                # admission decision under a potentially changed PolicyEngine.
                committed=self._confirmation_receipt(task,owner,candidate_sha256,command_key)
            else:
                candidate = self.candidate(task)
                if candidate_digest(candidate) != candidate_sha256:
                    raise TaskConflict('候选摘要已变化，请重新查看')
                payload = self.confirmation_payload(task,candidate)
                from .confirmed_memory import confirmed_episode
                memory_record=confirmed_episode(task,candidate)
                committed = self.versions.commit_task(guard,owner=owner,task_id=task_id,expected_revision=expected_revision,
                    candidate_sha256=candidate_sha256,payload=payload,command_key=command_key,memory_record=memory_record)
            acknowledged,error=False,None
            try:
                self._acknowledge_commit(task,committed['version'],candidate_sha256)
                acknowledged=True
            except Exception as failure:
                # Do not report a completed timetable transaction as a failed
                # submission or replay a solver to repair a checkpoint receipt.
                error=repr(failure)
            try:
                self.versions.record_checkpoint_ack(owner=owner,task_id=task_id,committed_version=committed['version'],
                    acknowledged=acknowledged,error=error)
            except Exception:
                logger.exception('运行图已提交，检查点回执状态待补记: %s', task_id)
                acknowledged=False
            return dict(committed,checkpoint_acknowledged=acknowledged)

    def _acknowledge_commit(self, task, version, candidate_sha256):
        checkpoint = locate_execution(self.root, task)
        acknowledge_execution_commit(checkpoint, version, candidate_sha256)

    def reset(self, owner, *, expected_version, command_key):
        with self.guard() as guard:
            return self.versions.reset(guard,owner=owner,expected_version=expected_version,
                                      initial_state=ScheduleState().to_dict(),command_key=command_key)
