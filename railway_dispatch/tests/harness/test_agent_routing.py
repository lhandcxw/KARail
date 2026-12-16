"""Exercise request boundaries with controlled intent and answer services."""
from copy import deepcopy
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from railway_agent.agents import LLMAgent


class AgentRoutingTests(unittest.TestCase):
    def setUp(self):
        with patch('railway_agent.agents.IntentRouter'), patch('railway_agent.agents.get_skill_registry'):
            self.agent = LLMAgent()
        self.classify = self.agent._intent_router.classify
        self.classify.return_value = {'intent': 'query'}
        self.answer = {'success': True, 'mode': 'light', 'content': '答复'}
        self.agent._light_mode = Mock(return_value=self.answer)
        self.agent._heavy_mode = Mock(side_effect=AssertionError('unexpected local dispatch'))
        self.saved = {}
        manager = Mock()
        manager.get_session_status.return_value = None
        manager.update_messages.side_effect = lambda key, messages: self.saved.update({key: deepcopy(messages)})
        self.manager = manager
        mock_manager = patch('railway_agent.agents.get_session_manager', return_value=manager)
        mock_manager.start()
        self.addCleanup(mock_manager.stop)

    def run_tool_pair(self, execute, second='get_train_status', cancel=None):
        del self.agent._light_mode
        registry = self.agent.skill_registry
        registry.get_tools_schema.return_value = [
            {'function': {'name': 'get_train_status', 'parameters': {'properties': {}}}}]
        registry.execute.side_effect = execute
        caller = Mock()
        caller.call_with_tools.side_effect = [
            {'tool_calls': [{'name': 'get_train_status', 'id': 'first'}, {'name': second, 'id': 'second'}]},
            {'content': 'fixture'}]
        with patch('railway_agent.adapters.llm_adapter.get_llm_caller', return_value=caller), \
                patch('railway_agent.rag.evidence.retrieve_context', return_value={}), \
                patch('railway_agent.rag.evidence.evidence_prompt', return_value='fixture'):
            result = self.agent.handle('查询车次', session_id='tools', cancel_event=cancel)
        return result, caller.call_with_tools

    def test_cancel_between_tools_stops_next_tool_and_summary(self):
        cancel = threading.Event()

        def execute(*args, **kwargs):
            cancel.set()
            return SimpleNamespace(success=True, delay_statistics={'count': 1}, solver_metadata={})

        result, generate = self.run_tool_pair(execute, cancel=cancel)
        self.assertEqual(result['mode'], 'timeout')
        self.assertEqual(self.agent.skill_registry.execute.call_count, 1)
        self.assertEqual(generate.call_count, 1)
        self.assertNotIn('tools', self.saved)

    def test_tool_timeout_is_not_an_ordinary_tool_failure(self):
        result, generate = self.run_tool_pair(TimeoutError('fixture'))
        self.assertEqual(result['mode'], 'timeout')
        self.assertEqual(self.agent.skill_registry.execute.call_count, 1)
        self.assertEqual(generate.call_count, 1)

    def test_read_only_tool_evidence_survives_disallowed_second_call(self):
        output = SimpleNamespace(success=True, delay_statistics={'count': 1},
                                 solver_metadata={'read_provenance': {'version': 'fixture'}})
        with self.assertLogs('railway_agent.agents', level='WARNING'):
            result, generate = self.run_tool_pair(lambda *args, **kwargs: output, second='dispatch_solve')
        self.assertTrue(result['success'])
        self.agent.skill_registry.execute.assert_called_once_with('get_train_status', {}, tool_call_id='first')
        first, second = result['tool_results']
        self.assertEqual(first['read_provenance'], {'version': 'fixture'})
        self.assertTrue(first['citation_id'].startswith('TOOL-'))
        self.assertFalse(second['success'])
        messages = generate.call_args.kwargs['messages']
        self.assertEqual([row['tool_call_id'] for row in messages[-2:]], ['first', 'second'])
        self.assertEqual(generate.call_args.kwargs['tools'], [])

    def test_cancel_after_classification_does_not_submit_dispatch(self):
        cancel = threading.Event()
        submit = Mock(return_value={'success': True})
        self.classify.return_value = {'intent': 'dispatch'}

        def progress(event):
            if event['stage'] == 'intent' and event['status'] == 'completed':
                cancel.set()

        result = self.agent.handle('调整运行图', cancel_event=cancel, progress_callback=progress,
                                   dispatch_submitter=submit)
        self.assertEqual(result['mode'], 'timeout')
        submit.assert_not_called()

    def test_correction_envelope_is_transient(self):
        prior = [{'role': 'user', 'content': 'G1215晚点'},
                 {'role': 'assistant', 'content': '草稿'}]
        result = self.agent.handle('改成15分钟', session_id='C', request_kind='correction',
                                   correction_context=prior)
        self.assertEqual(result['request_kind'], 'correction')
        prompt = self.classify.call_args.args[0]
        self.assertIn('G1215晚点', prompt)
        self.assertNotIn('草稿', prompt)
        self.assertEqual(self.saved['C'][0], {'role': 'user', 'content': '改成15分钟'})
        self.assertEqual(self.agent._session_states['C']['history'], self.saved['C'])

    def test_repeated_turns_survive_history_loading(self):
        history = [{'role': 'user', 'content': '查询'}, {'role': 'assistant', 'content': '答复'}] * 2
        self.manager.get_session_status.return_value = {'messages': history}
        for supplied in (history, None, []):
            with self.subTest(supplied=supplied):
                self.agent.handle('下一班', session_id=str(supplied), session_history=supplied)
                self.assertEqual(self.agent._light_mode.call_args.args[2], history if supplied != [] else [])

    def test_old_explanation_prompt_cannot_short_circuit_a_new_correction(self):
        del self.agent._light_mode
        # Stop at the first read-only tool lookup, before any retrieval or generation.
        self.agent.skill_registry.get_tools_schema.side_effect = TimeoutError('controlled stop')
        prior = [{'role': 'user', 'content': '解释刚才的方案'}]
        with self.assertLogs('railway_agent.agents', level='WARNING'):
            result = self.agent.handle('改为查询车次', request_kind='correction', correction_context=prior)
        self.agent.skill_registry.get_tools_schema.assert_called_once_with(read_only=True)
        self.assertEqual(result['mode'], 'timeout')

    def test_recovered_turns_are_not_erased_by_next_answer(self):
        messages = [{'role': 'user', 'content': '上一问'}, {'role': 'assistant', 'content': '上一答'}]
        self.manager.get_session_status.return_value = {'messages': messages}
        self.agent.handle('下一问', session_id='S')
        self.assertEqual(self.saved['S'][:-2], messages)
        self.agent.handle('第三问', session_id='S')
        self.manager.get_session_status.assert_called_once_with('S')
        self.assertEqual(len(self.saved['S']), 6)

    def test_delete_other_session_while_answering(self):
        self.agent._session_states['B'] = {'history': []}

        def answer(*args, **kwargs):
            worker = threading.Thread(target=self.agent.forget_session, args=('B',))
            worker.start()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            return self.answer

        self.agent._light_mode.side_effect = answer
        self.assertTrue(self.agent.handle('查询', session_id='A')['success'])
        self.assertNotIn('B', self.agent._session_states)

    def test_wall_clock_change_does_not_exhaust_budget(self):
        clock = SimpleNamespace(time=Mock(side_effect=[10, 10**10]), monotonic=time.monotonic)
        with patch('railway_agent.agents.time', clock):
            self.assertTrue(self.agent.handle('查询', time_budget_seconds=5)['success'])

    def test_submitter_receives_original_message_and_pending_card(self):
        self.classify.return_value = {'intent': 'dispatch'}
        card = {'is_complete': False, 'station': 'XSD'}
        submit = Mock(return_value={'mode': 'heavy', 'success': True})
        result = self.agent.handle('15分钟', session_id='A', previous_accident_card=card,
                                   optimization_objective='min_max_delay', dispatch_submitter=submit)
        self.assertTrue(result['success'])
        self.assertIn('XSD', self.classify.call_args.args[0])
        submit.assert_called_once_with('15分钟', objective='min_max_delay', previous_card=card)

    def test_explicit_followup_skips_classification(self):
        submit = Mock()
        submit.read_checked_plan.return_value = self.answer
        self.assertTrue(self.agent.handle('解释一下刚才的方案', dispatch_submitter=submit)['success'])
        submit.read_checked_plan.assert_called_once_with()
        self.classify.assert_not_called()
        submit.assert_not_called()

    def test_cached_admission_is_independent_of_returned_objects(self):
        self.classify.return_value = {'intent': 'dispatch'}
        self.agent._heavy_mode = Mock(return_value={
            'mode': 'heavy', 'success': True, 'policy_decision': {'decision': 'reject'},
            'validation_result': {'is_valid': True}, 'explanation_admitted': True,
            'explanation_validation': {'passed': True}, 'natural_language_plan': '草稿',
            'optimized_schedule': {'G1': []}, 'knowledge_contexts': {'L4': {'ids': ['A']}},
        })
        result = self.agent.handle('调度', session_id='A')
        result['policy_decision']['decision'] = 'accept'
        result['knowledge_contexts']['L4']['ids'].clear()
        followup = self.agent.handle('解释刚才的方案', session_id='A')
        self.assertFalse(followup['explanation_reused'])
        self.assertNotIn('草稿', followup['content'])
        self.assertEqual(followup['knowledge_context'], {'ids': ['A']})
        self.assertEqual(result['optimized_schedule'], {'G1': []})
        self.assertNotIn('optimized_schedule', self.agent._session_states['A']['last_dispatch_result'])
