"""Actual SQLite/process locks, queue persistence and fencing; no substituted store."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore, TaskConflict


class TaskContractTests(unittest.TestCase):
    def test_legacy_imports_and_stored_bytes(self):
        from hashlib import sha256
        from harness.contracts import TaskConflict as PublicConflict
        from harness.json_preview import canonical_json as preview_json
        from harness.serialization import canonical_json, storage_json
        from harness.task_store import _json
        from harness.workspace_store import digest

        self.assertIs(PublicConflict, TaskConflict)
        self.assertIs(_json, storage_json)
        self.assertIs(preview_json, canonical_json)
        payload = {'车次': 'G1215', 'stops': ('徐水东', True, None), 'numbers': {2: 1, 10: 0}}
        expected = '{"numbers":{"10":0,"2":1},"stops":["徐水东",true,null],"车次":"G1215"}'
        self.assertEqual(storage_json(payload), expected)
        self.assertEqual(digest(payload), sha256(expected.encode('utf-8')).hexdigest())
        self.assertEqual(storage_json({1: 'a', 'A': 2}), '{"1":"a","A":2}')
        with self.assertRaises(TypeError):
            canonical_json({1: 'a', 'A': 2})
        for value in (float('nan'), float('inf'), float('-inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                storage_json({'nested': [value]})

    def test_other_stores_import_without_concrete_task_store(self):
        code = """
import sys
from harness import command_store, memory_store, proposal_store, workspace_store
from harness.contracts import TaskConflict
assert 'harness.task_store' not in sys.modules
assert all(module.TaskConflict is TaskConflict for module in (
    command_store, memory_store, proposal_store, workspace_store))
