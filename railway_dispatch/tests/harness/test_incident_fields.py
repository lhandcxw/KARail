"""Incident normalization contracts with explicit input records and no inference."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from railway_agent.workflow.layer1_data_modeling import Layer1DataModeling


class IncidentFieldTests(unittest.TestCase):
    def setUp(self):
        self.layer = Layer1DataModeling.__new__(Layer1DataModeling)

    def card(self, **fields):
        return self.layer._build_accident_card(dict(station='XSD', **fields), 'G1215设备故障')

    def enable_grounding(self):
        from railway_agent.workflow.layer1_data_modeling import load_grounding_knowledge

        self.layer._knowledge = load_grounding_knowledge()
        self.layer._knowledge_adapter_available = True
        self.layer.operations_retriever = SimpleNamespace(retrieve_operations=lambda **kwargs: None)

    def test_new_incident_replaces_prior_but_supplement_preserves_event_time(self):
        from datetime import datetime
        self.enable_grounding()
        previous = self.layer._fallback_extraction('G1563在北京西站设备故障晚点')
        current = self.layer.execute('G1215在徐水东站设备故障晚点12分钟', enable_rag=False,
                                     previous_accident_card=previous.model_dump(mode='json'))
        self.assertEqual(current['event_context_mode'], 'current_input')
        self.assertEqual(current['accident_card'].affected_train_ids, ['G1215'])
        self.assertEqual(current['fact_evidence']['query_scope'], 'current_input')

        pending = self.layer._fallback_extraction('G1215在徐水东站设备故障晚点')
        pending.start_time = datetime(2026, 11, 4, 14, 56)
        partial = self.layer._fallback_extraction('晚点8分钟')
        response = SimpleNamespace(raw_response='fixture', model_used='fixture', is_valid=True, parsed_output={})
        with patch.object(self.layer, '_extract_incident', return_value=(partial, response)):
            result = self.layer.execute('晚点8分钟', enable_rag=False, previous_accident_card=pending)
        self.assertEqual(result['event_context_mode'], 'supplement')
        self.assertEqual(result['accident_card'].start_time, pending.start_time)
        self.assertEqual(result['accident_card'].expected_duration, 8)
        self.assertIsNone(pending.expected_duration)
        self.assertEqual(result['fact_evidence']['query_scope'], 'merged_card')
        self.assertEqual(result['card_fact_evidence']['query_scope'], 'validated_card')

    def test_grounding_cannot_override_conflicting_durations(self):
        self.enable_grounding()
        result = self.layer.execute('G1215在徐水东站设备故障，延误一份为10分钟另一份为20分钟', enable_rag=False)
        self.assertTrue(result['needs_more_info'])
        self.assertFalse(result['accident_card'].rescheduling_ready)
        self.assertIn('conflicting_duration', result['accident_card'].ambiguity_flags)
        self.assertTrue(result['missing_questions'])

    def test_repeat_extraction_retains_raw_duration_conflict(self):
        raw = {'station': 'XSD', 'expected_duration': [10, 15], 'fault_type': ['设备故障']}
        original = deepcopy(raw)
        for _ in range(2):
            card = self.layer._build_accident_card(raw, 'G1215设备故障')
            self.assertFalse(card.is_complete)
            self.assertFalse(card.rescheduling_ready)
            self.assertIn('conflicting_duration', card.ambiguity_flags)
            self.assertEqual(raw, original)

    def test_duration_units_are_compared_in_minutes(self):
        self.assertTrue(self.card(expected_duration=5, duration_seconds=300).is_complete)
        self.assertFalse(self.card(expected_duration=5, expected_delay_minutes=6).is_complete)

    def test_duration_rejects_boolean_nonfinite_and_invalid_complete_override(self):
        for value in (True, False, 'inf', float('nan'), -1, 0, 10**400):
            with self.subTest(value=value):
                card = self.card(expected_duration=value, is_complete=True,
                                 rescheduling_ready=True, missing_fields=['位置'])
                self.assertFalse(card.is_complete)
                self.assertFalse(card.rescheduling_ready)
                self.assertIn('延误时间', card.missing_fields)
                self.assertIsNone(card.expected_duration)

    def test_clock_minutes_do_not_supply_delay(self):
        for text, expected in [('8时15分', None), ('8点15分', None), ('8时15分，延误12分钟', 12),
                               ('延误2.5分钟', 2.5), ('延误-3分钟', None), ('延误15分', 15)]:
            with self.subTest(text=text):
                prompt = 'G1215在徐水东站设备故障，' + text
                self.assertEqual(self.layer._fallback_extraction(prompt).expected_duration, expected)
                self.assertEqual(self.layer._build_accident_card({}, prompt).expected_duration, expected)

    def test_canonical_extraction_checks_delay_before_completeness(self):
        response = SimpleNamespace(is_valid=True, parsed_output={
            'station_code': 'XSD', 'delay_seconds': 90, 'scene_type': 'SUDDEN_FAILURE'})
        self.layer.prompt_adapter = SimpleNamespace(execute_prompt=lambda **kwargs: response)
        self.layer.operations_retriever = SimpleNamespace(retrieve_operations=lambda *args: None)
        card = self.layer._llm_extraction('G1215徐水东设备故障')
        self.assertTrue(card.is_complete)
        self.assertEqual(card.expected_duration, 1.5)
        self.assertEqual(card.missing_fields, [])
        response.parsed_output['delay_seconds'] = 123
        request = self.layer.build_canonical_request_from_input('G1215徐水东设备故障')
        self.assertEqual(request.reported_delay_seconds, 123)

    def test_integer_second_round_trip_over_one_day(self):
        from models.data_models import delay_seconds_from_minutes

        mismatches = [n for n in range(1, 86401) if delay_seconds_from_minutes(n / 60) != n]
        self.assertEqual(mismatches, [])

    def test_section_injection_matches_across_planning_and_execution(self):
        from datetime import datetime
        from models.workflow_models import AccidentCard
        from railway_agent.adapters.skill_impl import solver_skills as skills
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler

        for scenario in ("临时限速", "区间封锁"):
            card = AccidentCard(fault_type="fixture", scene_category=scenario, start_time=datetime(2026, 11, 4, 8),
                                affected_train_ids=["A", "B"], location_type="section", location_code="S0-S1",
                                affected_section="S0-S1", expected_duration=123 / 60, is_complete=True)
            expected = Layer3Scheduler()._build_delay_injection(card, {})
            for wrapper, delegate in ((skills.SolverRecommendationSkill, skills.MultiSolverComparisonSkill),
                                      (skills.RunSolverSkill, skills.DispatchSolveSkill)):
                with self.subTest(scenario=scenario, wrapper=wrapper.name), patch.object(
                        delegate, "execute", return_value=skills.DispatchSkillOutput({}, {}, 0, False)) as call:
                    wrapper().execute(["A", "B"], ["S0"], {}, accident_card=card)
                    raw = call.call_args.kwargs.get("delay_injection") or call.call_args.args[2]
                    actual = delegate()._build_delay_injection(raw)
                    self.assertEqual(actual.scenario_type, expected.scenario_type)
                    self.assertEqual(actual.affected_trains, expected.affected_trains)
                    for a, b in zip(actual.injected_delays, expected.injected_delays):
                        self.assertEqual(a.model_dump(exclude={"location": {"position"}}),
                                         b.model_dump(exclude={"location": {"position"}}))

    def test_seconds_survive_workflow_and_skill_injection(self):
        from railway_agent.adapters.skill_impl.contracts import DispatchSkillOutput
        from railway_agent.adapters.skill_impl.solver_skills import DispatchSolveSkill, RunSolverSkill
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler

        card = self.card(expected_duration=123 / 60)
        with self.subTest(path='workflow'):
            delay = Layer3Scheduler()._build_delay_injection(card, {}).injected_delays[0]
            self.assertEqual(delay.initial_delay_seconds, 123)
        with self.subTest(path='skill'), patch.object(DispatchSolveSkill, 'execute',
                return_value=DispatchSkillOutput({}, {}, 0, True)) as solve:
            response = RunSolverSkill().execute([], [], {}, accident_card=card)
            self.assertFalse(response.success)
            self.assertIn("total_delay_seconds", response.message)
            raw = solve.call_args.kwargs['delay_injection']
            self.assertEqual(raw['injected_delays'][0]['initial_delay_seconds'], 123)
        with self.subTest(path='legacy_minutes'):
            raw = {'injected_delays': [{'train_id': 'G1215', 'station_code': 'XSD', 'delay_minutes': 123 / 60}]}
            self.assertEqual(DispatchSolveSkill()._build_delay_injection(raw).injected_delays[0].initial_delay_seconds, 123)
        fractional = self.card(expected_duration=123.75 / 60)
        self.assertEqual(Layer3Scheduler()._build_delay_injection(fractional, {}).injected_delays[0].initial_delay_seconds, 123)
