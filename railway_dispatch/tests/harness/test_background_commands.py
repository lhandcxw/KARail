"""Real SQLite/OS handoff, explicit restart review and injected command failures."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

from harness.command_runtime import BackgroundCommands
from harness.task_store import TaskConflict, TaskStore
from harness.ownership import WorkspaceBusy


class BackgroundCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.tasks=TaskStore(self.root/'tasks.sqlite3')
        self.tasks.register_workspace('main','v1')
        self.task=self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='main',request_key='first',request={'user_input':'原始输入'})
        self.calls=[]
        self.runtime=BackgroundCommands(self.tasks,self.root,lambda row:self.calls.append(row['id']) or {'value':True})
        self.addCleanup(self.runtime.close_pending)

    def submit(self,key='first-command',**changes):
        options={'owner':'owner','task_id':self.task,'key':key,'kind':'fixture','payload':{'expected_revision':0}}
        options.update(changes)
        return self.runtime.submit(**options)

    def test_owned_idempotent_receipt_survives_completion(self):
        row=self.submit();self.assertEqual(self.submit()['id'],row['id'])
        self.assertEqual(self.runtime.run_next()['state'],'completed')
        self.assertEqual(self.submit()['state'],'completed')
        self.assertEqual(self.calls,[row['id']])
        with self.assertRaises(KeyError):self.runtime.store.read('foreign',row['id'])
        with self.assertRaises(TaskConflict):self.submit(payload={'expected_revision':0,'changed':True})
        with self.tasks._db() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT json_extract(payload,'$.state') FROM task_events WHERE kind='command'")],['queued','running','completed'])

    def test_capacity_and_one_active_command_per_task(self):
        self.submit()
        with self.assertRaises(TaskConflict):self.submit(key='second-command')
        self.runtime.capacity=1
        second=self.tasks.enqueue(owner='owner',session_id='chat',workspace_id='main',request_key='second',request={'user_input':'另一任务'})
        with self.assertRaises(TaskConflict):self.submit(key='another-task',task_id=second)
        self.assertEqual(self.calls,[])

    def test_invalid_identity_and_stale_revision_do_not_queue(self):
        with self.assertRaises(ValueError):self.submit(key=[])
        with self.assertRaises(TaskConflict):self.submit(payload={'expected_revision':100})
        self.assertEqual(self.runtime.inspect('owner',self.task),[])

    def test_failed_handler_has_receipt_without_automatic_retry(self):
        def failure(row):raise RuntimeError('explicit command failure fixture')
        self.runtime.execute=failure
        row=self.submit();result=self.runtime.run_next()
        self.assertEqual(result['state'],'failed')
        self.assertEqual(result['result']['error_type'],'RuntimeError')
        self.assertEqual(self.submit()['id'],row['id'])
        self.assertIsNone(self.runtime.run_next())

    def test_pending_shutdown_requires_explicit_revision_bound_retry(self):
        row=self.submit();self.runtime.close_pending()
        current=self.runtime.store.read('owner',row['id'])
        self.assertEqual(current['state'],'interrupted');self.assertEqual(self.calls,[])
        with self.assertRaises(TaskConflict):self.runtime.retry('owner',row['id'],command_revision=0,task_revision=0)
        queued=self.runtime.retry('owner',row['id'],command_revision=current['revision'],task_revision=0)
        self.assertEqual(queued['state'],'queued')
        with self.assertRaises(WorkspaceBusy):self.runtime.retry('owner',row['id'],command_revision=current['revision'],task_revision=0)
        self.assertEqual(self.runtime.run_next()['state'],'completed')
        self.assertEqual(len(self.calls),1)

    def test_second_runtime_cannot_adopt_live_pending_ticket(self):
        row=self.submit()
        other=BackgroundCommands(self.tasks,self.root,lambda row:self.fail('live command adopted'))
        self.assertEqual(other.inspect('owner',self.task)[0]['state'],'queued')
        self.assertIsNone(other.run_next())
        self.assertEqual(self.runtime.store.read('owner',row['id'])['state'],'queued')

    def test_invalid_handler_result_is_recorded_as_failure(self):
        self.runtime.execute=lambda row:{'process_handle':object()}
        self.submit()
        self.assertEqual(self.runtime.run_next()['state'],'failed')

    def test_actual_process_exit_quarantines_command_without_execution(self):
        code='''
import os,sys
from pathlib import Path
from harness.command_runtime import BackgroundCommands
from harness.task_store import TaskStore
root=Path(sys.argv[1]);store=TaskStore(root/'tasks.sqlite3')
runtime=BackgroundCommands(store,root,lambda row:None)
runtime.submit('owner',sys.argv[2],'crash-command','fixture',{'expected_revision':0})
os._exit(17)
'''
        result=subprocess.run([sys.executable,'-X','utf8','-B','-c',code,str(self.root),self.task],
            cwd=Path(__file__).resolve().parents[2],capture_output=True,encoding='utf-8',
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,timeout=30)
        self.assertEqual(result.returncode,17,result.stdout+result.stderr)
        restarted=BackgroundCommands(self.tasks,self.root,lambda row:self.fail('automatic post-restart execution'))
        self.assertEqual(restarted.inspect('owner',self.task)[0]['state'],'interrupted')
        self.assertIsNone(restarted.run_next())
