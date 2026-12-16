"""Host and origin boundaries through real middleware and isolated SQLite."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from web.conversation_api import register_conversation_routes
from web.conversation_store import ConversationStore


class LocalHttpBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / 'chats.sqlite3')
        self.patch = patch('web.conversation_api.get_conversation_store', return_value=self.store)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.app = Flask(__name__)
        register_conversation_routes(self.app)

    def run_turn(self, transport, session, request_id, handle, kind='message'):
        import json
        from types import SimpleNamespace
        from flask import g
        from web.conversation_api import handle_saved_chat
        from web.streaming_v2 import make_streaming_response

        agent = SimpleNamespace(handle=handle)
        with self.app.test_request_context('/'):
            g.chat_owner = 'owner'
            if transport == 'http':
                result, error = handle_saved_chat(dict(session_id=session, prompt='本轮',
                    request_id=request_id, request_kind=kind), agent)
                return error[1] if error else result['success']
            response = make_streaming_response('本轮', session, request_id=request_id, request_kind=kind,
                get_agent=lambda: agent, get_original_schedule=dict, conversation_store_factory=lambda: self.store)
            if isinstance(response, tuple):
                return response[1]
            try:
                events = [json.loads(frame[6:]) for frame in response.response if frame.startswith(b'data: ')]
            finally:
                response.close()
            terminal = [e['type'] for e in events if e['type'] in ('error', 'result', 'canceled')]
            self.assertEqual(len(terminal), 1)
            return terminal == ['result']

    def test_rejected_heavy_result_is_not_published_by_either_json_endpoint(self):
        from types import SimpleNamespace
        from web.chat_api import register_chat_routes

        def answer(**kwargs):
            return dict(success=True, mode='heavy', policy_decision={'decision': 'reject'},
                        validation_result={'is_valid': True}, explanation_admitted=True,
                        natural_language_plan='withheld', optimized_schedule={'A': []})

        register_chat_routes(self.app, get_agent=lambda: SimpleNamespace(handle=answer), get_original_schedule=dict)
        client = self.app.test_client()
        for endpoint in ('general_chat', 'agent_chat'):
            with self.subTest(endpoint=endpoint):
                sid = client.post('/api/conversations', json={}).get_json()['session_id']
                payload = client.post('/api/' + endpoint, json={'session_id': sid, 'prompt': 'fixture'}).get_json()
                self.assertFalse(payload['success'])
                self.assertEqual(payload['policy_decision']['decision'], 'reject')
                self.assertNotIn('optimized_schedule', payload)
                self.assertNotIn('natural_language_plan', payload)
                history = client.get('/api/conversations/' + sid).get_json()
                self.assertEqual(history['conversation']['turns'][0]['state'], 'failed')

    def test_missing_admission_rejects_in_both_transports(self):
        for transport in ('http', 'sse'):
            with self.subTest(transport=transport):
                sid = self.store.create('owner')
                result = self.run_turn(transport, sid, 'missing-' + sid,
                                       lambda **kwargs: dict(success=True, mode='heavy'))
                self.assertIs(result, False)
                self.assertEqual(self.store.read('owner', sid)['turns'][0]['state'], 'failed')

    def test_correction_admission_and_conflict_match_across_transports(self):
        from web.chat_requests import chat_requests

        for transport in ('http', 'sse'):
            with self.subTest(transport=transport):
                sid = self.store.create('owner')
                prior = 'old-' + sid
                self.store.begin(sid, prior, '旧输入', 'message')
                record = chat_requests.begin(sid, prior)
                self.addCleanup(chat_requests.finish, record)
                seen = []

                def answer(**kwargs):
                    seen.append(kwargs['correction_context'])
                    return dict(success=True, mode='light', content='已答复')

                self.assertEqual(self.run_turn(transport, sid, prior, answer, 'correction'), 409)
                self.assertFalse(record.stop_event.is_set())
                self.assertTrue(self.run_turn(transport, sid, 'new-' + sid, answer, 'correction'))
                self.assertTrue(record.stop_event.is_set())
                self.assertEqual(seen, [[{'role': 'user', 'content': '旧输入'}]])
                turns = self.store.read('owner', sid)['turns']
                self.assertEqual([t['state'] for t in turns], ['canceled', 'completed'])
                self.assertEqual([r['request_id'] for r in chat_requests.status(sid)], [prior])

    def test_completion_writes_once_and_keeps_pending_card_across_transports(self):
        from web.chat_requests import chat_requests

        card = {'location_name': '徐水东', 'affected_train_ids': ['G1215'], 'is_complete': False}
        for transport in ('http', 'sse'):
            with self.subTest(transport=transport):
                sid = self.store.create('owner')
                def incomplete(**kwargs):
                    return dict(success=True, mode='incomplete', chat_message='请补充时长', accident_card=card)

                with patch.object(self.store, 'finish', wraps=self.store.finish) as finish:
                    self.assertTrue(self.run_turn(transport, sid, 'part-' + sid, incomplete))
                    self.assertEqual(finish.call_count, 1)
                context = self.store.context(sid)
                self.assertEqual(context['accident_card'], card)
                self.assertEqual(context['last_intent'], 'incomplete')
                self.assertEqual(context['entities'], {'train_id': 'G1215', 'station_name': '徐水东'})
                self.assertFalse(chat_requests.status(sid))

    def test_failure_returned_after_stop_preserves_cancellation(self):
        from web.chat_requests import chat_requests

        def stopped(**kwargs):
            kwargs['cancel_event'].set()
            return dict(success=False, message='late failure')

        for transport in ('http', 'sse'):
            with self.subTest(transport=transport):
                sid = self.store.create('owner')
                self.assertFalse(self.run_turn(transport, sid, 'stop-' + sid, stopped))
                turn = self.store.read('owner', sid)['turns'][0]
                self.assertEqual((turn['state'], turn['reply']), ('canceled', ''))
                self.assertFalse(chat_requests.status(sid))

    def test_duplicate_correction_rolls_back_without_canceling_the_previous_turn(self):
        sid = self.store.create('owner')
        self.store.begin(sid, 'closed-id', '历史', 'message')
        self.store.finish('closed-id', 'completed', '历史回复')
        self.store.begin(sid, 'current-id', '上一轮', 'message')
        with self.assertRaises(ValueError):
            self.store.begin(sid, 'closed-id', '重复', 'correction')
        self.assertEqual([row['state'] for row in self.store.read('owner', sid)['turns']],
                         ['completed', 'running'])

    def test_failed_turn_write_releases_slot_and_cannot_save_success(self):
        import sqlite3
        from web.chat_requests import chat_requests

        def answer(**kwargs):
            return dict(success=True, mode='light', content='答复')

        original = self.store.finish
        def fail_completion(request_id, state, *args):
            if state == 'completed':
                raise sqlite3.OperationalError('controlled write failure')
            return original(request_id, state, *args)

        for transport in ('http', 'sse'):
            with self.subTest(transport=transport):
                sid = self.store.create('owner')
                with patch.object(self.store, 'finish', side_effect=fail_completion):
                    if transport == 'http':
                        with self.assertRaises(sqlite3.OperationalError):
                            self.run_turn(transport, sid, 'fail-' + sid, answer)
                    else:
                        with self.assertLogs('web.streaming_v2', 'ERROR'):
                            self.assertFalse(self.run_turn(transport, sid, 'fail-' + sid, answer))
                self.assertFalse(chat_requests.status(sid))
                self.assertTrue(self.run_turn(transport, sid, 'retry-' + sid, answer))
                self.assertEqual([row['state'] for row in self.store.read('owner', sid)['turns']],
                                 ['failed', 'completed'])

    def test_thread_start_failure_releases_the_turn(self):
        from web.chat_requests import chat_requests

        sid = self.store.create('owner')
        with patch('web.streaming_v2.threading.Thread.start', side_effect=RuntimeError('start failure')):
            with self.assertRaisesRegex(RuntimeError, 'start failure'):
                self.run_turn('sse', sid, 'start-' + sid, None)
        self.assertFalse(chat_requests.status(sid))
        self.assertEqual(self.store.read('owner', sid)['turns'][0]['state'], 'failed')

    def test_refused_conditional_update_does_not_change_context(self):
        sid = self.store.create('owner')
        self.store.begin(sid, 'current-id', '输入', 'message')
        with self.store._db() as db:
            db.execute("CREATE TRIGGER decline BEFORE UPDATE ON turns BEGIN SELECT RAISE(IGNORE); END")
        accepted = self.store.finish('current-id', 'completed', '草稿', {'train_id': 'A'}, 'dispatch')
        self.assertFalse(accepted)
        self.assertEqual(self.store.context(sid)['entities'], {})

    def test_foreign_host_is_rejected_before_cookie_or_session_creation(self):
        for method in ('get', 'post'):
            with self.subTest(method=method):
                response = getattr(self.app.test_client(), method)(
                    '/api/conversations', base_url='http://rebound.invalid:8081',
                    headers={'Origin': 'http://rebound.invalid:8081'},
                    **({'json': {}} if method == 'post' else {}))
                self.assertEqual(response.status_code, 403)
                self.assertNotIn('Set-Cookie', response.headers)
        with self.store._db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM conversations').fetchone()[0], 0)

    def test_malformed_cancel_does_not_stop_the_whole_session(self):
        from web.chat_requests import ChatRequests

        client = self.app.test_client()
        session = client.post('/api/conversations', json={}).get_json()['session_id']
        path = f'/api/conversations/{session}/cancel'
        requests = ChatRequests()
        with patch('web.conversation_api.chat_requests', requests):
            active = requests.begin(session, 'request-1')
            for raw in ('{', '[]', 'null', 'false', '["request-1"]',
                        '{"request_id":null}', '{"requestId":"request-1"}'):
                response = client.post(path, data=raw, content_type='application/json')
                self.assertEqual(response.status_code, 400)
                self.assertFalse(active.stop_event.is_set())
            self.assertEqual(client.post(path, json={}).status_code, 200)
            self.assertTrue(active.stop_event.is_set())
            requests.finish(active)
            other = requests.begin(session, 'request-2')
            self.assertEqual(client.post(path).status_code, 200)
            self.assertTrue(other.stop_event.is_set())

    def test_late_targeted_stop_does_not_cancel_new_request(self):
        from web.chat_requests import ChatRequests

        client = self.app.test_client()
        session = client.post('/api/conversations', json={}).get_json()['session_id']
        path = f'/api/conversations/{session}/cancel'
        requests = ChatRequests()
        with patch('web.conversation_api.chat_requests', requests):
            active = requests.begin(session, 'request-2')
            receipt = client.post(path, json={'request_id': 'request-1'}).get_json()
            self.assertTrue(receipt['stop_registered'])
            self.assertEqual(receipt['canceled_requests'], [])
            self.assertFalse(active.stop_event.is_set())
            receipt = client.post(path, json={'request_id': 'request-2'}).get_json()
            self.assertEqual(receipt['canceled_requests'], ['request-2'])
            self.assertTrue(active.stop_event.is_set())

    def test_stream_cancellation_records_terminal_state_and_releases_session(self):
        from threading import Event
        from web.chat_requests import chat_requests
        from web.streaming_v2 import make_streaming_response

        client = self.app.test_client()
        session = client.post('/api/conversations', json={}).get_json()['session_id']
        path = f'/api/conversations/{session}'
        entered = Event()

        class WaitingAgent:
            def handle(self, *, cancel_event, **kwargs):
                entered.set()
                cancel_event.wait(5)
                return {'success': False, 'message': 'late response'}

        response = make_streaming_response('query', session, request_id='request-1',
            get_agent=WaitingAgent, get_original_schedule=dict, conversation_store_factory=lambda: self.store)
        try:
            stream = iter(response.response)
            self.assertIn(b'"start"', next(stream))
            self.assertTrue(entered.wait(3))
            receipt = client.post(path + '/cancel', json={'request_id': 'request-1'}).get_json()
            self.assertEqual(receipt['canceled_requests'], ['request-1'])
            self.assertIn(b'"canceled"', next(stream))
        finally:
            response.close()
        self.assertEqual(chat_requests.status(session), [])
        turn = client.get(path).get_json()['conversation']['turns'][0]
        self.assertEqual(turn['state'], 'canceled')
        self.assertNotEqual(turn['reply'], 'late response')

    def test_streamed_dispatch_receipt_requires_an_open_chat_turn(self):
        import json
        from types import SimpleNamespace
        from web.chat_requests import chat_requests
        from web.streaming_v2 import make_streaming_response

        for closed in (False, True):
            with self.subTest(closed=closed):
                session = self.store.create('owner')
                request_id = 'receipt-' + session

                def handle(**kwargs):
                    if closed:
                        # A different writer closed the turn without a local stop event.
                        self.store.finish(request_id, 'canceled')
                    return {'success': True, 'mode': 'dispatch_task',
                            'task_id': 'task-1', 'chat_message': '登记回执'}

                response = make_streaming_response(
                    '调度', session, request_id=request_id, get_agent=lambda: SimpleNamespace(handle=handle),
                    get_original_schedule=dict, conversation_store_factory=lambda: self.store)
                try:
                    events = [json.loads(row[6:]) for row in response.response if row.startswith(b'data: ')]
                finally:
                    response.close()
                terminal = [e for e in events if e['type'] in ('error', 'result', 'canceled')]
                self.assertEqual([e['type'] for e in terminal], ['error' if closed else 'result'])
                self.assertEqual(chat_requests.status(session), [])
                turn = self.store.read('owner', session)['turns'][0]
                self.assertEqual(turn['state'], 'canceled' if closed else 'completed')
                self.assertEqual(turn['reply'], '' if closed else '登记回执')
                if not closed:
                    self.assertEqual(terminal[0]['data']['task_id'], 'task-1')

    def test_commands_require_object_and_integer_revision_before_dispatch(self):
        from web.task_api import register_task_routes
        from web.workspace_api import register_rolling_horizon_routes

        app = Flask(__name__)
        app.testing = True
        def unexpected_service():
            self.fail("invalid command reached the service")

        register_task_routes(app, service_factory=unexpected_service)
        register_rolling_horizon_routes(app, service_factory=unexpected_service)
        client = app.test_client()
        paths = ['/api/dispatch/tasks/example/' + action for action in ('revise', 'correct', 'confirm', 'resume')]
        for path in paths + ['/api/rolling_horizon/confirm/example']:
            for payload in ([], {}, {'expected_revision': True}, {'expected_revision': '1'}):
                with self.subTest(path=path, payload=payload):
                    response = client.post(path, json=payload)
                    self.assertEqual(response.status_code, 400)
                    self.assertFalse(response.get_json()['success'])

    def test_local_hosts_accept_dynamic_ports_and_still_reject_cross_origin(self):
        for origin in ('http://localhost:31911', 'http://127.0.0.1:31912', 'http://[::1]:31913'):
            with self.subTest(origin=origin):
                response = self.app.test_client().post('/api/conversations', base_url=origin,
                    headers={'Origin': origin}, json={})
                self.assertEqual(response.status_code, 201)
                rejected = self.app.test_client().post('/api/conversations', base_url=origin,
                    headers={'Origin': 'http://other.invalid'}, json={})
                self.assertEqual(rejected.status_code, 403)

    def test_malformed_authorities_and_local_hostname_suffixes_are_rejected(self):
        from werkzeug.test import EnvironBuilder,run_wsgi_app
        for host in ('user@localhost','localhost.evil.invalid','localhost:invalid',
                     'localhost:70000','localhost/evil','127.0.0.1.evil.invalid'):
            with self.subTest(host=host):
                # The test client's cookie/redirect URL parser rejects invalid
                # ports itself. Feed WSGI directly to inspect the server guard.
                environ=EnvironBuilder(path='/api/conversations').get_environ()
                environ['HTTP_HOST']=host
                _,status,headers=run_wsgi_app(self.app,environ,buffered=True)
                self.assertIn(int(status.split()[0]),(400,403))
                self.assertNotIn('Set-Cookie',headers)
