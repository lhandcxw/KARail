"""Owned HTTP observations over SQLite/native graph; phase fixtures are explicit."""
import unittest
from unittest.mock import patch

from flask import Flask, g, request

from railway_agent.orchestration.task_executor import TaskExecutor
from tests.harness.dispatch_fixtures import GraphFixture, ServiceFixture
from web.task_api import register_task_routes


class OperatorObservationsTests(unittest.TestCase):
    def setUp(self):
        fixture = ServiceFixture(self)
        self.fixture = fixture
        self.service, self.store = fixture.service, fixture.store
        self.task_id = fixture.enqueue()
        app = Flask(__name__)
        @app.before_request
        def owner_context():
            g.chat_owner = request.headers.get('X-Test-Owner', 'owner')
        register_task_routes(app, service_factory=lambda: self.service)
        self.client = app.test_client()
        self.url = '/api/dispatch/tasks/' + self.task_id

    def command(self, result):
        runtime = self.service.commands
        row = runtime.submit('owner', self.task_id, 'fixture-command', 'manual', {'expected_revision': 0})
        runtime.execute = lambda command: result
        return runtime.run_next()

    def test_command_list_is_bounded_but_detail_retains_full_receipt(self):
        result = {'proposal': {'proposal_id': 'manual-fixture', 'state': 'rejected', 'summary': {
            'producer': 'human', 'validation_result': {'is_valid': False, 'status': 'invalid',
                'metrics': {'full_schedule': 'x' * 300000},
                'violated_constraints': ['long violation ' * 500] * 500},
            'policy_decision': {'decision': 'reject', 'reason': 'actual fixture refusal'}}}}
        row = self.command(result)
        response = self.client.get(self.url + '/commands')
        self.assertLess(len(response.data), 12000)
        receipt = response.json['commands'][0]
        self.assertFalse(receipt['result']['proposal']['summary']['validation_result']['is_valid'])
        self.assertEqual(receipt['result']['proposal']['summary']['validation_result']['violations_total'], 500)
        self.assertEqual(self.client.get(receipt['detail_url']).json['command']['result'], result)
        self.assertEqual(self.store.events('owner', self.task_id)[-1]['payload']['result'], result)
        self.assertEqual(self.client.get(self.url + '/commands', headers={'X-Test-Owner': 'foreign'}).status_code, 404)
        other = self.store.enqueue(owner='owner', session_id=self.fixture.chat,
            workspace_id=self.fixture.workspace.id, request_key='other', request={'user_input': 'other task'})
        self.assertEqual(self.client.get('/api/dispatch/tasks/' + other + '/commands/' + row['id']).status_code, 404)

    def test_command_error_message_survives_projection(self):
        self.command({'error_type': 'CommandInterrupted', 'message': 'Explicit monitor failure', 'retry_required': True})
        value = self.client.get(self.url + '/commands').json['commands'][0]['result']
        self.assertEqual(value['message'], 'Explicit monitor failure')
        self.assertTrue(value['retry_required'])

    def exhausted(self):
        fixture = GraphFixture(self)
        fixture.rejections = 100
        result = TaskExecutor(self.store, self.fixture.root, fixture.services(), max_attempts=2,
            contract_version='karail_dispatch_graph_v5').run_next(self.fixture.workspace.id)
        self.assertEqual(result['state'], 'needs_manual')
        return fixture

    def test_handoff_summarizes_native_attempts_without_executing_again(self):
        fixture = self.exhausted()
        before = self.store.read('owner', self.task_id)
        calls = list(fixture.calls)
        response = self.client.get(self.url + '/handoff')
        self.assertEqual(response.status_code, 200)
        view = response.json['handoff']
        self.assertEqual(view['attempts_total'], 2)
        self.assertEqual(view['source_status'], 'needs_manual')
        self.assertEqual(view['attempts'][0]['policy']['decision'], 'reject')
        self.assertEqual(view['terminal']['stage'], 'terminal_L3')
        self.assertLess(len(response.data), 40000)
        full = self.client.get(view['source_url'])
        self.assertEqual(full.json['source']['state']['identity']['run_id'], before['run_id'])
        self.assertEqual(len(full.json['source']['state']['dispatch']['history']), 2)
        self.assertEqual(fixture.calls, calls)
        self.assertEqual(self.store.read('owner', self.task_id), before)
        self.assertIsNone(self.service._engine)

    def test_missing_validation_is_not_reported_as_invalid(self):
        from railway_agent.orchestration.operator_observations import validation_summary
        self.assertIsNone(validation_summary(None))
        self.assertIsNone(validation_summary({})['is_valid'])

    def test_snapshot_failure_has_reason_without_invented_solver_attempt(self):
        from dataclasses import replace
        fixture = GraphFixture(self)
        def unavailable(*args):
            raise ValueError('Explicit snapshot fixture failure')
        services = replace(fixture.services(), build_snapshot=unavailable)
        TaskExecutor(self.store, self.fixture.root, services, contract_version='karail_dispatch_graph_v5').run_next(self.fixture.workspace.id)
        view = self.client.get(self.url + '/handoff').json['handoff']
        self.assertEqual(view['failure_stage'], 'snapshot')
        self.assertIn('Explicit snapshot fixture failure', view['display_text'])
        self.assertEqual(view['attempts_total'], 0)
        self.assertIsNone(view['terminal'])

    def test_handoff_foreign_owner_and_foreign_run_are_rejected(self):
        self.exhausted()
        self.assertEqual(self.client.get(self.url + '/handoff', headers={'X-Test-Owner': 'foreign'}).status_code, 404)
        self.assertEqual(self.client.get(self.url + '/handoff/source?run_id=not-this-task').status_code, 404)

    def test_handoff_does_not_label_missing_checkpoint_as_solver_failure(self):
        value = self.client.get(self.url + '/handoff').json['handoff']
        self.assertEqual(value['status'], 'not_recorded')
        self.assertEqual(value['attempts'], [])
        self.assertIsNone(value['reason'])

    def test_handoff_rejects_concurrent_task_revision_change(self):
        self.exhausted()
        original = self.store.read
        count = 0
        def changed(owner, task_id):
            nonlocal count
            count += 1
            value = original(owner, task_id)
            if count > 1:
                value = dict(value, revision=value['revision'] + 1)
            return value
        with patch.object(self.store, 'read', side_effect=changed):
            self.assertEqual(self.client.get(self.url + '/handoff').status_code, 409)

    def test_manual_history_cannot_hide_retained_automatic_evidence(self):
        import json
        self.exhausted()
        original = self.store.read('owner', self.task_id)
        # Explicit journal-pressure fixture, not 51 claims of real manual solves.
        with self.store._db(write=True) as db:
            for version in range(2, 53):
                request = json.dumps({'user_input': 'manual history fixture',
                    'manual_proposal': {'schedule': {}, 'padding': 'x' * 1000}})
                db.execute('INSERT INTO task_inputs VALUES(?,?,?,?,?)',
                    (self.task_id, str(version), request, 'manual_timetable', original['updated'] + version))
                db.execute('INSERT INTO task_runs VALUES(?,?,?,?,?,?,?)',
                    ('manual_fixture_' + str(version), self.task_id, str(version), original['workspace_version'],
                     'superseded', original['updated'] + version, original['updated'] + version))
        response = self.client.get(self.url + '/handoff')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['handoff']['status'], 'recorded')
        self.assertEqual(response.json['handoff']['source_identity']['run_id'], original['run_id'])
        self.assertEqual(response.json['handoff']['attempts_total'], 2)

    def test_initialization_error_is_visible_without_a_graph_checkpoint(self):
        with self.fixture.workspace.guard() as guard:
            lease = self.store.claim_next(guard, 'explicit-initialization-fixture')
            self.store.finish_run(guard, lease, 'recovery_pending', {
                'error': "RuntimeError('controlled initialization outage')", 'phase': 'initialization',
                'workflow_contract': {'version': 'karail_dispatch_graph_v5', 'max_attempts': 3}})
        recovery = self.client.get(self.url + '/recovery').json['recovery']
        self.assertEqual(recovery['execution_error'], "RuntimeError('controlled initialization outage')")
        self.assertIn('controlled initialization outage', recovery['display_text'])
        self.assertTrue(recovery['resume_allowed'])
        self.assertEqual(recovery['expected_next_stage'], 'L1')
        handoff = self.client.get(self.url + '/handoff').json['handoff']
        self.assertEqual(handoff['status'], 'not_recorded')
        self.assertIn('controlled initialization outage', handoff['display_text'])
        self.assertIsNone(self.service._engine)

    def test_historical_failure_is_labelled_with_current_task_state(self):
        self.exhausted()
        original = self.store.read('owner', self.task_id)
        with self.fixture.workspace.guard() as guard:
            self.store.revise_waiting(guard, owner='owner', task_id=self.task_id,
                expected_revision=original['revision'], request={'user_input': 'explicit revised input'},
                reason='explicit_test_revision')
        handoff = self.client.get(self.url + '/handoff').json['handoff']
        self.assertTrue(handoff['historical'])
        self.assertEqual(handoff['task_state'], 'queued')
        self.assertIn('当前任务状态：排队等待', handoff['display_text'])
        self.assertIn('历史自动阶段', handoff['display_text'])

    def test_rolling_panel_retains_owned_recent_task_without_blocking_workspace(self):
        from web.workspace_api import register_rolling_horizon_routes
        register_rolling_horizon_routes(self.client.application, service_factory=lambda: self.service)
        current = self.client.get('/api/rolling_horizon/state').json
        self.assertEqual(current['task_panel']['id'], self.task_id)
        self.assertEqual(current['task_panel']['panel_context'], 'active')
        self.store.request_stop('owner', self.task_id)
        self.store.enqueue(owner='foreign', session_id='foreign-chat', workspace_id=self.fixture.workspace.id,
            request_key='foreign-later', request={'user_input': 'foreign queue'})
        recent = self.client.get('/api/rolling_horizon/state').json
        self.assertIsNone(recent['pending_task'])
        self.assertEqual(recent['task_panel']['id'], self.task_id)
        self.assertEqual(recent['task_panel']['state'], 'terminated')
        self.assertEqual(recent['task_panel']['panel_context'], 'recent')
        self.assertFalse(recent['workspace_blocked'])
        self.assertIsNone(self.service._engine)
        self.assertTrue(self.client.get(self.url).json['task']['input_revision_supported'])
        rolling = self.store.enqueue(owner='owner', session_id='rolling-owner', workspace_id=self.fixture.workspace.id,
            request_key='rolling-controls', request={'user_input': 'structured rolling fixture', 'rolling_request': {}})
        task = self.client.get('/api/dispatch/tasks/' + rolling).json['task']
        self.assertFalse(task['input_revision_supported'])


if __name__ == '__main__':
    unittest.main()
