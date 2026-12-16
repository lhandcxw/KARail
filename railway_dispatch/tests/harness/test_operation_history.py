"""Retired diagnostics remain owned, readable history without an execution API."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from web.conversation_store import ConversationStore
from web.conversation_api import COOKIE, register_conversation_routes


class OperationHistoryTests(unittest.TestCase):
    def test_history_ownership_and_no_new_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / 'chat.sqlite3')
            owner = hashlib.sha256(('f' * 64).encode()).hexdigest()
            # Model a pre-retirement persisted record, not a new inference request.
            with store._db() as db:
                db.execute("""INSERT INTO operations
                    (id,owner,endpoint,session_id,request_sha256,state,created,updated,summary)
                    VALUES(?,?,?,?,?,'completed',1,1,'{}')""",
                    ('op_historical', owner, 'workflow_start', 'legacy-session', '0' * 64))
                db.execute("""INSERT INTO operation_events(operation_id,kind,payload,created)
                    VALUES('op_historical','model',?,1)""",
                    ('{"call_id":"historical-model","status":"completed","input_tokens":1,"output_tokens":1}',))
            app = Flask(__name__)
            with patch('web.conversation_api.get_conversation_store', return_value=store):
                register_conversation_routes(app)
                client = app.test_client()
                client.set_cookie(COOKIE, 'f' * 64)
                detail = client.get('/api/operations/op_historical').get_json()['observation']
                self.assertFalse(detail['resumable_dispatch_task'])
                self.assertEqual(detail['operation']['session_id'], 'legacy-session')
                self.assertEqual(detail['models']['recorded_calls'], 1)
                self.assertEqual(client.post('/api/operations', json={}).status_code, 405)
                self.assertEqual(client.post('/api/workflow/start', json={}).status_code, 404)
                self.assertEqual(len(client.get('/api/operations').get_json()['operations']), 1)
                self.assertEqual(client.get('/api/operations?after=-1').status_code, 400)
                client.set_cookie(COOKIE, 'a' * 64)
                self.assertEqual(client.get('/api/operations/op_historical').status_code, 404)
                self.assertEqual(client.get('/api/operations').get_json()['operations'], [])
