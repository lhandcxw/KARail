"""Run owned queued tasks through the domain graph, independent of HTTP/SSE."""
from pathlib import Path
import uuid

from harness.contracts import ExecutionIdentity, TaskConflict
from harness.ownership import WorkspaceLock
from .execution_scope import task_execution_scope
from .execution_checkpoints import (DISPATCH_CHECKPOINT, DISPATCH_LEGACY_VERSION,
                                    ExecutionCheckpoint, inspect_execution, recovery_position)


class TaskExecutor:
    def __init__(self, store, runtime_directory, services, *, max_attempts=3,
                 service_factory=None, contract_version=DISPATCH_LEGACY_VERSION):
        self.store = store
        self.root = Path(runtime_directory)
        self.services = services
        self.max_attempts = max_attempts
        self.service_factory = service_factory
        self.contract_version = contract_version

    def _open(self, progress=None, *, services=None):
        from .dispatch_graph import open_dispatch_runtime
        return open_dispatch_runtime(self.root / DISPATCH_CHECKPOINT, services or self.services,
            max_attempts=self.max_attempts, progress_callback=progress,contract_version=self.contract_version)

    def run_next(self, workspace_id, *, seconds=3600):
        with WorkspaceLock(self.root / 'locks', workspace_id).hold() as guard:
            # A new executor never restarts an orphan automatically.
            self.store.recover_abandoned(guard)
            lease = self.store.claim_next(guard, 'worker_' + uuid.uuid4().hex,request_kind='dispatch')
            if lease is None:
                return None
            return self.start_claimed(guard, lease, seconds=seconds)

    def start_claimed(self, guard, lease, *, seconds=3600):
        """Start the dispatch graph for a lease already acquired by the caller."""
        guard.assert_held(lease.workspace_id)
        return self._execute(guard, lease, 'start', seconds=seconds)

    def resume(self, owner, task_id, *, expected_revision,expected_next_stage, seconds=3600):
        task = self.store.read(owner, task_id)
        with WorkspaceLock(self.root / 'locks', task['workspace_id']).hold() as guard:
            self.store.recover_abandoned(guard)
            task = self.store.read(owner, task_id)
            if task['state'] != 'recovery_pending' or task['revision']!=expected_revision:
                raise TaskConflict('Task is not waiting for inspected recovery')
            identity = ExecutionIdentity(task['run_id'], task_id, task['input_version'], task['workspace_version'])
            view = self._inspect(identity)
            mode, next_stage = recovery_position(self.store, self._checkpoint(identity), view)
            if next_stage is None or next_stage != expected_next_stage:
                raise TaskConflict('Recovery stage changed; inspect before continuing')
            lease = self.store.resume_lease(guard, owner, task_id, 'worker_' + uuid.uuid4().hex,expected_revision=expected_revision)
            return self._execute(guard, lease, mode, expected_next_stage=expected_next_stage, seconds=seconds,
                                 saved_view=view if mode == 'reconcile' else None)

    def _checkpoint(self, identity):
        return ExecutionCheckpoint('dispatch', identity, self.root / DISPATCH_CHECKPOINT,
                                   self.contract_version, self.max_attempts)

    def _inspect(self, identity):
        return inspect_execution(self._checkpoint(identity))

    @staticmethod
    def _waiting_result(view, candidate_reader):
        control = view.state.get('dispatch', {})
        state = control.get('status')
        if state not in ('needs_input', 'needs_manual', 'awaiting_confirmation') or view.next_nodes != ('wait',) or not view.interrupts:
            raise TaskConflict('Graph did not reach a supported durable business boundary')
        summary = {'checkpoint': DISPATCH_CHECKPOINT, 'identity': view.state['identity'],
                   'workflow_contract': view.state['workflow_contract'],
                   'next_nodes': list(view.next_nodes), 'candidate_ref': control.get('candidate_ref'),
                   'missing_fields': control.get('missing_fields', []), 'reason': control.get('reason')}
        if state == 'awaiting_confirmation':
            from .candidate_records import candidate_digest
            summary['candidate_sha256'] = candidate_digest(candidate_reader())
        return state, summary

    @staticmethod
    def _reconciled_candidate(view):
        from .candidate_records import selected_candidate
        from railway_agent.workflow.dispatch_rules import is_admitted
        candidate = selected_candidate(view.state)
        if not is_admitted(candidate):
            raise TaskConflict('Selected checkpoint candidate lacks admission evidence')
        return candidate

    def _execute(self, guard, lease, mode, *, expected_next_stage=None, seconds, saved_view=None):
        info = {'checkpoint': DISPATCH_CHECKPOINT, 'workflow_contract': {
            'version': self.contract_version, 'max_attempts': self.max_attempts}}
        phase = 'initialization'
        try:
            if saved_view is not None:
                phase = 'reconciliation'
                state, summary = self._waiting_result(saved_view, lambda: self._reconciled_candidate(saved_view))
            else:
                with task_execution_scope(self.store,lease,seconds=seconds):
                    services = self.service_factory(lease) if self.service_factory else self.services
                    phase = 'execution'
                    with self._open(services=services) as runtime:
                        info = {'checkpoint': DISPATCH_CHECKPOINT, 'workflow_contract': runtime.contract}
                        self.store.set_execution_info(lease, info)
                        if mode == 'start':
                            view = runtime.start(lease.identity, lease.request)
                        else:
                            view = runtime.resume(lease.identity, expected_next_stage=expected_next_stage)
                        state, summary = self._waiting_result(view, lambda: runtime.candidate(lease.identity))
        except Exception as error:
            state = 'recovery_pending'
            summary = {**info, 'phase': phase, 'error': repr(error)}
            try:
                stopped = self._inspect(lease.identity)
                summary.update(next_nodes=list(stopped.next_nodes), persisted_stages=list(stopped.state.get('outputs', {})))
            except Exception as inspection_error:
                summary['inspection_error'] = repr(inspection_error)
        context=None
        if self.store.read_lease_pending(lease):
            try:context=self._revision_context(lease.identity)
            except Exception as error:
                self.store.record_event(lease,'correction_context_unavailable',{'error':repr(error)})
        self.store.finish_run(guard, lease, state, summary,revision_context=context)
        return self.store.lease_result(lease,allow_superseded=True)

    def _revision_context(self, identity):
        from .codec import decode_result
        view=self._inspect(identity)
        encoded=view.state.get('outputs',{}).get('L1')
        if encoded:
            card=decode_result('L1',encoded).get('accident_card')
            if card is not None:return {'previous_accident_card':card.model_dump(mode='json')}
        return None

    def resume_correction(self, owner, task_id, *, expected_revision,seconds=3600):
        task=self.store.read(owner,task_id)
        with WorkspaceLock(self.root/'locks',task['workspace_id']).hold() as guard:
            self.store.recover_abandoned(guard)
            task=self.store.read(owner,task_id)
            if task['revision']!=expected_revision:raise TaskConflict('纠正恢复摘要已变化，请重新核对')
            identity=ExecutionIdentity(task['run_id'],task_id,task['input_version'],task['workspace_version'])
            context=self._revision_context(identity)
            head = self.store.apply_recovered_correction(guard, owner=owner, task_id=task_id,
                expected_revision=expected_revision, revision_context=context)
            lease = self.store.claim_next(guard, 'worker_' + uuid.uuid4().hex,
                                          request_kind='dispatch', expected_head=head)
            if lease is None:
                raise TaskConflict('纠正任务的队列位置已变化，请核对')
            return self.start_claimed(guard, lease, seconds=seconds)
