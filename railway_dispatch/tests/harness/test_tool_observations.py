"""Real awareness queries with an explicit generation substitute for prompt checks."""
import json
import hashlib
import unittest
from unittest.mock import patch

from models.data_loader import get_trains_pydantic, get_stations_pydantic
from models.workflow_models import AccidentCard
from railway_agent.workflow.layer2_planner import Layer2Planner
from harness.json_preview import bounded_json_preview, canonical_json


class JsonPreviewTests(unittest.TestCase):
    def test_small_source_is_complete_and_not_mutated(self):
        source = {'rows': [{'train': 'G1215', 'time': '08:00'}], 'status': False}
        result = bounded_json_preview(source)
        self.assertFalse(result['truncated'])
        self.assertEqual(result['data'], source)
        result['data']['rows'].clear()
        self.assertEqual(len(source['rows']), 1)

    def test_long_unicode_escaped_nested_and_empty_values_fit_limit(self):
        for source in ({'rows': [{'text': '车次"\\\n' * 80, 'delay': 0}] * 50},
                '列车"\\' * 5000, list(range(1000)), {'长键' * 1000: []}):
            for limit in (256, 512, 1500):
                with self.subTest(limit=limit, kind=type(source).__name__):
                    result = bounded_json_preview(source, max_chars=limit)
                    self.assertTrue(result['truncated'])
                    self.assertLessEqual(len(canonical_json(result)), limit)
                    self.assertEqual(result, json.loads(canonical_json(result)))
                    self.assertEqual(result['content_sha256'],
                        hashlib.sha256(canonical_json(source).encode('utf-8')).hexdigest())
        for source in (None, False, 0, [], {}):
            self.assertEqual(bounded_json_preview(source)['data'], source)

    def test_nonportable_source_and_invalid_limits_are_rejected(self):
        for value in ({'bad': float('nan')}, {'bad': object()}):
            with self.assertRaises((TypeError, ValueError)):
                bounded_json_preview(value)
        for limit in (True, 255, 1.5, '1500'):
            with self.assertRaises(ValueError):
                bounded_json_preview({}, max_chars=limit)


class PlannerObservationTests(unittest.TestCase):
    def setUp(self):
        self.planner = Layer2Planner(get_trains_pydantic(), get_stations_pydantic())
        self.card = AccidentCard(scene_category='突发故障', fault_type='设备故障',
            location_code='XSD', expected_duration=5, affected_train_ids=['G1215'])

    def plan_with_queries(self, calls):
        captured = []
        def generation(llm, messages):
            if not captured:
                captured.append(True)
                return {'assistant_message': {'role': 'assistant', 'content': None,
                    'tool_calls': calls}, 'tool_calls': calls}
            captured.append([dict(message) for message in messages])
            return self.planner._parse_output('{"solver_names":["fcfs"],"optimization_objective":"min_total_delay"}')
        with patch.object(self.planner, '_get_llm_caller', return_value=object()), \
                patch.object(self.planner, '_call_llm', side_effect=generation):
            output = self.planner.execute(self.card, enable_rag=False, user_input='核对实际时刻表',
                optimization_objective='min_total_delay')
        return output, [m for m in captured[-1] if m['role'] == 'tool']

    def test_oversized_actual_tool_observation_is_valid_json_and_keeps_full_source(self):
        call = {'name': 'query_timetable', 'id': 'actual-long-query', 'arguments': {'station_code': 'XSD'}}
        output, messages = self.plan_with_queries([call])
        body = messages[0]['content'].split('\n', 1)[1].rsplit('\n', 1)[0]
        preview = json.loads(body)
        record = output['tool_evidence']['observations'][0]
        self.assertTrue(preview['result']['truncated'])
        self.assertEqual(record['result'], output['planner_decision']['awareness_data']['query_timetable'])
        self.assertEqual(record['model_observation'], preview)
        self.assertEqual(preview['call_id'], call['id'])
        self.assertEqual(preview['read_provenance'], record['result']['read_provenance'])
        self.assertGreater(len(json.dumps(record['result'], ensure_ascii=False)), 1500)
        terminal = next(row for row in output['tool_evidence']['calls']
            if row['call_id'] == call['id'] and row['status'] == 'completed')
        self.assertEqual(preview['result']['content_sha256'], terminal['result_sha256'])
        self.assertLessEqual(len(canonical_json(preview['result'])), 1500)
        first_train = record['result']['data']['trains'][0]
        samples = preview['result']['data']['samples']
        self.assertTrue(any(sample.get('path') == ['data', 'trains', 0] and
            sample.get('value') == first_train for sample in samples),
            'a bounded timetable preview must retain a complete real row, not only type metadata')

    def test_repeated_tool_names_retain_both_actual_call_results(self):
        calls = [{'name': 'query_timetable', 'id': 'query-' + str(i), 'arguments': {'train_id': train}}
            for i, train in enumerate(('G1215', 'G1216'))]
        output, _ = self.plan_with_queries(calls)
        records = output['tool_evidence']['observations']
        self.assertEqual([record['call_id'] for record in records], ['query-0', 'query-1'])
        self.assertNotEqual(records[0]['result'], records[1]['result'])
        self.assertEqual(records[-1]['result'], output['planner_decision']['awareness_data']['query_timetable'])

    def test_failed_awareness_has_a_structured_failure_and_clears_between_plans(self):
        call = {'name': 'query_timetable', 'id': 'missing-train', 'arguments': {'train_id': 'NO_SUCH_TRAIN'}}
        output, messages = self.plan_with_queries([call])
        record = output['tool_evidence']['observations'][0]
        self.assertFalse(record['result']['success'])
        self.assertFalse(record['model_observation']['success'])
        self.assertEqual(json.loads(messages[0]['content'].split('\n', 1)[1].rsplit('\n', 1)[0]),
            record['model_observation'])
        output, _ = self.plan_with_queries([dict(call, id='next-call')])
        self.assertEqual([row['call_id'] for row in output['tool_evidence']['observations']], ['next-call'])


if __name__ == '__main__':
    unittest.main()
