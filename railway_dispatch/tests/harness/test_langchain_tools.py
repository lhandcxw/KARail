"""Actual read tools and LangChain objects; no inference or solver substitutes."""
import unittest

from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.adapters.skill_registry import SkillRegistry
from railway_agent.adapters.langchain_tools import observe_tools


class LangChainToolTests(unittest.TestCase):
    def test_published_solver_options_are_detached_from_each_other_and_the_registry(self):
        registry = SkillRegistry()
        tools = {item['function']['name']: item['function']['parameters']['properties']
                 for item in registry.get_tools_schema()}
        nested = tools['dispatch_solve_skill']['delay_injection']['properties']['solver_config']
        original = list(tools['run_solver']['solver']['enum'])
        nested['properties']['solver']['enum'].clear()
        self.assertEqual(tools['run_solver']['solver']['enum'], original)
        exported = {item['function']['name']: item['function'] for item in registry.get_tools_schema()}
        self.assertEqual(exported['run_solver']['parameters']['properties']['solver']['enum'], original)
        self.assertEqual(set(exported), set(registry.skills))

    def test_read_only_contract_matches_factory_and_rejects_external_changes(self):
        from railway_agent.adapters.skill_impl.factory import create_read_skills
        from railway_agent.adapters.skill_registry import READ_ONLY_TOOL_NAMES

        registry = SkillRegistry()
        allowed = set(create_read_skills(None, None))
        self.assertEqual(allowed, READ_ONLY_TOOL_NAMES)
        tools = registry.get_tools_schema(read_only=True)
        self.assertEqual([item['function']['name'] for item in tools],
                         [item['function']['name'] for item in registry.get_tools_schema()
                          if item['function']['name'] in allowed])
        status = next(t['function'] for t in tools if t['function']['name'] == 'get_train_status')
        status['parameters']['properties']['train_id']['type'] = 'integer'
        result = registry.execute('get_train_status', {'train_id': 7}, accident_card=object())
        self.assertFalse(result.success)
        self.assertIn('train_id', result.message)

    @classmethod
    def setUpClass(cls):
        cls.registry=SkillRegistry(get_trains_pydantic(),get_stations_pydantic())
        cls.registry.execute('query_timetable',{'train_id':'G1215'})

    def test_actual_tool_message_preserves_structured_payload_and_call_id(self):
        adapter=self.registry._langchain_read_tools
        self.assertIsInstance(adapter.tools['query_timetable'],StructuredTool)
        result=adapter.invoke('query_timetable',{'train_id':'G1215'},call_id='actual-test-call')
        self.assertIsInstance(result,ToolMessage)
        self.assertEqual(result.tool_call_id,'actual-test-call')
        self.assertTrue(result.artifact['success'])

    def test_input_error_and_write_capability_rejection(self):
        adapter=self.registry._langchain_read_tools
        self.assertEqual(adapter.invoke('get_train_status',{'train_id':7}).status,'error')
        self.assertEqual(adapter.invoke('get_train_status',{'unexpected':'extra'}).status,'error')
        with self.assertRaises(PermissionError):adapter.invoke('dispatch_solve_skill',{})

    def test_observer_records_paired_actual_call_and_result(self):
        events=[]
        with observe_tools(events.append):
            self.registry.execute('query_timetable',{'train_id':'G1215'})
        self.assertEqual([event['status'] for event in events],['running','completed'])
        self.assertEqual(events[0]['call_id'],events[1]['call_id'])

    def test_text_false_is_not_treated_as_a_successful_result(self):
        from railway_agent.adapters.langchain_tools import LangChainReadTools
        from railway_agent.adapters.skills import DispatchSkillOutput
        definition=self.registry._langchain_read_tools.definitions['query_timetable']
        adapter=LangChainReadTools([definition],lambda name,args:DispatchSkillOutput({}, {},0.0,'false'))
        events=[]
        with observe_tools(events.append):result=adapter.invoke('query_timetable',{})
        self.assertEqual(result.status,'error')
        self.assertIs(result.artifact['success'],False)
        self.assertEqual(events[-1]['error_code'],'invalid_result')
