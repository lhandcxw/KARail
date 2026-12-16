"""Native graph tests: actual domain types/legacy rules, explicit phase substitutes."""
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from models.workflow_models import AccidentCard, RollbackFeedback
from railway_agent.orchestration.codec import decode_result
from railway_agent.orchestration.services import DispatchServices
from tests.harness.dispatch_fixtures import GraphFixture


class DispatchGraphTests(unittest.TestCase):
    def setUp(self):
        self.graph = GraphFixture(self)

    def test_explicit_objective_remains_authoritative_in_persisted_l2(self):
        with self.graph.open() as runtime:
            view=runtime.start(self.graph.identity,{'user_input':'fixture','optimization_objective':'min_total_delay'})
        decision=decode_result('L2',view.state['outputs']['L2'])['planner_decision']
        self.assertEqual(decision['optimization_objective'],'min_total_delay')

    def test_public_candidate_codec_serializes_typed_graph_models(self):
        import json
        from railway_agent.orchestration.candidates import public_candidate
        with self.graph.open() as runtime:
            runtime.start(self.graph.identity,{'user_input':'fixture'})
            payload=public_candidate(runtime.candidate(self.graph.identity))
        restored=json.loads(json.dumps(payload,ensure_ascii=False,allow_nan=False))
        self.assertIsInstance(restored['accident_card'],dict)
        self.assertIsInstance(restored['network_snapshot'],dict)
        self.assertIsInstance(restored['l4_result']['evaluation_report'],dict)

    def test_admitted_candidate_waits_without_committing_or_case_write(self):
        with patch('railway_agent.case_manager.CaseManager', side_effect=AssertionError('unexpected case write')):
            with self.graph.open() as runtime:
                view = runtime.start(self.graph.identity, {'user_input': 'explicit fixture', 'enable_rag': False})
                self.assertEqual(view.state['dispatch']['status'], 'awaiting_confirmation')
                self.assertEqual(view.interrupts[0]['kind'], 'awaiting_confirmation')
                self.assertFalse(view.execution_done)
                self.assertIsInstance(runtime.candidate(self.graph.identity)['accident_card'], AccidentCard)
                with self.assertRaisesRegex(ValueError, 'authorized business command'):
                    runtime.resume(self.graph.identity, review={'action': 'continue'})
        self.assertEqual(self.graph.calls, ['L1', 'snapshot', 'L2', 'L3', 'L4'])

    def test_replanning_reuses_incident_and_snapshot(self):
        self.graph.rejections = 1
        with self.graph.open() as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
        self.assertEqual(self.graph.calls, ['L1', 'snapshot', 'L2', 'L3', 'L4', 'L2', 'L3', 'L4'])
        self.assertEqual(len(view.state['dispatch']['history']), 2)
        self.assertIsInstance(view.state['dispatch']['history'][0]['feedback'], dict)
        self.assertEqual(view.state['dispatch']['candidate_ref'], {'kind': 'iteration', 'index': 1})

    def test_revision_history_is_registered_and_reconstructed_without_rewriting_raw(self):
        with self.graph.open() as runtime:
            view=runtime.start(self.graph.identity,{'user_input':'new fixture','prior_user_inputs':['old fixture']})
        self.assertEqual(view.state['request']['user_input'],'new fixture')
        self.assertEqual(self.graph.calls[:2],['L1','L1'])
        from railway_agent.orchestration.codec import decode_result
        self.assertEqual(decode_result('L1',view.state['outputs']['L1'])['input_context']['reconstructed_versions'],1)

    def test_malformed_revision_history_is_rejected_before_execution(self):
        with self.graph.open() as runtime:
            with self.assertRaisesRegex(ValueError,'prior_user_inputs'):
                runtime.start(self.graph.identity,{'user_input':'fixture','prior_user_inputs':[7]})
        self.assertEqual(self.graph.calls,[])

    def test_l3_exception_resume_restores_domain_objects(self):
        self.graph.fail_stage = 'L3'
        with self.graph.open() as runtime:
            with self.assertRaisesRegex(RuntimeError, 'L3 temporary'):
                runtime.start(self.graph.identity, {'user_input': 'fixture'})
            self.assertEqual(runtime.inspect(self.graph.identity).next_nodes, ('L3',))
        self.graph.calls.clear()
        self.graph.fail_stage = None
        with self.graph.open() as runtime:
            view = runtime.inspect(self.graph.identity)
            self.assertEqual(self.graph.calls, [])
            restored = decode_result('L1', view.state['outputs']['L1'])
            self.assertIsInstance(restored['accident_card'].start_time, datetime)
            with self.assertRaisesRegex(ValueError, 'expected_next_stage'):
                runtime.resume(self.graph.identity)
            with self.assertRaisesRegex(ValueError, 'expected_next_stage'):
                runtime.resume(self.graph.identity, expected_next_stage='L2')
            self.assertEqual(runtime.resume(self.graph.identity, expected_next_stage='L3').state['dispatch']['status'], 'awaiting_confirmation')
        self.assertEqual(self.graph.calls, ['L3', 'L4'])

    def test_l4_exception_resume_does_not_recompute_l3(self):
        self.graph.fail_stage = 'L4'
        with self.graph.open() as runtime:
            with self.assertRaises(RuntimeError):
                runtime.start(self.graph.identity, {'user_input': 'fixture'})
        self.graph.calls.clear()
        self.graph.fail_stage = None
        with self.graph.open() as runtime:
            runtime.resume(self.graph.identity, expected_next_stage='L4')
        self.assertEqual(self.graph.calls, ['L4'])

    def test_incomplete_input_never_reaches_solver(self):
        self.graph.incomplete = True
        with self.graph.open() as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
        self.assertEqual(self.graph.calls, ['L1'])
        self.assertEqual(view.interrupts[0]['kind'], 'needs_input')

    def test_exhaustion_and_rejected_terminal_candidate_wait_for_manual(self):
        self.graph.rejections = 100
        with self.graph.open(max_attempts=2) as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
        self.assertEqual(self.graph.calls.count('L2'), 2)
        self.assertEqual(self.graph.calls.count('L3'), 3)
        self.assertEqual(view.state['dispatch']['status'], 'needs_manual')
        self.assertIsNone(view.state['dispatch']['candidate_ref'])
        self.assertEqual(view.interrupts[0]['kind'], 'needs_manual')

    def test_policy_accept_cannot_override_failed_validation(self):
        self.graph.invalid = True
        with self.graph.open(max_attempts=1) as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
            with self.assertRaisesRegex(ValueError, 'No admitted candidate'):
                runtime.candidate(self.graph.identity)
        self.assertEqual(view.state['dispatch']['status'], 'needs_manual')

    def test_candidate_reader_uses_selected_history_instead_of_latest_output(self):
        services = self.graph.services()
        evaluate = services.evaluate
        def sequence(**kwargs):
            result = evaluate(**kwargs)
            if self.graph.calls.count('L4') == 1:
                result['rollback_feedback'] = RollbackFeedback(needs_rerun=True)
            else:
                result['policy_decision'] = {'decision': 'reject'}
                result['validation_result'] = {'is_valid': False}
            return result
        services = replace(services, evaluate=sequence)
        with self.graph.open(services=services) as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
            self.assertEqual(decode_result('L4', view.state['outputs']['L4'])['policy_decision']['decision'], 'reject')
            selected = runtime.candidate(self.graph.identity)
            self.assertEqual(selected['l4_result']['policy_decision']['decision'], 'accept')
            self.assertEqual(view.state['dispatch']['candidate_ref']['index'], 0)

    def test_checkpoint_reference_must_be_a_nonnegative_integer_in_history(self):
        from railway_agent.orchestration.candidate_records import selected_candidate
        with self.graph.open() as runtime:
            state = runtime.start(self.graph.identity, {'user_input': 'fixture'}).state
        for index in (-1, False, 1, None):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, 'invalid index'):
                control = dict(state['dispatch'], candidate_ref={'kind': 'iteration', 'index': index})
                selected_candidate(dict(state, dispatch=control))

    def test_explicit_objective_is_forwarded(self):
        with self.graph.open() as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture', 'optimization_objective': 'min_max_delay'})
        result = decode_result('L2', view.state['outputs']['L2'])
        self.assertEqual(result['planner_decision']['optimization_objective'], 'min_max_delay')

    def test_host_only_options_are_not_silently_ignored(self):
        with self.graph.open() as runtime:
            with self.assertRaisesRegex(ValueError, 'budgets belong to the host'):
                runtime.start(self.graph.identity, {'user_input': 'fixture', 'time_budget_seconds': 10})
            self.assertEqual(self.graph.calls, [])

    def test_changed_contract_cannot_resume_old_iteration_budget(self):
        self.graph.fail_stage = 'L3'
        with self.graph.open(max_attempts=2) as runtime:
            with self.assertRaises(RuntimeError):
                runtime.start(self.graph.identity, {'user_input': 'fixture'})
        with self.graph.open(max_attempts=3) as runtime:
            with self.assertRaisesRegex(ValueError, 'contract changed'):
                runtime.resume(self.graph.identity)

    def test_fresh_process_restores_typed_domain_stages(self):
        self.graph.fail_stage = 'L3'
        with self.graph.open() as runtime:
            with self.assertRaises(RuntimeError):
                runtime.start(self.graph.identity, {'user_input': 'fixture'})
        script = '''
import sys
from pathlib import Path
import unittest
from tests.harness.dispatch_fixtures import GraphFixture
owner = unittest.TestCase()
try:
    case = GraphFixture(owner)
    case.database=Path(sys.argv[1])
    with case.open() as runtime:
        assert runtime.inspect(case.identity).next_nodes == ("L3",)
        assert case.calls == []
        view=runtime.resume(case.identity,expected_next_stage="L3")
        assert view.state["dispatch"]["status"] == "awaiting_confirmation"
        assert case.calls == ["L3","L4"],case.calls
finally:
    owner.doCleanups()
'''
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.graph.database)],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_real_fcfs_and_l4_validation_through_engine_adapter(self):
        from types import SimpleNamespace
        from models.data_loader import get_trains_pydantic, get_stations_pydantic
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
        from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
        self.graph.engine.trains_pydantic = get_trains_pydantic()
        self.graph.engine.stations_pydantic = get_stations_pydantic()
        target = self.graph.engine.trains_pydantic[0]
        stop = target.schedule.stops[0]
        card = AccidentCard(fault_type='fixture', scene_category='突发故障',
                            start_time=datetime.fromisoformat('2026-11-04T' + str(stop.arrival_time)), expected_duration=1,
                            location_code=stop.station_code, location_name=stop.station_name,
                            affected_train_ids=[target.train_id], is_complete=True)
        # Only extraction/planning/wording are substitutes. Solver, metadata,
        # constraint validation, PolicyEngine, and graph stage adapters are real.
        self.graph.engine.layer1 = SimpleNamespace(execute=lambda **kwargs: {'accident_card': card})
        self.graph.engine.layer2 = SimpleNamespace(execute=lambda **kwargs: {'planner_decision': {}})
        self.graph.engine.layer3 = Layer3Scheduler()
        self.graph.engine.layer4 = Layer4Evaluation()
        services = DispatchServices.from_engine(self.graph.engine)
        with patch.object(Layer4Evaluation, '_generate_comprehensive_evaluation',
                          return_value={'natural_language_plan': 'fixture', 'llm_summary': 'fixture', 'response_type': 'fixture'}), \
                patch.object(self.graph.engine, 'execute_full_workflow', side_effect=AssertionError('old main loop invoked')), \
                patch('railway_agent.case_manager.CaseManager', side_effect=AssertionError('unexpected case write')):
            with self.graph.open(services=services) as runtime:
                view = runtime.start(self.graph.identity, {'user_input': 'SYNTHETIC FIXTURE', 'enable_rag': False})
        result = decode_result('L3', view.state['outputs']['L3'])
        evaluation = decode_result('L4', view.state['outputs']['L4'])
        self.assertTrue(result['skill_execution_result']['success'])
        self.assertIn('solver_metadata', result['skill_execution_result'])
        from railway_agent.workflow.l4_grounding import quality_reference_note
        reference = evaluation['evaluation_report'].metadata['quality_reference']
        spec = result['skill_execution_result']['solver_metadata']['problem_spec_snapshot']
        departures = {(tid, station) for tid, station, side, _ in spec['frozen_events'] if side == 1}
        self.assertEqual(reference['frozen_departure_count'], len(departures))
        self.assertGreater(len(departures), 0)
        self.assertIn('冻结', quality_reference_note(reference))
        self.assertNotIn('无扰动参照', quality_reference_note(reference))
        self.assertTrue(evaluation['validation_result']['is_valid'])
        self.assertEqual(evaluation['policy_decision']['decision'], 'accept')
        self.assertEqual(view.state['dispatch']['status'], 'awaiting_confirmation')

    def test_many_replanning_rounds_are_bounded_by_domain_budget(self):
        self.graph.rejections = 100
        with self.graph.open(max_attempts=6) as runtime:
            view = runtime.start(self.graph.identity, {'user_input': 'fixture'})
        self.assertEqual(len(view.state['dispatch']['history']), 6)
        self.assertEqual(view.state['dispatch']['status'], 'needs_manual')


if __name__ == '__main__':
    unittest.main()
