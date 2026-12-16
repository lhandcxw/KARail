"""Chat evidence, dispatch response fields and SSE delivery contracts."""
import json
import queue
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from railway_agent.agents import LLMAgent
from web.http_utils import evidence_fields, admission_fields, has_admission
from web.streaming_v2 import make_streaming_response


class EvidenceTransportTests(unittest.TestCase):
    @staticmethod
    def _failed_heavy_result(trace):
        engine = SimpleNamespace(execute_full_workflow=lambda **kwargs:
                                 SimpleNamespace(success=False, message="fixture failure", debug_trace=trace))
        agent = LLMAgent.__new__(LLMAgent)
        agent.session_state = {}
        with patch('railway_agent.llm_workflow_engine.create_workflow_engine', return_value=engine):
            return agent._heavy_mode("fixture", None)

    def test_solver_fallback_preserves_schedule_but_only_l4_supplies_public_metrics(self):
        from railway_agent.dispatch_answer import dispatch_answer
        solver = SimpleNamespace(success=True, schedule={'A': []}, solver_type='mip',
                                 solving_time_seconds=1.234, error_message='',
                                 metrics={'on_time_rate': 1, 'total_delay_seconds': 60})
        trace = {'evaluation_report': {'total_delay_minutes': 0, 'avg_delay_minutes': 7,
                                        'metadata': {'fixed_population_avg_max_delay_minutes': 2}},
                 'solver_result': {'strategies_tested': 2, 'best_scheduler': 'mip'}}
        workflow = SimpleNamespace(success=True, solver_result=solver, debug_trace=trace, message='fixture')
        reply = dispatch_answer(workflow, incomplete_template='{missing}')
        self.assertEqual(reply['optimized_schedule'], solver.schedule)
        self.assertEqual(reply['dispatch_metrics']['computation_time'], 1.23)
        self.assertEqual(reply['dispatch_metrics']['total_delay_minutes'], 0)
        self.assertEqual(reply['dispatch_metrics']['avg_delay_minutes'], 7)
        self.assertEqual(reply['dispatch_metrics']['fixed_population_avg_max_delay_minutes'], 2)
        self.assertIsNone(reply['dispatch_metrics']['on_time_rate'])
        self.assertEqual(reply['comparison_results']['best_solver'], 'mip')
        self.assertFalse(has_admission(reply))

    def test_stream_error_preserves_existing_evidence(self):
        from flask import Flask
        result = {"success": False, "message": "fixture rejection",
                  "policy_decision": {"decision": "reject"},
                  "validation_result": {"is_valid": False},
                  "knowledge_contexts": {"L2": {"status": "unavailable", "sources": []}}}
        agent = SimpleNamespace(handle=lambda **kwargs: result)
        app = Flask(__name__)
        with app.test_request_context('/'), \
                patch('web.streaming_v2._get_chat_context', return_value={}), \
                patch('web.streaming_v2._save_chat_context'):
            response = make_streaming_response('fixture', 'fixture-evidence-session',
                                               get_agent=lambda: agent, get_original_schedule=lambda: {})
            try:
                chunks = b''.join(response.response).decode('utf-8')
            finally:
                response.close()
        events = [json.loads(line[6:]) for line in chunks.splitlines() if line.startswith('data: ')]
        error = next(event for event in events if event['type'] == 'error')
        self.assertEqual(error['policy_decision'], result['policy_decision'])
        self.assertEqual(error['knowledge_contexts'], result['knowledge_contexts'])
        self.assertFalse(error['validation_result']['is_valid'])

    def test_rejected_candidate_records_reach_the_error_projection(self):
        trace = {"policy_decision": {"decision": "reject", "reason": "fixture rejection"},
                 "validation_result": {"is_valid": False},
                 "knowledge_contexts": {"L2": {"status": "retrieved", "sources": []}},
                 "planner_tool_evidence": {"actor": "program_prequery"}}
        result = self._failed_heavy_result(trace)
        self.assertFalse(result["success"])
        self.assertEqual(admission_fields(result)["policy_decision"], trace["policy_decision"])
        self.assertEqual(evidence_fields(result)["planner_tool_evidence"], trace["planner_tool_evidence"])
        self.assertFalse(has_admission(result))

    def test_absent_records_do_not_become_successful_checks(self):
        result = self._failed_heavy_result({})
        self.assertEqual(admission_fields(result), {})
        self.assertFalse(has_admission(result))


