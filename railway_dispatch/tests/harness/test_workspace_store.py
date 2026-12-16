"""Actual SQLite atomicity/version tests; payloads here are repository contract data."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore,TaskConflict
from harness.workspace_store import WorkspaceStore


class WorkspaceStoreTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[3]/'.tools'/'harness-tmp'
        root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.tasks=TaskStore(self.root/'tasks.sqlite3')
        self.store=WorkspaceStore(self.tasks)
        with self.guard() as guard:
            self.initial=self.store.initialize(guard,{'base':'unchanged'},{'stage':0},actor='baseline')

    def guard(self,workspace='day-1'):
        return WorkspaceLock(self.root/'locks',workspace).hold()

    def waiting(self):
        task=self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='day-1',request_key='request',
                                request={'user_input':'repository lifecycle input'})
        with self.guard() as guard:
            lease=self.tasks.claim_next(guard,'worker')
            self.tasks.finish_run(guard,lease,'awaiting_confirmation',{'candidate_sha256':'candidate-1'})
        return self.tasks.read('owner',task)

    def commit(self,guard,task,**kwargs):
        values=dict(owner='owner',task_id=task['id'],expected_revision=task['revision'],
                    candidate_sha256='candidate-1',payload={'stage':1},command_key='confirm')
        values.update(kwargs)
        return self.store.commit_task(guard,**values)

    def test_commit_task_and_next_claim_share_one_version(self):
        task=self.waiting()
        second=self.tasks.enqueue(owner='owner',session_id='other',workspace_id='day-1',request_key='second',request={'user_input':'queued'})
        with self.guard() as guard:
            changed=self.commit(guard,task)
            self.assertEqual(self.commit(guard,task)['version'],changed['version'])
            self.assertEqual(self.tasks.claim_next(guard,'next').identity.workspace_version,changed['version'])
        self.assertEqual(self.tasks.read('owner',task['id'])['state'],'completed')
        self.assertEqual(self.tasks.read('owner',second)['state'],'running')
        self.assertEqual(self.store.read('day-1',self.initial['version'])['payload'],{'stage':0})

    def test_reset_preserves_history_and_is_idempotent(self):
        with self.guard() as guard:
            reset=self.store.reset(guard,owner='owner',expected_version=self.initial['version'],initial_state={'stage':0},command_key='reset')
            repeated=self.store.reset(guard,owner='owner',expected_version=self.initial['version'],initial_state={'stage':0},command_key='reset')
        self.assertNotEqual(reset['version'],self.initial['version'])
        self.assertEqual(reset['version'],repeated['version'])
        self.assertEqual(self.store.read('day-1',self.initial['version'])['payload'],reset['payload'])

    def test_waiting_candidate_blocks_reset(self):
        self.waiting()
        with self.guard() as guard, self.assertRaises(TaskConflict):
            self.store.reset(guard,owner='owner',expected_version=self.initial['version'],initial_state={},command_key='reset')

    def test_stale_revision_and_wrong_owner_do_not_publish(self):
        task=self.waiting()
        with self.guard() as guard:
            with self.assertRaises(TaskConflict): self.commit(guard,task,expected_revision=task['revision']-1)
            with self.assertRaises(KeyError): self.commit(guard,task,owner='stranger')
            with self.assertRaises(TaskConflict): self.commit(guard,task,candidate_sha256='changed')
        self.assertEqual(self.store.read('day-1')['version'],self.initial['version'])

    def test_idempotent_confirmation_rejects_different_content(self):
        task=self.waiting()
        with self.guard() as guard:
            self.commit(guard,task)
            with self.assertRaises(TaskConflict): self.commit(guard,task,payload={'stage':2})
            with self.assertRaises(TaskConflict):
                self.store.reset(guard,owner='owner',expected_version=self.initial['version'],initial_state={},command_key='confirm')

    def test_identical_baseline_can_initialize_separate_service_days(self):
        with self.guard('day-2') as guard:
            another=self.store.initialize(guard,{'base':'unchanged'},{'stage':0},actor='baseline')
        self.assertEqual(another['version'],self.initial['version'])
        self.assertEqual(another['workspace_id'],'day-2')

    def test_changed_baseline_is_not_silently_imported(self):
        with self.guard() as guard,self.assertRaises(TaskConflict):
            self.store.initialize(guard,{'base':'changed'},{'stage':0},actor='baseline')

    def test_tampered_payload_is_rejected_on_reopen(self):
        with sqlite3.connect(self.tasks.path) as db:
            db.execute("UPDATE workspace_versions SET payload='{}'")
        reopened=WorkspaceStore(TaskStore(self.tasks.path))
        with self.assertRaises(TaskConflict): reopened.read('day-1')

    def test_checkpoint_ack_requires_an_existing_matching_commit(self):
        task=self.waiting()
        with self.assertRaises(TaskConflict):
            self.store.record_checkpoint_ack(owner='owner',task_id=task['id'],committed_version='unknown',acknowledged=True)
        with self.guard() as guard: committed=self.commit(guard,task)
        self.store.record_checkpoint_ack(owner='owner',task_id=task['id'],committed_version=committed['version'],acknowledged=True)
        self.assertTrue(self.tasks.read('owner',task['id'])['summary']['checkpoint_commit_ack']['recorded'])

    def test_request_kind_does_not_skip_or_claim_an_incompatible_queue_head(self):
        rolling=self.tasks.enqueue(owner='owner',session_id='form',workspace_id='day-1',request_key='rolling',
            request={'user_input':'structured form','rolling_request':{}})
        self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='day-1',request_key='dispatch',request={'user_input':'dispatch'})
        with self.guard() as guard:
            self.assertIsNone(self.tasks.claim_next(guard,'dispatch-worker',request_kind='dispatch'))
            self.assertEqual(self.tasks.read('owner',rolling)['state'],'queued')
            lease=self.tasks.claim_next(guard,'rolling-worker',request_kind='rolling')
            self.assertEqual(lease.identity.task_id,rolling)

    def test_durable_stop_reaches_cooperative_execution_signal(self):
        from railway_agent.orchestration.execution_control import stop_monitor
        task=self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='day-1',request_key='stop',request={'user_input':'stop signal'})
        with self.guard() as guard:
            lease=self.tasks.claim_next(guard,'worker')
            with stop_monitor(self.tasks,lease) as cancel:
                self.tasks.request_stop('owner',task)
                self.assertTrue(cancel.wait(timeout=2))
                self.assertIsNone(self.tasks.claim_next(guard,'another'))
            self.tasks.finish_run(guard,lease,'recovery_pending',{})
        self.assertEqual(self.tasks.read('owner',task)['state'],'terminated')

    def test_waiting_revision_archives_original_and_invalidates_old_candidate(self):
        task=self.waiting()
        with self.guard() as guard:
            self.tasks.revise_waiting(guard,owner='owner',task_id=task['id'],expected_revision=task['revision'],
                request={'user_input':'补充原文，保留此字符串。'},reason='explicit_correction')
            with self.assertRaises(TaskConflict):self.commit(guard,task)
            lease=self.tasks.claim_next(guard,'new-version',request_kind='dispatch')
        self.assertEqual(lease.identity.input_version,'2')
        self.assertNotEqual(lease.identity.run_id,task['run_id'])
        with self.tasks._db() as db:
            rows=db.execute('SELECT request FROM task_inputs WHERE task_id=? ORDER BY CAST(version AS INTEGER)',(task['id'],)).fetchall()
        import json
        self.assertEqual([json.loads(row['request'])['user_input'] for row in rows],
                         ['repository lifecycle input','补充原文，保留此字符串。'])

    def test_running_revision_is_rejected_without_releasing_position(self):
        task=self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='day-1',request_key='running',request={'user_input':'original'})
        with self.guard() as guard:
            lease=self.tasks.claim_next(guard,'worker')
            current=self.tasks.read('owner',task)
            with self.assertRaises(TaskConflict):
                self.tasks.revise_waiting(guard,owner='owner',task_id=task,expected_revision=current['revision'],
                    request={'user_input':'late correction'},reason='explicit_correction')
            self.assertIsNone(self.tasks.claim_next(guard,'second'))
            self.tasks.record_event(lease,'still_owned',{})
