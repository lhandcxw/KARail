"""Real SQLite upgrades, locking, backup and restore; no database substitutes."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from harness.task_store import TaskStore,TaskConflict
from harness.ownership import WorkspaceLock,WorkspaceBusy
from harness.schema import TASK_SCHEMA_VERSION,CHAT_SCHEMA_VERSION
from harness.state_backup import create_backup,verify_backup,restore_backup
from web.conversation_store import ConversationStore


class StateBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.state=self.root/'state';self.tasks=TaskStore(self.state/'tasks.sqlite3');self.tasks.register_workspace('main','baseline')
        self.chats=ConversationStore(self.root/'chat.sqlite3');self.session=self.chats.create('owner')
        self.chats.begin(self.session,'request-current','原始输入','message');self.chats.finish('request-current','completed','原始回复')

    def backup(self):return create_backup(self.state,self.chats.path,self.root/'backup')

    def test_old_task_schema_is_backed_up_and_data_preserved(self):
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='first',request={'user_input':'不可改写原文'})
        with self.tasks._db() as db:
            db.execute('PRAGMA user_version=1');db.execute('DROP TABLE harness_schema_migrations')
        upgraded=TaskStore(self.tasks.path)
        self.assertEqual(upgraded.read('owner',task)['request']['user_input'],'不可改写原文')
        snapshots=list(self.state.glob('tasks.sqlite3.pre-v'+str(TASK_SCHEMA_VERSION)+'-*.sqlite3'));self.assertEqual(len(snapshots),1)
        with closing(sqlite3.connect(snapshots[0])) as db:self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],1)
        with upgraded._db() as db:self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],TASK_SCHEMA_VERSION)

    def test_future_schema_is_rejected_without_downgrade(self):
        with self.tasks._db() as db:db.execute('PRAGMA user_version=999')
        with self.assertRaises(TaskConflict):TaskStore(self.tasks.path)
        with self.tasks._db() as db:self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],999)

    def test_version_two_upgrade_preserves_tasks_and_creates_command_store(self):
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='v2',request={'user_input':'v2原文'})
        with self.tasks._db() as db:
            db.execute('DROP TABLE task_commands');db.execute('DELETE FROM harness_schema_migrations')
            db.execute("INSERT INTO harness_schema_migrations VALUES(2,'tasks',0,1)")
            db.execute('PRAGMA user_version=2')
        upgraded=TaskStore(self.tasks.path)
        self.assertEqual(upgraded.read('owner',task)['request']['user_input'],'v2原文')
        with upgraded._db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM task_commands').fetchone()[0],0)
        self.assertTrue(list(self.state.glob('tasks.sqlite3.pre-v3-*.sqlite3')))

    def test_active_command_prevents_coordinated_backup(self):
        from harness.command_runtime import BackgroundCommands
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='command',request={'user_input':'原文'})
        runtime=BackgroundCommands(self.tasks,self.state,lambda row:{})
        try:
            runtime.submit('owner',task,'queued','fixture',{'expected_revision':0})
            with self.assertRaises(RuntimeError):self.backup()
        finally:runtime.close_pending()

    def test_service_observations_participate_in_coordinated_backup(self):
        from harness.service_observations import ServiceObservationStore
        logs=ServiceObservationStore(self.state/'service_observations.sqlite3')
        with logs.call('live',transport='mcp_stdio',method='tools/call',name='query',arguments={}) as trace:
            with self.assertRaises(RuntimeError):self.backup()
            trace.finish('completed',{'success':True})
        manifest=self.backup()
        self.assertEqual(next(row for row in manifest['members'] if row['role']=='service_observations')['schema_version'],1)
        receipt=restore_backup(self.root/'backup',self.root/'restored-service')
        restored=ServiceObservationStore(Path(receipt['harness_state_dir'])/'service_observations.sqlite3')
        self.assertEqual(restored.read('live')['request']['state'],'completed')

    def test_current_version_with_schema_drift_is_not_silently_accepted(self):
        with self.tasks._db() as db:db.execute('ALTER TABLE tasks ADD COLUMN unreviewed_column TEXT')
        with self.assertRaises(TaskConflict):TaskStore(self.tasks.path)

    def test_backup_restore_and_integrity_rejection(self):
        manifest=self.backup();self.assertTrue(manifest['complete'])
        receipt=restore_backup(self.root/'backup',self.root/'restored')
        restored=ConversationStore(receipt['chat_store_path'])
        self.assertEqual(restored.read('owner',self.session)['turns'][0]['prompt'],'原始输入')
        self.assertFalse(receipt['automatic_continue'])
        with self.assertRaises(ValueError):restore_backup(self.root/'backup',self.root/'restored')
        member=self.root/'backup'/'tasks.sqlite3'
        with member.open('ab') as stream:stream.write(b'changed')
        with self.assertRaises(ValueError):verify_backup(self.root/'backup')
        with self.assertRaises(ValueError):restore_backup(self.root/'backup',self.root/'must-not-create')
        self.assertFalse((self.root/'must-not-create').exists())

    def test_live_workspace_or_request_is_not_backed_up(self):
        with WorkspaceLock(self.state/'locks','main').hold():
            with self.assertRaises(WorkspaceBusy):self.backup()
        self.chats.begin(self.session,'running-request','运行中请求','message')
        with self.assertRaises(RuntimeError):self.backup()
        self.assertFalse((self.root/'backup').exists())

    def test_restored_orphan_is_quarantined_before_any_new_claim(self):
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='orphan',request={'user_input':'事故原文'})
        with WorkspaceLock(self.state/'locks','main').hold() as guard:self.tasks.claim_next(guard,'exited-worker')
        self.backup();receipt=restore_backup(self.root/'backup',self.root/'restored-orphan')
        restored_root=Path(receipt['harness_state_dir']);restored=TaskStore(restored_root/'tasks.sqlite3')
        self.assertEqual(restored.read('owner',task)['state'],'running')
        with WorkspaceLock(restored_root/'locks','main').hold() as guard:
            restored.recover_abandoned(guard)
            self.assertEqual(restored.read('owner',task)['state'],'recovery_pending')
            self.assertIsNone(restored.claim_next(guard,'new-worker'))

    def test_referenced_native_checkpoint_is_required(self):
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='missing-graph',request={'user_input':'事故原文'})
        with WorkspaceLock(self.state/'locks','main').hold() as guard:
            lease=self.tasks.claim_next(guard,'worker')
            self.tasks.finish_run(guard,lease,'needs_manual',{'checkpoint':'checkpoints.sqlite3'})
        with self.assertRaises(ValueError):self.backup()
        self.assertFalse((self.root/'backup').exists())

    def test_interrupted_stage_requires_its_native_checkpoint_in_backup(self):
        task=self.tasks.enqueue(owner='owner',session_id=self.session,workspace_id='main',request_key='interrupted',
            request={'user_input':'事故原文'})
        with WorkspaceLock(self.state/'locks','main').hold() as guard:
            lease=self.tasks.claim_next(guard,'worker')
            self.tasks.set_execution_info(lease,{'checkpoint':'checkpoints.sqlite3'})
            self.tasks.record_event(lease,'stage',{'stage':'L1','status':'running'})
        with WorkspaceLock(self.state/'locks','main').hold() as guard:
            self.tasks.recover_abandoned(guard)
        self.assertEqual(self.tasks.read('owner',task)['state'],'recovery_pending')
        with self.assertRaisesRegex(ValueError,'检查点数据库缺失'):
            self.backup()
        self.assertFalse((self.root/'backup').exists())
        with closing(sqlite3.connect(self.state/'checkpoints.sqlite3')) as db:
            db.execute('CREATE TABLE unrelated(value)')
        with self.assertRaisesRegex(ValueError,'有效原生检查点库'):
            self.backup()
        self.assertFalse((self.root/'backup'/'manifest.json').exists())
        from harness.contracts import ExecutionIdentity, Stage
        from harness.runtime import open_stage_runtime

        with open_stage_runtime(self.state/'checkpoints.sqlite3', [Stage('L1', lambda _state:{})],
                                contract_version='backup-test') as runtime:
            runtime.start(ExecutionIdentity('unrelated-run',task,'1','baseline'),{})
        with self.assertRaisesRegex(ValueError,'执行线程'):
            create_backup(self.state,self.chats.path,self.root/'wrong-thread-backup')
        self.assertFalse((self.root/'wrong-thread-backup'/'manifest.json').exists())

    def test_writes_are_blocked_while_actual_snapshot_is_taken(self):
        from harness import state_backup
        snapshot=state_backup.sqlite_snapshot;probes=[]
        def checked(source,target):
            with closing(sqlite3.connect(self.tasks.path,timeout=.01)) as writer:
                with self.assertRaises(sqlite3.OperationalError):writer.execute('CREATE TABLE forbidden_during_backup(value)')
            probes.append(True);return snapshot(source,target)
        with patch.object(state_backup,'sqlite_snapshot',side_effect=checked):self.backup()
        self.assertEqual(len(probes),2)

    def test_legacy_conversation_adds_events_without_rewriting_turns(self):
        with self.chats._db() as db:
            db.execute('PRAGMA user_version=0');db.execute('DROP TABLE harness_schema_migrations')
        upgraded=ConversationStore(self.chats.path)
        self.assertEqual(upgraded.read('owner',self.session)['turns'][0]['reply'],'原始回复')
        with upgraded._db() as db:self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],CHAT_SCHEMA_VERSION)
        self.assertEqual(len(list(self.root.glob('chat.sqlite3.pre-v'+str(CHAT_SCHEMA_VERSION)+'-*.sqlite3'))),1)
