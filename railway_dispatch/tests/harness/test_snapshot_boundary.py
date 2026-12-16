"""Actual operating-data snapshots/solvers; no model or scheduler substitutes."""
from datetime import datetime
import unittest

from models.data_loader import get_trains_pydantic, get_stations_pydantic
from models.workflow_models import AccidentCard, SnapshotBoundaryContext
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.codec import encode_result, decode_result
from railway_agent.snapshot_builder import SnapshotBuilder
from railway_agent.snapshot_scope import prepare_snapshot_scope
from railway_agent.workflow.layer2_planner import _solver_scope
from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
from rules.ttr_validator import validate_ttr
from solver.base import BaseSolver
from solver.contract import time_seconds
from solver.problem import Schedule


class SnapshotBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trains, cls.stations = get_trains_pydantic(), get_stations_pydantic()
        train = cls.trains[0]
        stop = train.schedule.stops[0]
        instant = datetime.fromisoformat('2026-11-04T' + stop.arrival_time)
        cls.card = AccidentCard(scene_category='突发故障', fault_type='信号设备故障',
                                expected_duration=5, affected_train_ids=[train.train_id],
                                location_type='station', location_code=stop.station_code,
                                location_name=stop.station_name, start_time=instant, is_complete=True)
        engine = LLMWorkflowEngine.__new__(LLMWorkflowEngine)
        cls.request = engine._build_canonical_request(cls.card, 'Explicit test incident on actual operating data')
        cls.snapshot = SnapshotBuilder.build(cls.request)
        cls.injection = Layer3Scheduler()._build_delay_injection(cls.card, {})
        cls.scope = prepare_snapshot_scope(cls.snapshot, cls.injection, 'min_total_delay')

    def test_context_retains_full_background_and_bounds_adjustable_events(self):
        scope = self.scope
        self.assertEqual(len(scope.trains), len(self.trains))
        self.assertEqual(len(scope.stations), len(self.stations))
        self.assertGreater(scope.evidence['active_event_count'], 0)
        self.assertGreater(scope.evidence['frozen_event_count'], 0)
        self.assertEqual(scope.evidence['active_event_count'] + scope.evidence['frozen_event_count'],
                         len(scope.problem_spec.events))
        self.assertTrue(scope.evidence['boundary_validation_passed'])
        self.assertEqual(scope.evidence['boundary_reference'], 'validated_fcfs_candidate')

    def test_snapshot_contract_allows_hierarchical_without_full_task_bypass(self):
        scope = _solver_scope(self.snapshot)
        self.assertEqual(scope['input_scope'], 'snapshot_with_boundary_context')
        self.assertIn('hierarchical', scope['allowed_solvers'])
        self.assertFalse(scope['excluded_solvers'])

    def test_actual_hierarchical_uses_same_scope_and_preserves_frozen_events(self):
        result = Layer3Scheduler().execute(accident_card=self.card, network_snapshot=self.snapshot,
                                           trains=self.trains, stations=self.stations, enable_rag=False,
                                           planner_decision={'recommended_solvers': [{'solver': 'hierarchical'}]})
        comparison = result['solver_response']['comparison_results']['all_results']
        target = next(candidate for candidate in comparison if candidate['scheduler'] == 'hierarchical')
        self.assertTrue(target['success'], target.get('error'))
        metadata = target['solver_metadata']
        self.assertEqual(metadata['constraint_profile_fingerprint'], self.scope.problem_spec.fingerprint)
        self.assertEqual(set(metadata['selected_stations']), set(self.scope.active_stations))
        times = {(tid, row['station_code']): [time_seconds(row['arrival_time']), time_seconds(row['departure_time'])]
                 for tid, rows in target['optimized_schedule'].items() for row in rows}
        checker = BaseSolver(self.scope.trains, self.scope.stations, problem_spec=self.scope.problem_spec)
        checker.build_initial_schedule(self.injection, allow_compression=True)
        self.assertTrue(validate_ttr(self.scope.problem_spec, Schedule(times, metadata['resource_orders']),
                                     checker._initial_delays, metadata['resource_orders']).valid)
        self.assertTrue(all(times[(tid, station)][side] == value
                            for tid, station, side, value in self.scope.problem_spec.frozen_events))

    def test_context_tampering_returns_real_l3_failure(self):
        snapshot = self.snapshot.model_copy(deep=True)
        snapshot.boundary_context.trains[0]['train_id'] = 'tampered-test-id'
        result = Layer3Scheduler().execute(accident_card=self.card, network_snapshot=snapshot,
                                           trains=self.trains, stations=self.stations, enable_rag=False)
        self.assertFalse(result['success'])
        self.assertIn('指纹不一致', result['skill_execution_result']['error'])
        evaluation = Layer4Evaluation().execute(result['skill_execution_result'], result['solver_response'], enable_rag=False)
        self.assertTrue(evaluation['rollback_feedback'].needs_rerun)
        self.assertIn('指纹不一致', evaluation['rollback_feedback'].rollback_reason)
        self.assertFalse(evaluation['explanation_admitted'])
        self.assertIsNone(evaluation['validation_result'])

    def test_missing_adjustment_population_returns_real_l3_failure(self):
        snapshot = self.snapshot.model_copy(deep=True)
        snapshot.candidate_train_ids = []
        result = Layer3Scheduler().execute(accident_card=self.card, network_snapshot=snapshot,
                                           trains=self.trains, stations=self.stations, enable_rag=False)
        self.assertFalse(result['success'])
        self.assertIn('调整列车集合', result['skill_execution_result']['error'])

    def test_real_snapshot_codec_restores_boundary_model(self):
        restored = decode_result('snapshot', encode_result('snapshot', {'network_snapshot': self.snapshot}))['network_snapshot']
        self.assertIsInstance(restored.boundary_context, SnapshotBoundaryContext)
        scope = prepare_snapshot_scope(restored, self.injection, 'min_total_delay')
        self.assertEqual(scope.problem_spec.fingerprint, self.scope.problem_spec.fingerprint)

    def test_real_builder_failure_constructs_explicit_full_snapshot_and_executes(self):
        # Invalid window arithmetic produces a real builder exception. No factory
        # or builder is patched; the fallback must read and construct actual data.
        snapshot = SnapshotBuilder.build_with_fallback(self.request, window_size='invalid-test-input')
        self.assertEqual(snapshot.solving_window['mode'], 'full_snapshot_fallback')
        self.assertTrue(snapshot.solving_window['scope_expanded'])
        self.assertIn('扩大', snapshot.solving_window['scope_notice'])
        self.assertEqual(len(snapshot.candidate_train_ids), len(self.trains))
        scope = _solver_scope(snapshot)
        self.assertTrue(scope['scope_expanded'])
        self.assertIn('扩大', scope['scope_notice'])
        result = Layer3Scheduler().execute(accident_card=self.card, network_snapshot=snapshot,
                                           trains=self.trains, stations=self.stations, enable_rag=False)
        self.assertTrue(result['success'], result)
        self.assertEqual(result['snapshot_scope']['frozen_event_count'], 0)
        self.assertEqual(result['snapshot_scope']['source_train_count'], len(self.trains))

    def test_unusable_request_does_not_return_none_as_a_full_snapshot(self):
        with self.assertRaises(AttributeError):
            SnapshotBuilder.build_with_fallback(None)

    def test_single_fcfs_receives_the_same_frozen_problem_spec(self):
        result = Layer3Scheduler().execute(accident_card=self.card,network_snapshot=self.snapshot,
            trains=self.trains,stations=self.stations,enable_rag=False,
            planner_decision={'recommended_solvers':[]})
        self.assertTrue(result['success'],result)
        metadata=result['skill_execution_result']['solver_metadata']
        self.assertEqual(metadata['constraint_profile_fingerprint'],self.scope.problem_spec.fingerprint)
        times={(tid,row['station_code']):(time_seconds(row['arrival_time']),time_seconds(row['departure_time']))
               for tid,rows in result['skill_execution_result']['optimized_schedule'].items() for row in rows}
        for tid,station,side,value in self.scope.problem_spec.frozen_events:
            self.assertEqual(times[(tid,station)][side],value)


if __name__ == '__main__':
    unittest.main()
