"""Capability, portable-result and cancellation contracts using explicit fixtures."""
import unittest
from harness.tool_runtime import ToolRuntime,ToolResultError
from harness.tool_audit import summarize_tool_events
from railway_agent.adapters.tool_protocol import validate_tool_arguments


class ToolRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.events=[];self.calls=[]
        self.runtime=ToolRuntime({'allowed'},argument_validator=validate_tool_arguments,
            budget_check=lambda label:None,observer=self.events.append)

    def invoke(self,**options):
        return self.runtime.invoke(options.pop('name','allowed'),options.pop('arguments',{}),
            options.pop('function',lambda:self.calls.append(True) or {'success':True}),
            schema={'type':'object','properties':{},'additionalProperties':False},
            result_validator=lambda payload:None,result_contract='explicit_fixture_v1',**options)

    def test_denied_or_invalid_calls_do_not_execute(self):
        with self.assertRaises(PermissionError):self.invoke(name='write_tool')
        with self.assertRaises(ValueError):self.invoke(arguments={'unexpected':True})
        self.assertEqual(self.calls,[])
        self.assertEqual([row['error_code'] for row in self.events if row['status']=='failed'],['permission_denied','invalid_arguments'])

    def test_nonfinite_or_process_results_are_rejected(self):
        for result in ({'value':float('inf')},{'handle':object()},[]):
            with self.assertRaises(ToolResultError):self.invoke(function=lambda:result)
        self.assertTrue(all(row['error_code']=='invalid_result' for row in self.events if row['status']=='failed'))

    def test_cancellation_and_no_match_have_different_outcomes(self):
        def canceled():raise TimeoutError('controlled fixture cancellation')
        with self.assertRaises(TimeoutError):self.invoke(function=canceled)
        self.assertEqual(self.events[-1]['status'],'canceled_or_timed_out')
        self.invoke(function=lambda:{'available':True,'matched':False,'reason':'no_neighbor'})
        self.assertEqual(self.events[-1]['status'],'completed')
        self.assertEqual(self.events[-1]['outcome'],'no_match')

    def test_reused_model_id_does_not_merge_distinct_executions(self):
        self.invoke(call_id='model-reused');self.invoke(call_id='model-reused')
        audit=summarize_tool_events([{'run_id':'same-run','payload':event} for event in self.events])
        self.assertEqual(audit['recorded_calls'],2)
        self.assertEqual(audit['unfinished_calls'],0)
        self.assertNotEqual(audit['calls'][0]['execution_id'],audit['calls'][1]['execution_id'])
