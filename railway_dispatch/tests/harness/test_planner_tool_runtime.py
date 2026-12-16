"""Actual L2 reference calls; controlled cancellation is explicitly injected."""
import unittest
from unittest.mock import patch

from models.data_loader import get_trains_pydantic,get_stations_pydantic
from models.workflow_models import AccidentCard
from railway_agent.workflow.layer2_planner import Layer2Planner, TOOLS, _TOOL_BACKENDS, L2_SYSTEM_PROMPT, PLANNER_SKILL_PROMPT
from railway_agent.adapters.langchain_tools import observe_tools


class PlannerToolRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.planner=Layer2Planner(get_trains_pydantic(),get_stations_pydantic())
        self.card=AccidentCard(scene_category='突发故障',fault_type='设备故障',location_code='XSD',
            expected_duration=5,affected_train_ids=['G1215'])

    def test_retired_oracle_is_not_visible_or_executable(self):
        events=[]
        with observe_tools(events.append):result=self.planner._execute_tool('query_oracle_stats',self.card,{})
        self.assertFalse(result['success'])
        self.assertNotIn('query_oracle_stats', {tool['function']['name'] for tool in TOOLS})
        self.assertNotIn('query_oracle_stats', _TOOL_BACKENDS)
        self.assertNotIn('oracle', (L2_SYSTEM_PROMPT + PLANNER_SKILL_PROMPT).lower())
        self.assertEqual(events[-1]['error_code'], 'permission_denied')
        self.assertEqual([event['status'] for event in events],['running','failed'])
        self.assertEqual(events[0]['call_id'],events[1]['call_id'])

    def test_cancellation_is_not_returned_as_an_awareness_failure(self):
        with patch.object(self.planner._registry,'execute',side_effect=TimeoutError('controlled cancellation')):
            with self.assertRaises(TimeoutError):self.planner._execute_tool('get_train_status',self.card,{})

    def test_actual_awareness_keeps_model_call_id_and_records_cache_origin(self):
        self.planner._execute_tool('get_train_status',self.card,{},call_id='model-current-call',actor='model_tool_call')
        self.assertEqual(self.planner._tool_events[-1]['call_id'],'model-current-call')
        self.assertEqual(self.planner._tool_events[-1]['actor'],'model_tool_call')
        result=self.planner._execute_tool('query_portfolio',self.card,{},call_id='actual-prequery',actor='program_prequery')
        self.planner._required_tool_results={'query_portfolio':result}
        cached=self.planner._execute_tool('query_portfolio',self.card,{},call_id='model-cache')
        self.assertEqual(cached,result)
        self.assertTrue(self.planner._tool_events[-1]['cache_hit'])
        self.assertEqual(self.planner._tool_events[-1]['source_call_id'],'actual-prequery')

    def test_invalid_reference_output_is_not_admitted_as_evidence(self):
        with patch.object(self.planner,'_exec_query_portfolio',return_value={'available':'false','matched':False}):
            result=self.planner._execute_tool('query_portfolio',self.card,{})
        self.assertFalse(result['success'])
        self.assertEqual(self.planner._tool_events[-1]['error_code'],'invalid_result')

    def test_actual_portfolio_status_reaches_prompt_without_oracle_prequery(self):
        # Generation alone is replaced; actual tool dispatch and prompt building run.
        captured=[]
        def generation(llm,messages,card):
            captured.append(messages[1]['content'])
            return self.planner._parse_output('{"solver_names":["fcfs"],"optimization_objective":"min_total_delay"}')
        with patch.object(self.planner,'_get_llm_caller',return_value=object()), \
                patch.object(self.planner,'_run_agent_loop',side_effect=generation):
            output=self.planner.execute(self.card,enable_rag=False,user_input='明确原文',optimization_objective='min_total_delay')
        self.assertIs(output['planning_explanation']['generated_claims_admitted'],False)
        self.assertEqual(set(output['tool_evidence']['results']), {'query_portfolio'})
        self.assertNotIn('query_oracle_stats', captured[0])
        self.assertTrue(all(event['tool'] != 'query_oracle_stats' for event in output['tool_evidence']['calls']))
