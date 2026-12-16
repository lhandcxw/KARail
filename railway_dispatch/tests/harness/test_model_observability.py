"""Explicit tensor/tokenizer fixtures test telemetry contracts, not model quality."""
from types import SimpleNamespace
import threading
import unittest

import torch

from harness.model_usage import summarize_model_events
from railway_agent.adapters.model_observability import observe_model_calls,model_stage,run_generation
from railway_agent.request_budget import request_scope


class ModelObservabilityTests(unittest.TestCase):
    def setUp(self):
        self.inputs=torch.tensor([[1,2,3]])
        self.outputs=torch.tensor([[1,2,3,4,5]])
        self.tokenizer=SimpleNamespace(decode=lambda *args,**kwargs:'fixture output')

    def run_fixture(self,function=None):
        return run_generation(function or (lambda:self.outputs),input_ids=self.inputs,
            tokenizer=self.tokenizer,route={'use_lora':False},max_new_tokens=8,mode='fixture')

    def test_actual_tensor_counts_and_original_return_identity_are_preserved(self):
        events=[]
        with observe_model_calls(events.append),model_stage('L2'):result=self.run_fixture()
        self.assertIs(result,self.outputs)
        self.assertEqual([row['status'] for row in events],['running','completed'])
        self.assertEqual(events[0]['call_id'],events[1]['call_id'])
        self.assertEqual(events[1]['input_tokens'],3);self.assertEqual(events[1]['output_tokens'],2)
        self.assertEqual(events[1]['stage'],'L2')
        self.assertEqual(events[1]['raw_output'],'fixture output')

    def test_error_is_not_swallowed_and_output_count_stays_unknown(self):
        events=[]
        def failed():raise RuntimeError('controlled native failure')
        with observe_model_calls(events.append):
            with self.assertRaisesRegex(RuntimeError,'controlled native'):self.run_fixture(failed)
        self.assertEqual(events[-1]['status'],'failed');self.assertIsNone(events[-1]['output_tokens'])

    def test_cancellation_and_raw_trace_do_not_rewrite_return_value(self):
        events=[];cancel=threading.Event()
        def returns_after_stop():cancel.set();return self.outputs
        with request_scope(60,cancel_event=cancel),observe_model_calls(events.append):
            self.assertIs(self.run_fixture(returns_after_stop),self.outputs)
        self.assertEqual(events[-1]['status'],'canceled_or_timed_out')

    def test_context_is_scoped_and_aggregation_does_not_fill_missing_usage(self):
        events=[]
        with observe_model_calls(events.append):self.run_fixture()
        self.run_fixture();self.assertEqual(len(events),2)
        unfinished=dict(events[0],call_id='unfinished')
        rows=[{'run_id':'run','payload':row} for row in [*events,unfinished]]
        usage=summarize_model_events(rows)
        self.assertEqual(usage['recorded_calls'],2);self.assertEqual(usage['unfinished_calls'],1)
        self.assertEqual(usage['known_output_tokens'],2)
        self.assertEqual(usage['calls_with_unknown_output_tokens'],1)
        self.assertIsNone(usage['estimated_cost'])


class LocalGenerationTests(unittest.TestCase):
    """Exercise real token budgeting, worker, and observation with a controlled CPU generator."""

    def setUp(self):
        from contextlib import ExitStack
        from unittest.mock import Mock, patch
        from config import LLMConfig
        from railway_agent.adapters.local_llm import LocalLLMEngine

        self.engine = engine = LocalLLMEngine()
        engine._device = 'cpu'
        engine._initialized = engine._lora_loaded = True
        engine._model = Mock(config=SimpleNamespace(max_position_embeddings=64))
        engine._tokenizer = Mock(pad_token_id=None, eos_token_id=5)
        engine._tokenizer.apply_chat_template.return_value = {'input_ids': torch.tensor([[1, 2, 3]])}
        engine._tokenizer.decode.return_value = 'fixture'
        self.messages = [{'role': 'user', 'content': 'fixture'}]
        self.events = []
        self.cancel = threading.Event()
        stack = ExitStack()
        self.addCleanup(stack.close)
        for context in (patch.object(LLMConfig, 'GENERAL_ADAPTER_PATH', None),
                        patch.object(torch.cuda, 'is_available', return_value=False),
                        request_scope(60, cancel_event=self.cancel),
                        observe_model_calls(self.events.append), model_stage('fixture')):
            stack.enter_context(context)

    def generate(self, **kwargs):
        self.assertTrue(self.engine._inference_lock.locked())
        self.assertTrue(torch.is_inference_mode_enabled())
        if 'streamer' in kwargs:
            kwargs['streamer'].on_finalized_text('fixture')
        return torch.tensor([[1, 2, 3, 4, 5]])

    def test_modes_keep_distinct_parameters_and_shared_observations(self):
        engine = self.engine
        engine._model.generate.side_effect = self.generate
        self.assertEqual(engine.generate_chat(self.messages, use_lora=True, max_new_tokens=2,
                         stop_sequences=['STOP'], top_p=0.7), ('fixture', 'local:lora'))
        self.assertFalse(engine.get_last_chat_generation_details()['truncated'])
        tools = [{'type': 'function', 'function': {'name': 'lookup'}}]
        self.assertEqual(engine.generate_with_tools(self.messages, tools, max_new_tokens=2)['content'], 'fixture')
        self.assertEqual(engine._tokenizer.apply_chat_template.call_args.kwargs['tools'], tools)
        self.assertEqual(''.join(engine.generate_chat_stream(self.messages, max_new_tokens=2)), 'fixture')
        self.assertEqual(engine.generate_with_tools_stream(self.messages, tools, max_new_tokens=2)['content'], 'fixture')
        chat, tool, stream, stream_tool = [call.kwargs for call in engine._model.generate.call_args_list]
        self.assertEqual((chat['stop_strings'], chat['top_p'], chat['do_sample']), (['STOP'], 0.7, False))
        self.assertEqual((tool['stop_strings'], tool['do_sample']), (['<|im_end|>'], True))
        self.assertIsNone(chat['pad_token_id'])
        for options in (stream, stream_tool):
            self.assertEqual(options['pad_token_id'], 5)
            self.assertNotIn('stop_strings', options)
            self.assertEqual(len(options['stopping_criteria']), 2)
        completed = self.events[1::2]
        self.assertEqual([row['mode'] for row in completed], ['chat', 'tools', 'stream', 'stream'])
        for row in completed:
            self.assertEqual((row['stage'], row['status']), ('fixture', 'completed'))
            self.assertEqual((row['input_tokens'], row['output_tokens']), (3, 2))
            self.assertEqual(row['context_budget']['native_limit'], 64)

    def test_cancellation_in_worker_releases_adapter_and_lock_before_reuse(self):
        engine = self.engine
        def cancel(**kwargs):
            self.cancel.set()
            stopped = kwargs['stopping_criteria'](kwargs['input_ids'], None)
            self.assertTrue(stopped.all().item())
            return self.generate(**kwargs)

        engine._model.generate.side_effect = cancel
        with self.assertRaises(TimeoutError):
            list(engine.generate_chat_stream(self.messages, use_lora=True, max_new_tokens=2))
        self.assertEqual(self.events[-1]['status'], 'canceled_or_timed_out')
        self.assertFalse(engine._inference_lock.locked())
        engine._model.disable_adapter_layers.assert_called_once()
        engine._model.set_adapter.assert_called_with('default')
        self.cancel.clear()
        engine._model.generate.side_effect = self.generate
        self.assertEqual(engine.generate_chat(self.messages, max_new_tokens=2), ('fixture', 'local:base'))
