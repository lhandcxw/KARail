"""Real SQLite/OS locks and command fencing; no inference in these contract tests."""
from pathlib import Path
import tempfile
import unittest

from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore, TaskConflict


class InputCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=TaskStore(self.root/'tasks.sqlite3')
        self.store.register_workspace('main','baseline')
        self.task=self.store.enqueue(owner='owner',session_id='session',workspace_id='main',
            request_key='first',request={'user_input':'原始事故描述'})
        self.request={'user_input':'持续时间改为8分钟','prior_user_inputs':['原始事故描述'],'enable_rag':True}

    def guard(self):return WorkspaceLock(self.root/'locks','main').hold()

    def correct(self, **changes):
        values=dict(owner='owner',task_id=self.task,expected_revision=self.store.read('owner',self.task)['revision'],
                    request=self.request,command_key='correction')
        values.update(changes)
        return self.store.request_correction(**values)

    def test_wait_for_actual_exit_then_replace_input_and_fence_old_run(self):
        second=self.store.enqueue(owner='owner',session_id='other',workspace_id='main',request_key='second',request={'user_input':'下一事故'})
        with self.guard() as guard:
            lease=self.store.claim_next(guard,'worker')
            pending=self.correct()
            self.assertEqual(pending['state'],'stop_requested')
            self.assertEqual(pending['input_version'],'1')
            self.assertEqual(pending['run_id'],lease.identity.run_id)
            self.assertIsNone(self.store.claim_next(guard,'other-worker'))
            self.store.finish_run(guard,lease,'awaiting_confirmation',{'candidate_sha256':'stale'},
                revision_context={'previous_accident_card':{'fixture':True}})
            changed=self.store.read('owner',self.task)
            self.assertEqual(changed['state'],'queued')
            self.assertEqual(changed['input_version'],'2')
            self.assertEqual(changed['summary'],{})
            self.assertEqual(changed['request']['previous_accident_card'],{'fixture':True})
            self.assertEqual([row['request']['user_input'] for row in self.store.inputs('owner',self.task)],
                             ['原始事故描述','持续时间改为8分钟'])
            with self.assertRaises(TaskConflict):self.store.record_event(lease,'late_result',{})
            with self.assertRaises(TaskConflict):self.store.lease_result(lease)
            self.assertEqual(self.store.lease_result(lease,allow_superseded=True)['state'],'queued')
            self.assertEqual(self.store.claim_next(guard,'replacement').identity.task_id,self.task)
        self.assertEqual(self.store.read('owner',second)['state'],'queued')

    def test_stop_cancels_pending_correction_and_does_not_restart(self):
        with self.guard() as guard:
            lease=self.store.claim_next(guard,'worker')
            self.correct()
            self.store.request_stop('owner',self.task)
            self.store.finish_run(guard,lease,'recovery_pending',{'reason':'exit'})
        self.assertEqual(self.store.read('owner',self.task)['state'],'terminated')
        self.assertEqual(self.store.read('owner',self.task)['input_version'],'1')
        self.assertEqual(self.store.correction_receipt('owner',self.task,'correction')['state'],'canceled')

    def test_process_exit_requires_explicit_application_of_pending_correction(self):
        with self.guard() as guard:
            self.store.claim_next(guard,'prior-process')
            self.correct()
        reopened=TaskStore(self.store.path)
        with self.guard() as guard:
            reopened.recover_abandoned(guard)
            waiting=reopened.read('owner',self.task)
            self.assertEqual(waiting['state'],'recovery_pending')
            self.assertEqual(waiting['input_version'],'1')
            self.assertIn('pending_correction',waiting)
            reopened.apply_recovered_correction(guard,owner='owner',task_id=self.task,expected_revision=waiting['revision'])
            self.assertEqual(reopened.read('owner',self.task)['input_version'],'2')

    def test_stopped_recovered_correction_cannot_claim_successor(self):
        from unittest.mock import patch
        from railway_agent.orchestration.task_executor import TaskExecutor

        successor = self.store.enqueue(owner='owner', session_id='session', workspace_id='main',
            request_key='successor', request={'user_input': '下一事故'})
        with self.guard() as guard:
            self.store.claim_next(guard, 'exited-worker')
            self.correct()
        with self.guard() as guard:
            self.store.recover_abandoned(guard)
        waiting = self.store.read('owner', self.task)
        executor = TaskExecutor(self.store, self.root, None)
        original_apply = self.store.apply_recovered_correction

        def stop_after_apply(*args, **kwargs):
            head = original_apply(*args, **kwargs)
            self.store.request_stop('owner', self.task)
            return head

        with patch.object(self.store, 'apply_recovered_correction', side_effect=stop_after_apply), \
                patch.object(executor, '_revision_context', return_value=None):
            with self.assertRaises(TaskConflict):
                executor.resume_correction('owner', self.task, expected_revision=waiting['revision'])
        self.assertEqual(self.store.read('owner', self.task)['state'], 'terminated')
        self.assertEqual(self.store.read('owner', successor)['state'], 'queued')

    def test_idempotent_command_and_ownership_conflicts(self):
        with self.guard() as guard:
            self.store.claim_next(guard,'worker')
            revision=self.store.read('owner',self.task)['revision']
            first=self.correct(expected_revision=revision)
            again=self.correct(expected_revision=revision)
            self.assertEqual(first['revision'],again['revision'])
            with self.assertRaises(TaskConflict):self.correct(request={'user_input':'different'})
            with self.assertRaises(KeyError):self.correct(owner='stranger')

    def test_stale_and_boolean_revision_cannot_request_stop(self):
        with self.guard() as guard:
            self.store.claim_next(guard,'worker')
            with self.assertRaises(TaskConflict):self.correct(expected_revision=0)
            with self.assertRaises(ValueError):self.correct(expected_revision=True)
            self.assertEqual(self.store.read('owner',self.task)['state'],'running')
