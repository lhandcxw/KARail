"""Controlled infrastructure outage, actual snapshot/FCFS/L4 resume, no model."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.task_store import TaskStore,TaskConflict
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.dispatch_service import DispatchService
from railway_agent.orchestration.rolling_execution import RollingExecution


class RollingRecoveryTests(unittest.TestCase):
    def test_backend_inspects_and_resumes_only_failed_stage_without_model_initialization(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);store=TaskStore(root/'tasks.sqlite3')
            def no_model():raise AssertionError('Rolling recovery must not initialize a model')
            service=DispatchService(store,root,lambda:(get_trains_pydantic(),get_stations_pydantic()),no_model,lambda *args:True)
            workspace=service.workspace();train=workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
            # One explicit infrastructure outage. Solver and L4 on resume are real.
            with patch.object(RollingExecution,'_rolling_solve',side_effect=RuntimeError('controlled L3 infrastructure outage')):
                task=workspace.submit_rolling('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
                    'time':stop['arrival_time'],'delay_minutes':5,'solver':'fcfs'},request_key='rolling')
            self.assertEqual(task['state'],'recovery_pending')
            from flask import Flask, g
            from web.task_api import register_task_routes
            app = Flask(__name__)

            @app.before_request
            def owner_context():
                g.chat_owner = 'owner'

            register_task_routes(app, service_factory=lambda: service)
            database = root / 'rolling_checkpoints.sqlite3'
            before = hashlib.sha256(database.read_bytes()).digest()
            with patch.object(service, 'workspace', side_effect=AssertionError('read attached a workspace')), \
                    patch.object(RollingExecution, '_open_rolling', side_effect=AssertionError('read attached stage handlers')):
                response = app.test_client().get('/api/dispatch/tasks/' + task['id'] + '/execution')
                review = service.recovery('owner', task['id'])
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json['available'])
            self.assertEqual(response.json['execution']['persisted_stages'], ['snapshot'])
            self.assertEqual(response.json['execution']['next_nodes'], ['L3'])
            self.assertEqual(hashlib.sha256(database.read_bytes()).digest(), before)
            self.assertFalse((root / 'checkpoints.sqlite3').exists())
            mismatch = dict(task, summary=dict(task['summary'], checkpoint='checkpoints.sqlite3'))
            with patch.object(store, 'read', return_value=mismatch):
                response = app.test_client().get('/api/dispatch/tasks/' + task['id'] + '/execution')
            self.assertEqual(response.status_code, 409)
            self.assertTrue(review['resume_allowed']);self.assertEqual(review['expected_next_stage'],'L3')
            self.assertEqual(review['persisted_stages'],['snapshot'])
            displaced = database.with_suffix('.isolated-copy')
            database.rename(displaced)
            try:
                blocked = service.recovery('owner', task['id'])
                self.assertFalse(blocked['resume_allowed'])
                self.assertIn('检查点缺失', blocked['display_text'])
                with self.assertRaises(TaskConflict):
                    service.resume('owner',task['id'],expected_revision=blocked['revision'],expected_next_stage='snapshot')
                self.assertFalse(database.exists())
            finally:
                displaced.rename(database)
            with patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('snapshot was replayed')):
                result=service.resume('owner',task['id'],expected_revision=review['revision'],expected_next_stage='L3')
            self.assertEqual(result['state'],'awaiting_confirmation')
            self.assertIsNone(service._engine)
            self.assertTrue(workspace.candidate(result)['l4_result']['validation_result']['is_valid'])
