"""Real service journal persistence and process ownership; no MCP SDK required."""
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from harness.service_observations import ServiceObservationStore
from harness.schema import SchemaError


class ServiceObservationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'service_observations.sqlite3'
        self.store=ServiceObservationStore(self.path)

    def call(self,identifier='request-first'):
        return self.store.call(identifier,transport='mcp_stdio',method='tools/call',name='query_timetable',arguments={'train_id':'G1215'})

    def test_raw_input_events_and_terminal_receipt_are_persistent(self):
        with self.call() as trace:
            trace.record('tool',{'status':'running','call_id':trace.id})
            trace.record('tool',{'status':'completed','call_id':trace.id})
            trace.finish('completed',{'success':True,'payload_sha256':'a'*64})
        record=ServiceObservationStore(self.path).read('request-first')
        self.assertEqual(record['observation_scope'],'local_service')
        self.assertEqual(record['request']['arguments'],{'train_id':'G1215'})
        self.assertEqual(record['request']['state'],'completed')
        self.assertEqual([row['kind'] for row in record['events']],['lifecycle','tool','tool','lifecycle'])
        self.assertNotIn('owner',record['request']);self.assertNotIn('task_id',record['request'])
        self.assertNotIn('arguments',self.store.list()[0])
        with self.assertRaises(RuntimeError):trace.record('tool',{'status':'late'})

    def test_live_other_instance_is_not_quarantined_and_unfinished_scope_is(self):
        with self.call():
            other=ServiceObservationStore(self.path)
            self.assertEqual(other.read('request-first')['request']['state'],'running')
        self.assertEqual(self.store.read('request-first')['request']['state'],'interrupted')

    def test_actual_worker_exit_is_recorded_as_interruption(self):
        code='''
import os,sys
from harness.service_observations import ServiceObservationStore
store=ServiceObservationStore(sys.argv[1])
with store.call('crashed',transport='mcp_stdio',method='tools/call',name='query',arguments={}):
    os._exit(23)
'''
        result=subprocess.run([sys.executable,'-X','utf8','-B','-c',code,str(self.path)],
            cwd=Path(__file__).resolve().parents[2],capture_output=True,encoding='utf-8',timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.assertEqual(result.returncode,23,result.stdout+result.stderr)
        self.assertEqual(ServiceObservationStore(self.path).read('crashed')['request']['state'],'interrupted')

    def test_future_schema_and_invalid_cursors_are_rejected(self):
        for options in ({'after':-1},{'limit':0},{'after':True}):
            with self.assertRaises(ValueError):self.store.list(**options)
        with sqlite3.connect(self.path) as db:db.execute('PRAGMA user_version=9')
        with self.assertRaises(SchemaError):ServiceObservationStore(self.path)

    def test_finished_receipt_rejects_late_updates(self):
        with self.call() as trace:
            trace.finish('failed',{'error_code':'invalid_arguments'})
            with self.assertRaises(ValueError):trace.record('tool',{'status':'late'})
            with self.assertRaises(ValueError):trace.finish('completed',{})
        self.assertEqual(self.store.read('request-first')['request']['state'],'failed')
