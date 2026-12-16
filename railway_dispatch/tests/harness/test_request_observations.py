"""Owned request observations with actual read tools and explicit model-event fixtures."""
from pathlib import Path
import tempfile
import unittest
from harness.tool_runtime import observe_tools
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.adapters.skill_registry import SkillRegistry
from railway_agent.adapters.model_observability import current_model_observer
from railway_agent.orchestration.request_observations import request_observation_scope
from web.conversation_store import ConversationStore


class RequestObservationTests(unittest.TestCase):
    def test_scopes_are_owned_persistent_and_do_not_leak_to_next_request(self):
        with tempfile.TemporaryDirectory() as directory:
            store=ConversationStore(Path(directory)/'chats.sqlite3');session=store.create('owner')
            store.begin(session,'request-1','用户原文','message')
            registry=SkillRegistry(get_trains_pydantic(),get_stations_pydantic())
            with request_observation_scope(store.record_observation,'request-1','explicit-test'):
                current_model_observer()({'call_id':'model-fixture','status':'completed','input_tokens':2,'output_tokens':1})
                result=registry.execute('query_timetable',{'train_id':'G1215'},tool_call_id='actual-tool-id')
            self.assertTrue(result.success);self.assertIsNone(current_model_observer())
            store.finish('request-1','completed','已完成')
            record=store.observations('owner',session)
            self.assertEqual(record['models']['recorded_calls'],1)
            self.assertEqual(record['tools']['recorded_calls'],1)
            self.assertEqual(record['tools']['calls'][0]['stage'],'chat')
            self.assertEqual(record['tools']['calls'][0]['call_id'],'actual-tool-id')
            events=store.observation_events('owner',session)
            self.assertEqual(len(events),3)
            self.assertEqual(store.observation_events('owner',session,after=events[-1]['seq']),[])
            with self.assertRaises(KeyError):store.observations('foreign',session)
            with self.assertRaises(KeyError):store.observation_events('foreign',session)
            store.delete('owner',session)
            self.assertFalse(store.record_observation('request-1','tool',{'late':True}))
