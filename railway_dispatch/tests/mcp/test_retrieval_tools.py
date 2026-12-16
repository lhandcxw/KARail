"""Optional MCP contracts, real product reads and explicitly injected failures."""
import threading
import json
from importlib.util import find_spec
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

if find_spec('jsonschema') is None:
    raise unittest.SkipTest('MCP tests require jsonschema')

from jsonschema.validators import validator_for
from harness.tool_runtime import ToolResultError, observe_tools, tool_stage
from railway_agent.adapters.retrieval_tools import RetrievalReadTools, retrieval_contracts
from railway_agent.request_budget import request_scope


class RetrievalToolTests(unittest.TestCase):
    def setUp(self):
        _, schemas = retrieval_contracts()
        validators = {name: validator_for(schema)(schema).validate for name, schema in schemas.items()}
        self.tools = RetrievalReadTools(validators)
        self.events = []

    def invoke(self, name, arguments):
        with observe_tools(self.events.append), tool_stage('MCP'):
            return self.tools.invoke(name, arguments, call_id='test-request')

    def test_actual_fact_read_has_source_fingerprints_and_one_execution(self):
        result = self.invoke('retrieve_l1_facts', {'user_input': 'G1215在徐水东站故障，预计5分钟'})
        self.assertTrue(result['success'])
        self.assertTrue(result['data']['has_train_scope'])
        self.assertTrue(result['data']['source_files'])
        self.assertTrue(all(len(digest) == 64 for digest in result['data']['source_files'].values()))
        self.assertEqual([event['status'] for event in self.events], ['running', 'completed'])
        self.assertEqual(len({event['execution_id'] for event in self.events}), 1)
        self.assertEqual(self.events[-1]['stage'], 'MCP')
        self.assertEqual(self.events[-1]['call_id'], 'test-request')

    def test_actual_disabled_and_empty_queries_retain_distinct_status(self):
        disabled = self.invoke('retrieve_knowledge', {'layer': 'LIGHT', 'query': '调度参考', 'enabled': False})
        empty = self.invoke('retrieve_knowledge', {'layer': 'LIGHT', 'query': ''})
        self.assertEqual(disabled['data']['status'], 'disabled')
        self.assertEqual(empty['data']['status'], 'no_match')
        self.assertEqual(disabled['data']['sources'], [])
        self.assertEqual(empty['data']['sources'], [])

    def test_malformed_and_write_calls_are_observed_before_execution(self):
        with patch('railway_agent.adapters.retrieval_tools.retrieve_context') as reader:
            with self.assertRaises(ValueError):
                self.invoke('retrieve_knowledge', {'layer': 'LIGHT', 'query': '参考', 'enabled': 'false'})
            with self.assertRaises(PermissionError):
                self.invoke('dispatch_solve_skill', {})
            reader.assert_not_called()
        self.assertEqual([event['error_code'] for event in self.events if event['status'] == 'failed'],
                         ['invalid_arguments', 'permission_denied'])

    def test_malformed_result_is_not_admitted(self):
        with patch('railway_agent.adapters.retrieval_tools.retrieve_context',
                   return_value={'status': 'retrieved', 'sources': 'invalid-fixture'}):
            with self.assertRaises(ToolResultError):
                self.invoke('retrieve_knowledge', {'layer': 'LIGHT', 'query': '参考'})
        self.assertEqual(self.events[-1]['error_code'], 'invalid_result')

    def test_existing_cooperative_budget_cancels_before_reader(self):
        stopped = threading.Event()
        stopped.set()
        with patch('railway_agent.adapters.retrieval_tools.retrieve_context') as reader:
            with request_scope(30, cancel_event=stopped), self.assertRaises(TimeoutError):
                self.invoke('retrieve_knowledge', {'layer': 'LIGHT', 'query': '参考'})
            reader.assert_not_called()
        self.assertEqual(self.events[-1]['status'], 'canceled_or_timed_out')

    def test_output_validator_registration_is_required(self):
        with self.assertRaises(ValueError):
            RetrievalReadTools({})

    @unittest.skipUnless(find_spec('mcp'), 'MCP SDK is optional')
    def test_mcp_projection_separates_invalid_result_from_invalid_arguments(self):
        import anyio
        import mcp_types as types
        from mcp.server.lowlevel import Server
        from railway_agent.adapters.mcp_server import create_server
        from harness.service_observations import ServiceObservationStore
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        observations=ServiceObservationStore(Path(directory.name)/'service_observations.sqlite3')
        # Capture the actual registered SDK callback; only the bad domain result
        # is injected. Normal stdio transport is verified by validate_mcp_live.
        with patch('railway_agent.adapters.mcp_server.Server', wraps=Server) as constructor:
            create_server(observations=observations)
            handler = constructor.call_args.kwargs['on_call_tool']
        params = types.CallToolRequestParams(name='retrieve_knowledge',
            arguments={'layer': 'LIGHT', 'query': '参考'})
        with patch('railway_agent.adapters.retrieval_tools.retrieve_context',
                   return_value={'status': 'retrieved', 'content': 'invalid-result-fixture-marker'}), \
                self.assertLogs('railway_agent.adapters.mcp_server', level='INFO'):
            response = anyio.run(handler, None, params)
        self.assertTrue(response.is_error)
        self.assertEqual(response.meta['railway/output_validation'], 'rejected')
        self.assertEqual(response.meta['railway/tool_events'][-1]['error_code'], 'invalid_result')
        self.assertEqual(response.structured_content['message'], '工具输出格式不符合契约，请查看服务日志')
        self.assertNotIn('invalid-result-fixture-marker', json.dumps(response.model_dump(mode='json')))
        record=observations.read(response.meta['railway/observation_id'])
        self.assertEqual(record['request']['state'],'failed')
        self.assertEqual(record['observation_scope'],'local_service')

    @unittest.skipUnless(find_spec('mcp'), 'MCP SDK is optional')
    def test_unavailable_journal_returns_protocol_error_before_tool_execution(self):
        import anyio,sqlite3
        import mcp_types as types
        from mcp.server.lowlevel import Server
        from mcp.shared.exceptions import MCPError
        from harness.service_observations import ServiceObservationStore
        from railway_agent.adapters.mcp_server import create_server
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        observations=ServiceObservationStore(Path(directory.name)/'service_observations.sqlite3')
        with patch('railway_agent.adapters.mcp_server.Server',wraps=Server) as constructor:
            create_server(observations=observations)
            handler=constructor.call_args.kwargs['on_call_tool']
        params=types.CallToolRequestParams(name='retrieve_knowledge',arguments={'layer':'LIGHT','query':'参考'})
        with patch.object(observations,'call',side_effect=sqlite3.OperationalError('controlled journal failure')), \
                patch('railway_agent.adapters.retrieval_tools.retrieve_context') as reader, \
                self.assertLogs('railway_agent.adapters.mcp_server',level='ERROR'):
            with self.assertRaises(MCPError) as result:anyio.run(handler,None,params)
            self.assertEqual(result.exception.code,-32603)
            reader.assert_not_called()
        self.assertEqual(observations.list(),[])