class DispatchResponseTests(unittest.TestCase):
    def test_http_and_stream_share_scope_admission_and_delay_fields(self):
        from flask import Flask
        from web.chat_api import register_chat_routes

        original = {'G1': [{'station_code': 'X', 'delay_seconds': 0}]}
        result = {
            'success': True, 'mode': 'heavy', 'accident_card': {'scene_category': '突发故障'},
            'policy_decision': {'decision': 'accept'}, 'explanation_admitted': True,
            'validation_result': {'is_valid': True}, 'eval_grade': 'A',
            'natural_language_plan': '方案', 'fact_evidence': ['记录'],
            'dispatch_metrics': {'total_delay_minutes': 99, 'avg_delay_minutes': 1},
            'optimized_schedule': {'G1': [{'station_code': 'X', 'delay_seconds': 60}]},
        }
        app = Flask(__name__)
        agent = Mock()
        agent.handle.return_value = result
        providers = dict(get_agent=lambda: agent, get_original_schedule=lambda: original)
        register_chat_routes(app, **providers)
        with patch('web.chat_api.handle_saved_chat', side_effect=lambda *a, prepare_result: (prepare_result(result), None)):
            http = app.test_client().post('/api/agent_chat', json={'prompt': '问'}).get_json()
        with patch('web.streaming_v2._get_chat_context', return_value={}), patch('web.streaming_v2._save_chat_context'):
            response = make_streaming_response('问', 'fixture-shared-response', **providers)
            frames = [json.loads(row[6:]) for row in response.response if row.startswith(b'data: ')]
        self.assertEqual(frames[-1]['type'], 'result')
        stream = frames[-1]['data']
        self.assertEqual(http.pop('eval_grade'), 'A')
        self.assertEqual(http.pop('selected_skill'), 'dispatch_solve_skill')
        self.assertIsNone(stream.pop('operations_guide'))
        self.assertEqual(stream, http)
        self.assertEqual(http['delay_statistics']['total_delay_minutes'], 1)
        self.assertEqual(result['dispatch_metrics']['total_delay_minutes'], 99)


class LateQueue(queue.Queue):
    def get(self, block=True, timeout=None):
        if timeout is not None and self.empty() and not getattr(self, 'sent', False):
            self.sent = True
            self.put({'type': 'thinking_end'})
            self.put({'type': 'result', 'data': {'content': '完成'}})
            raise queue.Empty
        return super().get(block, timeout)


class StreamEventsTests(unittest.TestCase):
    def stream(self, events, alive=False):
        self.stop = Event()
        self.worker = Mock()
        self.worker.is_alive.return_value = alive
        with patch('web.streaming_v2.chat_requests') as requests, \
                patch('web.streaming_v2._get_chat_context', return_value={}), \
                patch('web.streaming_v2.queue.Queue', return_value=events), \
                patch('web.streaming_v2.threading') as threading:
            requests.begin.return_value.stop_event = self.stop
            threading.Thread.return_value = self.worker
            response = make_streaming_response('问', 'S', get_agent=Mock(), get_original_schedule=Mock())
        self.assertEqual(response.headers['X-Chat-Session'], 'S')
        self.assertTrue(response.direct_passthrough)
        return response.response

    def decode(self, stream):
        frames = [json.loads(row.decode('utf8')[6:]) for row in stream if row.startswith(b'data: ')]
        self.assertTrue(self.stop.is_set())
        self.worker.join.assert_called_once()
        return frames

    def test_terminal_enqueued_between_timeout_and_worker_exit(self):
        self.assertEqual(self.decode(self.stream(LateQueue())), [
            {'type': 'thinking_end'}, {'type': 'result', 'data': {'content': '完成'}}])

    def test_stream_filters_internal_fields_and_stops_at_first_terminal(self):
        events = queue.Queue()
        events.put({'type': 'thought', 'detail': '详情', 'private': 1})
        events.put({'type': 'error', 'message': '失败', 'private': 1, 'explanation_admitted': False})
        events.put({'type': 'result', 'data': {}})
        self.assertEqual(self.decode(self.stream(events)), [
            {'type': 'thought', 'detail': '详情', 'title': '', 'icon': '', 'layer': 0},
            {'type': 'error', 'message': '失败', 'explanation_admitted': False}])

    def test_cancel_overrides_queued_result(self):
        events = queue.Queue()
        events.put({'type': 'result'})
        stream = self.stream(events)
        self.stop.set()
        self.assertEqual([e['type'] for e in self.decode(stream)], ['canceled'])

    def test_empty_stopped_worker_and_live_heartbeat(self):
        events = Mock()
        events.get.side_effect = events.get_nowait.side_effect = queue.Empty
        self.assertEqual([e['type'] for e in self.decode(self.stream(events))], ['error'])
        stream = self.stream(events, alive=True)
        self.assertEqual(next(stream), b': heartbeat\n\n')
        stream.close()
        self.assertTrue(self.stop.is_set())
        self.worker.join.assert_called_once()


if __name__ == '__main__':
    unittest.main()