"""
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=Path(__file__).resolve().parents[2],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


class TaskStoreTests(unittest.TestCase):
    def setUp(self):
        self.product = Path(__file__).resolve().parents[2]
        temp_root = self.product.parent / '.tools' / 'harness-tmp'
        temp_root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=temp_root)
        self.root = Path(self.temp.name).resolve()
        self.assertTrue(self.root.is_relative_to(temp_root.resolve()))
        self.addCleanup(self.temp.cleanup)
        self.store = TaskStore(self.root / 'tasks.sqlite3')
        self.store.register_workspace('main', 'baseline-1')

    def enqueue(self, key='request-1', owner='local-user', session='chat-1'):
        return self.store.enqueue(owner=owner, session_id=session, workspace_id='main', request_key=key,
                                  request={'user_input': '原始输入，不修改。', 'enable_rag': False})

    def guard(self):
        return WorkspaceLock(self.root / 'locks', 'main').hold()

    def test_event_cursor_respects_sqlite_integer_range(self):
        task = self.enqueue()
        self.assertEqual(self.store.events('local-user', task, after=2**63 - 1), [])
        with self.assertRaises(ValueError):
            self.store.events('local-user', task, after=2**63)

    def test_persistence_idempotency_and_original_input(self):
        task = self.enqueue()
        self.assertEqual(self.enqueue(), task)
        self.assertEqual(self.store.enqueue(owner='local-user',session_id='chat-1',workspace_id='main',
            request_key='request-1',request={'enable_rag':False,'user_input':'原始输入，不修改。'}),task)
        other = TaskStore(self.store.path)
        self.assertEqual(other.read('local-user', task)['request']['user_input'], '原始输入，不修改。')
        with self.assertRaises(TaskConflict):
            other.enqueue(owner='local-user', session_id='chat-1', workspace_id='main', request_key='request-1',
                          request={'user_input': 'different'})

    def test_owner_queries_and_events_are_isolated(self):
        task = self.enqueue()
        with self.assertRaises(KeyError):
            self.store.read('another-user', task)
        with self.assertRaises(KeyError):
            self.store.events('another-user', task)
        self.assertEqual(self.store.list('another-user'), [])
        self.assertNotIn('lease_token', self.store.read('local-user', task))

    def test_human_wait_holds_workspace_across_reopen_and_blocks_queue(self):
        first, second = self.enqueue(), self.enqueue('request-2', session='chat-2')
        with self.guard() as guard:
            lease = self.store.claim_next(guard, 'worker-a')
            self.assertEqual(lease.identity.task_id, first)
            self.store.record_event(lease, 'stage', {'stage': 'L1', 'status': 'completed'})
            self.store.finish_run(guard, lease, 'awaiting_confirmation', {'candidate_sha256': 'actual-test-ref'})
        with self.guard() as guard:
            reopened = TaskStore(self.store.path)
            self.assertFalse(reopened.recover_abandoned(guard))
            self.assertIsNone(reopened.claim_next(guard, 'worker-b'))
        self.assertEqual(self.store.read('local-user', second)['state'], 'queued')
        self.store.request_stop('local-user', first)
        with self.guard() as guard:
            self.assertEqual(self.store.claim_next(guard, 'worker-c').identity.task_id, second)

    def test_queue_head_claim_requires_the_observed_revision(self):
        first = self.enqueue()
        self.enqueue('request-2')
        head, = self.store.ready_queue_heads()
        self.assertEqual(head.task_id, first)
        self.store.approve_queued_start('local-user', first, expected_revision=head.revision)
        with self.guard() as guard:
            self.assertIsNone(self.store.claim_next(guard, 'stale-worker', expected_head=head))
            current, = self.store.ready_queue_heads()
            lease = self.store.claim_next(guard, 'current-worker', expected_head=current)
        self.assertEqual(lease.identity.task_id, first)
        self.assertEqual(sum(event['kind'] == 'run_started' for event in self.store.events('local-user', first)), 1)

    def test_running_stop_does_not_release_ownership_until_executor_finishes(self):
        first, second = self.enqueue(), self.enqueue('request-2')
        with self.guard() as guard:
            lease = self.store.claim_next(guard, 'worker')
            self.store.request_stop('local-user', first)
            self.assertTrue(self.store.stop_requested(lease))
            self.assertIsNone(self.store.claim_next(guard, 'other-worker'))
            self.store.finish_run(guard, lease, 'recovery_pending', {'reason': 'executor exited cooperatively'})
            self.assertEqual(self.store.read('local-user', first)['state'], 'terminated')
            self.assertEqual(self.store.claim_next(guard, 'other-worker').identity.task_id, second)

    def test_process_exit_after_explicit_stop_releases_workspace_without_recovery(self):
        first, second = self.enqueue(), self.enqueue('next-after-stop')
        child = subprocess.run([sys.executable, '-B', '-c', '''
import os, sys
from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore
store = TaskStore(sys.argv[1])
with WorkspaceLock(sys.argv[2], 'main').hold() as guard:
    store.claim_next(guard, 'stopped-child')
    store.request_stop('local-user', sys.argv[3])
    os._exit(0)
''', str(self.store.path), str(self.root/'locks'), first],
            cwd=self.product, capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(self.store.read('local-user', first)['state'], 'stop_requested')
        with self.guard() as guard:
            self.assertTrue(self.store.recover_abandoned(guard))
            self.assertEqual(self.store.read('local-user', first)['state'], 'terminated')
            self.assertEqual(self.store.claim_next(guard, 'next-worker').identity.task_id, second)

    def test_inactive_lease_cannot_append_or_finish(self):
        self.enqueue()
        with self.guard() as guard:
            lease = self.store.claim_next(guard, 'worker')
            self.store.finish_run(guard, lease, 'needs_manual', {})
            with self.assertRaises(TaskConflict):
                self.store.record_event(lease, 'late_event', {})
            with self.assertRaises(TaskConflict):
                self.store.finish_run(guard, lease, 'awaiting_confirmation', {})

    def test_event_cursor_is_durable_and_ordered(self):
        task = self.enqueue()
        with self.guard() as guard:
            lease = self.store.claim_next(guard, 'worker')
            for index in range(4):
                self.store.record_event(lease, 'stage', {'index': index})
            self.store.finish_run(guard, lease, 'needs_input', {'missing_fields': ['duration']})
        first = self.store.events('local-user', task, limit=2)
        rest = TaskStore(self.store.path).events('local-user', task, after=first[-1]['seq'])
        self.assertTrue(all(row['seq'] > first[-1]['seq'] for row in rest))
        self.assertEqual(len(first) + len(rest), 7)
        for invalid in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                self.store.events('local-user',task,limit=invalid)

    def test_real_process_exit_requires_user_recovery_before_next_task(self):
        task = self.enqueue()
        self.enqueue('request-2')
        script = '''
import os,sys
from harness.task_store import TaskStore
from harness.ownership import WorkspaceLock
store=TaskStore(sys.argv[1])
with WorkspaceLock(sys.argv[2], 'main').hold() as guard:
    lease=store.claim_next(guard,'exiting-child')
    print(lease.identity.run_id,flush=True)
    os._exit(0)
'''
        child = subprocess.run([sys.executable, '-B', '-c', script, str(self.store.path), str(self.root/'locks')],
                               cwd=self.product, capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        # Merely opening a database does not change running states.
        reopened = TaskStore(self.store.path)
        self.assertEqual(reopened.read('local-user', task)['state'], 'running')
        with self.guard() as guard:
            self.assertTrue(reopened.recover_abandoned(guard))
            self.assertIsNone(reopened.claim_next(guard, 'new-worker'))
            lease = reopened.resume_lease(guard, 'local-user', task, 'user-authorized-worker',expected_revision=reopened.read('local-user',task)['revision'])
            self.assertEqual(lease.identity.run_id, child.stdout.strip())
            reopened.finish_run(guard, lease, 'needs_manual', {})

    def test_old_recovery_revision_cannot_claim_a_new_failed_attempt(self):
        task=self.enqueue()
        with self.guard() as guard:
            first=self.store.claim_next(guard,'first-worker')
            self.store.finish_run(guard,first,'recovery_pending',{})
            old=self.store.read('local-user',task)['revision']
            second=self.store.resume_lease(guard,'local-user',task,'second-worker',expected_revision=old)
            continued=[event for event in self.store.events('local-user',task) if event['kind']=='recovery_continued']
            self.assertEqual(continued[-1]['payload']['reviewed_revision'],old)
            self.store.finish_run(guard,second,'recovery_pending',{})
            with self.assertRaises(TaskConflict):self.store.resume_lease(guard,'local-user',task,'stale-worker',expected_revision=old)
            self.assertEqual(self.store.read('local-user',task)['state'],'recovery_pending')
            with self.store._db() as db:
                self.assertIsNone(db.execute('SELECT lease_token FROM tasks WHERE id=?',(task,)).fetchone()['lease_token'])
        with self.assertRaises(KeyError):self.store.tool_audit('foreign-owner',task)

    def test_actual_second_process_cannot_acquire_held_workspace(self):
        self.enqueue()

        script = '''
import sys
from harness.ownership import WorkspaceLock,WorkspaceBusy
try:
    with WorkspaceLock(sys.argv[1],'main').hold(): raise AssertionError('Concurrent ownership')
except WorkspaceBusy: print('busy')
'''
        with self.guard():
            result = subprocess.run([sys.executable, '-B', '-c', script, str(self.root/'locks')],
                                    cwd=self.product, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'busy')


if __name__ == '__main__':
    unittest.main()
