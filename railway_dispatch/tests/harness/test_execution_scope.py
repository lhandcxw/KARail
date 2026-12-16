"""Cancellation-monitor boundaries over real leases and isolated SQLite."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from harness.ownership import WorkspaceLock
from harness.task_store import TaskStore
from railway_agent.orchestration.execution_control import stop_monitor


class ExecutionScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=TaskStore(self.root/'tasks.sqlite3')
        self.store.register_workspace('scope','v1')
        self.task=self.store.enqueue(owner='owner',session_id='chat',workspace_id='scope',
            request_key='scope',request={'user_input':'real lease cancellation boundary'})

    def test_already_requested_stop_is_seen_before_execution_enters(self):
        with WorkspaceLock(self.root/'locks','scope').hold() as guard:
            lease=self.store.claim_next(guard,'worker');self.store.request_stop('owner',self.task)
            with stop_monitor(self.store,lease) as cancel:
                self.assertTrue(cancel.is_set(),'existing durable stop was not checked at entry')

    def test_monitor_read_failure_cancels_and_reaches_foreground(self):
        with WorkspaceLock(self.root/'locks','scope').hold() as guard:
            lease=self.store.claim_next(guard,'worker')
            original=self.store.stop_requested;calls=[]
            def read(current):
                calls.append(True)
                if len(calls)>1:raise sqlite3.OperationalError('controlled stop-reader outage')
                return original(current)
            with patch.object(self.store,'stop_requested',side_effect=read):
                with self.assertRaisesRegex(RuntimeError,'停止监控'):
                    with stop_monitor(self.store,lease) as cancel:
                        self.assertTrue(cancel.wait(2),'monitor failed without notifying execution')

    def test_native_tools_use_one_task_sink_and_restore_outer_request_after_error(self):
        from harness.tool_runtime import observe_tools
        from models.data_loader import get_trains_pydantic,get_stations_pydantic
        from railway_agent.adapters.skill_registry import SkillRegistry
        from railway_agent.orchestration.execution_scope import task_execution_scope,execution_stage
        from railway_agent.request_budget import current_budget,request_scope
        registry=SkillRegistry(get_trains_pydantic(),get_stations_pydantic());outer=[]
        with WorkspaceLock(self.root/'locks','scope').hold() as guard:
            lease=self.store.claim_next(guard,'worker')
            with request_scope(30) as parent,observe_tools(outer.append):
                with self.assertRaisesRegex(RuntimeError,'controlled callback failure'):
                    with task_execution_scope(self.store,lease,seconds=3600):
                        self.assertLessEqual(current_budget().deadline,parent.deadline)
                        with execution_stage('read'):
                            self.assertTrue(registry.execute('query_timetable',{'train_id':'G1215'}).success)
                            raise RuntimeError('controlled callback failure')
                self.assertIs(current_budget(),parent)
                self.assertEqual(outer,[],'nested task calls were duplicated into outer request sink')
                registry.execute('query_timetable',{'train_id':'G1215'})
                self.assertEqual(len(outer),2)
            self.assertIsNone(current_budget())
            events=self.store.events('owner',self.task)
            tools=[e for e in events if e['kind']=='tool'];stages=[e for e in events if e['kind']=='stage']
            self.assertEqual(len(tools),2)
            self.assertEqual(stages[-1]['payload']['status'],'failed')
            self.assertTrue(all(e['payload']['execution_context']['identity']['run_id']==lease.identity.run_id for e in tools))
            self.assertEqual(self.store.tool_audit('owner',self.task)['calls'][0]['execution_context']['scope'],'task_run')
