"""Returned solver failures are domain feedback, not infrastructure retries."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import threading

from models.workflow_models import WorkflowResult
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.codec import decode_result
from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
from railway_agent.request_budget import request_scope
from tests.harness.dispatch_fixtures import GraphFixture


class FailureRoutingTests(unittest.TestCase):
    def test_repeated_returned_failures_exhaust_into_manual_not_compute_retry(self):
        fixture = GraphFixture(self)
        services = fixture.services()
        def failed(**kwargs):
            fixture.calls.append('L3')
            return Layer3Scheduler()._build_error_result('fcfs', 'controlled repeated failure')
        def evaluate(**kwargs):
            fixture.calls.append('L4')
            return Layer4Evaluation().execute(**kwargs)
        services = replace(services, schedule=failed, evaluate=evaluate)
        with fixture.open(max_attempts=2, services=services) as runtime:
            view = runtime.start(fixture.identity, {'user_input': 'explicit unit fixture', 'enable_rag': False})
        self.assertEqual(fixture.calls, ['L1', 'snapshot', 'L2', 'L3', 'L4', 'L2', 'L3', 'L4', 'L3'])
        self.assertEqual(view.interrupts[0]['kind'], 'needs_manual')
        self.assertEqual(len(view.state['dispatch']['history']), 2)
        self.assertFalse(view.errors)

    def test_cancellation_is_not_converted_to_solver_replanning(self):
        fixture = GraphFixture(self)
        services = fixture.services()
        cancel = threading.Event()
        def canceled(**kwargs):
            fixture.calls.append('L3')
            cancel.set()
            return Layer3Scheduler()._build_error_result('mip', 'discarded after cancellation')
        services = replace(services, schedule=canceled)
        with fixture.open(services=services) as runtime:
            with request_scope(30, cancel_event=cancel), self.assertRaises(TimeoutError):
                runtime.start(fixture.identity, {'user_input': 'explicit unit fixture', 'enable_rag': False})
            view = runtime.inspect(fixture.identity)
        self.assertEqual(fixture.calls, ['L1', 'snapshot', 'L2', 'L3'])
        self.assertEqual(view.next_nodes, ('L3',))
        self.assertNotIn('L3', view.state['outputs'])

    def first_solver_failure(self, message):
        """Use actual L3 failure and L4 feedback, then resume the normal fixture."""
        fixture = GraphFixture(self)
        services = fixture.services()

        def schedule(**kwargs):
            if 'L3' not in fixture.calls:
                fixture.calls.append('L3')
                return Layer3Scheduler()._build_error_result('mip', message)
            return services.schedule(**kwargs)

        def evaluate(**kwargs):
            if not kwargs['skill_execution_result'].get('success'):
                fixture.calls.append('L4')
                return Layer4Evaluation().execute(**kwargs)
            return services.evaluate(**kwargs)

        return fixture, replace(services, schedule=schedule, evaluate=evaluate)

    def run_sync(self, original, services, **options):
        """Use the graph fixture at the synchronous stage boundaries."""
        engine = original.engine
        engine.layer1 = SimpleNamespace(execute=services.model_incident)
        engine.layer2 = SimpleNamespace(execute=services.plan)
        engine.layer3 = SimpleNamespace(execute=services.schedule)
        def evaluate(skill_execution_result, solver_response, **kwargs):
            return services.evaluate(skill_execution_result=skill_execution_result,
                                     solver_response=solver_response, **kwargs)

        engine.layer4 = SimpleNamespace(execute=evaluate)
        engine._select_best_iteration = services.choose_best
        engine.trains_pydantic, engine.stations_pydantic = [], []
        # Original snapshot entry uses the same explicit fixture as the graph.
        def snapshot(request, **kwargs):
            original.calls.append('snapshot')
            from models.workflow_models import NetworkSnapshot
            from datetime import datetime
            return NetworkSnapshot(snapshot_time=datetime(2026, 11, 4, 8))
        with patch.object(engine, '_build_canonical_request', return_value=None), \
                patch('railway_agent.llm_workflow_engine.SnapshotBuilder.build', side_effect=snapshot), \
                patch.object(engine, '_build_success_result', return_value=WorkflowResult(success=True)) as build:
            result = engine.execute_full_workflow('explicit parity fixture', enable_rag=False, **options)
        return result, build.call_args.kwargs['best_iteration'] if build.called else None

    def test_cancellation_during_stage_notification_prevents_new_work(self):
        for stage in ('L2', 'L3', 'L4', 'fallback'):
            with self.subTest(stage=stage):
                fixture = GraphFixture(self)
                fixture.invalid = True
                cancel = threading.Event()
                before = []

                def progress(event):
                    if event['stage'] == stage and event['status'] == 'running':
                        before.extend(fixture.calls)
                        cancel.set()

                with request_scope(60, cancel), self.assertRaises(TimeoutError):
                    self.run_sync(fixture, fixture.services(), progress_callback=progress)
                self.assertTrue(cancel.is_set())
                self.assertEqual(fixture.calls, before)

    def test_iteration_keeps_stage_times_evidence_and_original_plan(self):
        plan = {"optimization_objective": "min_avg_delay"}
        evidence = {}
        engine = SimpleNamespace(
            trains_pydantic=[], stations_pydantic=[],
            layer2=SimpleNamespace(execute=lambda **kw: {"planner_decision": plan, "knowledge_context": {"id": 2}}),
            layer3=SimpleNamespace(execute=lambda **kw: {"skill_execution_result": kw["planner_decision"]}),
            layer4=SimpleNamespace(execute=lambda **kw: {"knowledge_context": {"id": 4}}),
        )
        with patch("railway_agent.llm_workflow_engine.time") as clock:
            clock.monotonic.side_effect = [0, 1, 3, 4, 7, 8, 12, 13]
            result, timing = LLMWorkflowEngine._execute_iteration(
                engine, None, None, number=1, previous_feedback=None, enable_rag=True,
                objective="min_max_delay", knowledge_contexts=evidence, progress=lambda *args: None,
            )
        self.assertEqual(timing, {"attempt": 1, "l2_seconds": 2, "l3_seconds": 3,
                                  "l4_seconds": 4, "attempt_total_seconds": 13})
        self.assertEqual(evidence, {"L2": {"id": 2}, "L3": {}, "L4": {"id": 4}})
        self.assertEqual(plan, {"optimization_objective": "min_avg_delay"})
        self.assertEqual(result["l3_result"]["skill_execution_result"]["optimization_objective"], "min_max_delay")

    def test_wall_clock_jump_does_not_exhaust_workflow_budget(self):
        fixture = GraphFixture(self)
        with patch('railway_agent.llm_workflow_engine.time') as clock:
            clock.time.side_effect = [100, 10000]
            clock.monotonic.return_value = 30
            result, selected = self.run_sync(fixture, fixture.services(), time_budget_seconds=10)
        self.assertTrue(result.success)
        self.assertEqual(selected, 1)

    def test_parent_deadline_after_terminal_solver_prevents_evaluation(self):
        fixture = GraphFixture(self)
        fixture.invalid = True
        services = fixture.services()
        with patch('railway_agent.request_budget.time') as clock:
            clock.monotonic.return_value = 100

            def schedule(**kwargs):
                result = services.schedule(**kwargs)
                if kwargs['planner_decision'] == {}:
                    clock.monotonic.return_value = 102
                return result

            with request_scope(1), self.assertRaises(TimeoutError):
                self.run_sync(fixture, replace(services, schedule=schedule), time_budget_seconds=30)
        self.assertEqual(fixture.calls[-2:], ['L4', 'L3'])

    def test_returned_failure_stage_order_matches_legacy_workflow(self):
        original, services = self.first_solver_failure('controlled parity fixture')
        result, selected = self.run_sync(original, services)
        self.assertTrue(result.success)
        self.assertEqual(selected, 2)
        graph_fixture, graph_services = self.first_solver_failure('controlled parity fixture')
        with graph_fixture.open(services=graph_services) as runtime:
            runtime.start(graph_fixture.identity, {'user_input': 'explicit parity fixture', 'enable_rag': False})
        self.assertEqual(original.calls, graph_fixture.calls)
        self.assertEqual(original.calls, ['L1', 'snapshot', 'L2', 'L3', 'L4', 'L2', 'L3', 'L4'])

    def test_invalid_selector_never_picks_a_candidate_or_triggers_fcfs(self):
        for value in (-1, False, 1, None):
            with self.subTest(value=value):
                def choose_best(candidates, *, objective):
                    return value

                sync = GraphFixture(self)
                with self.assertLogs('railway_agent.llm_workflow_engine', level='ERROR'):
                    result, selected = self.run_sync(sync, replace(sync.services(), choose_best=choose_best))
                self.assertFalse(result.success)
                self.assertIn('invalid index', result.error)
                self.assertIsNone(selected)
                graph = GraphFixture(self)
                with graph.open(services=replace(graph.services(), choose_best=choose_best)) as runtime:
                    with self.assertRaisesRegex(ValueError, 'invalid index'):
                        runtime.start(graph.identity, {'user_input': 'fixture', 'enable_rag': False})
                    self.assertEqual(runtime.inspect(graph.identity).next_nodes, ('select',))
                self.assertEqual(sync.calls, graph.calls)
                self.assertEqual(sync.calls.count('L3'), 1)

    def test_terminal_stage_timeout_keeps_timeout_semantics_in_both_paths(self):
        for stage in ("L3", "L4"):
            with self.subTest(stage=stage):
                sync, graph = GraphFixture(self), GraphFixture(self)

                def services(fixture):
                    fixture.invalid = True
                    original = fixture.services()
                    method = "schedule" if stage == "L3" else "evaluate"

                    def timeout_on_second_call(**kwargs):
                        if fixture.calls.count(stage) == 1:
                            fixture.calls.append(stage)
                            raise TimeoutError("terminal stage deadline")
                        return getattr(original, method)(**kwargs)

                    return replace(original, **{method: timeout_on_second_call})

                with graph.open(services=services(graph)) as runtime:
                    with self.assertRaisesRegex(TimeoutError, "terminal stage deadline"):
                        runtime.start(graph.identity, {"user_input": "fixture", "enable_rag": False})
                    self.assertEqual(runtime.inspect(graph.identity).next_nodes, ("terminal_" + stage,))
                    interrupted = list(graph.calls)
                    graph.invalid = False
                    resumed = runtime.resume(graph.identity, expected_next_stage="terminal_" + stage)
                    self.assertEqual(resumed.state["dispatch"]["candidate_ref"], {"kind": "terminal"})
                    expected = ["L3", "L4"] if stage == "L3" else ["L4"]
                    self.assertEqual(graph.calls, interrupted + expected)
                result, selected = self.run_sync(sync, services(sync))
                self.assertEqual(sync.calls, interrupted)
                self.assertIsNone(selected)
                self.assertFalse(result.success)
                self.assertTrue(result.debug_trace.get("timeout"))
                self.assertEqual(result.error, "terminal stage deadline")

    def test_terminal_fcfs_requires_both_policy_and_validation_in_both_paths(self):
        from config import DispatchEnvConfig
        attempts = DispatchEnvConfig.get('agent_workflow.ardo_max_attempts', 3)
        for rejected, invalid, expected in ((attempts, False, True), (attempts + 1, False, False), (0, True, False)):
            with self.subTest(rejected=rejected, invalid=invalid):
                sync, graph = GraphFixture(self), GraphFixture(self)
                for fixture in (sync, graph):
                    fixture.rejections, fixture.invalid = rejected, invalid
                result, selected = self.run_sync(sync, sync.services())
                with graph.open(max_attempts=attempts) as runtime:
                    view = runtime.start(graph.identity, {'user_input': 'fixture', 'enable_rag': False})
                self.assertEqual(sync.calls, graph.calls)
                self.assertEqual(result.success, expected)
                self.assertEqual(selected, 0 if expected else None)
                control = view.state['dispatch']
                self.assertEqual(control['status'], 'awaiting_confirmation' if expected else 'needs_manual')
                self.assertEqual(control['candidate_ref'], {'kind': 'terminal'} if expected else None)
                self.assertIsNotNone(control['history'][-1]['feedback'])

    def test_profiled_rounds_compare_raw_objective_before_weighted_score(self):
        from railway_agent.workflow.dispatch_rules import select_best_iteration
        from scheduler_comparison.metrics import ConstraintProfileMismatch

        def candidate(total, maximum, fixed, affected_avg, profile="common"):
            skill = dict(total_delay_minutes=total, max_delay_minutes=maximum,
                         fixed_population_avg_max_delay_minutes=fixed, avg_delay_minutes=affected_avg,
                         solver_metadata={"constraint_profile_fingerprint": profile})
            return dict(l3_result=dict(skill_execution_result=skill), l4_result={})

        first = candidate(6500, 50, 39, 10)
        second = candidate(6400, 51, 38, 80)
        for objective, expected in (("min_total_delay", 1), ("min_max_delay", 0), ("min_avg_delay", 1)):
            with self.subTest(objective=objective):
                self.assertEqual(select_best_iteration([first, second], objective), expected)
                self.assertEqual(select_best_iteration([second, first], objective), 1 - expected)
        with self.assertRaises(ConstraintProfileMismatch):
            select_best_iteration([first, candidate(1, 1, 1, 1, "other")])
        for bad in (None, -1, True, float("inf"), float("nan")):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                select_best_iteration([first, candidate(1, 1, bad, 1)], "min_avg_delay")

    def test_tied_primary_keeps_secondary_differences_above_cap(self):
        from railway_agent.workflow.dispatch_rules import select_best_iteration

        def row(total, peak=50):
            return {"l3_result": {"skill_execution_result": {
                "total_delay_minutes": total, "max_delay_minutes": peak,
                "fixed_population_avg_max_delay_minutes": 10, "avg_delay_minutes": 70,
                "solver_metadata": {"constraint_profile_fingerprint": "same"},
            }}, "l4_result": {}}

        worse, better, outsider = row(6500), row(6400), row(100000, 51)
        self.assertEqual(select_best_iteration([worse, better], "min_max_delay"), 1)
        self.assertEqual(select_best_iteration([outsider, worse, better], "min_max_delay"), 2)
        self.assertEqual(select_best_iteration([better, better], "min_max_delay"), 0)

    def test_legacy_unprofiled_average_is_per_affected_train_and_ties_keep_first(self):
        from railway_agent.workflow.dispatch_rules import iteration_score_components, select_best_iteration
        from config import DispatchEnvConfig
        weights = dict.fromkeys(('max_delay', 'total_delay', 'on_time', 'affected', 'propagation'), 0.0)
        weights['avg_delay'] = 1.0

        def candidate(average, fixed):
            skill = dict(avg_delay_minutes=average, fixed_population_avg_max_delay_minutes=fixed)
            return dict(l3_result=dict(skill_execution_result=skill), l4_result={})

        first, second = candidate(2, 1), candidate(1, 2)
        with patch('railway_agent.workflow.dispatch_rules.iteration_weights', return_value=weights), \
                patch.object(DispatchEnvConfig, 'scoring_avg_delay_baseline_minutes', return_value=10):
            self.assertEqual(iteration_score_components(first, weights)['avg_delay'], 20)
            self.assertEqual(select_best_iteration([first, second], 'min_avg_delay'), 1)
            self.assertEqual(select_best_iteration([second, second], 'min_avg_delay'), 0)

    def test_final_feedback_merges_suggestions_in_source_order_without_replanning(self):
        from railway_agent.workflow.dispatch_rules import assess_iteration, build_feedback
        fields = dict(rollback_reason='fixture', needs_rerun=True, suggested_fixes=['B', 'A'])
        for rollback in (fields, SimpleNamespace(**fields)):
            l4 = dict(rollback_feedback=rollback, policy_decision={'suggested_fixes': ['B', 'C']})
            diagnosis, replan = assess_iteration(l4, 1, 2, feedback=build_feedback)
            self.assertFalse(replan)
            self.assertEqual(diagnosis['iteration'], 2)
            self.assertEqual(diagnosis['suggested_fixes'], ['B', 'A', 'C'])

    def test_actual_l4_preserves_solver_failure_diagnosis(self):
        failed = Layer3Scheduler()._build_error_result('mip', 'controlled unit fixture: solver unavailable')
        result = Layer4Evaluation().execute(failed['skill_execution_result'], failed['solver_response'], enable_rag=False)
        feedback = LLMWorkflowEngine.__new__(LLMWorkflowEngine)._build_feedback_dict(
            result['rollback_feedback'], result, 0, 3)
        self.assertTrue(result['rollback_feedback'].needs_rerun)
        self.assertEqual(feedback['failure_type'], 'solver_error')
        self.assertEqual(feedback['failed_solver'], 'mip')
        self.assertEqual(feedback['action'], 'next_solver')
        self.assertEqual(feedback['banned_solvers'], ['mip'])
        self.assertFalse(result['explanation_admitted'])
        self.assertIsNone(result['validation_result'])

    def test_actual_l4_never_bans_fcfs_after_execution_failure(self):
        failed = Layer3Scheduler()._build_error_result('fcfs', 'controlled unit fixture')
        result = Layer4Evaluation().execute(failed['skill_execution_result'], failed['solver_response'], enable_rag=False)
        feedback = LLMWorkflowEngine.__new__(LLMWorkflowEngine)._build_feedback_dict(
            result['rollback_feedback'], result, 0, 3)
        self.assertEqual(feedback['failure_type'], 'solver_error')
        self.assertEqual(feedback['action'], 'replan')
        self.assertEqual(feedback['banned_solvers'], [])

    def test_returned_l3_failure_goes_l4_then_l2_not_direct_l3_retry(self):
        fixture, services = self.first_solver_failure('controlled returned-failure fixture')
        feedback_seen = []
        plan = services.plan

        def capture_feedback(**kwargs):
            if kwargs.get('previous_feedback') is not None:
                feedback_seen.append(kwargs['previous_feedback'])
            return plan(**kwargs)
        services = replace(services, plan=capture_feedback)
        with fixture.open(services=services) as runtime:
            view = runtime.start(fixture.identity, {'user_input': 'explicit unit fixture', 'enable_rag': False})
        self.assertEqual(fixture.calls, ['L1', 'snapshot', 'L2', 'L3', 'L4', 'L2', 'L3', 'L4'])
        self.assertEqual(feedback_seen[0]['banned_solvers'], ['mip'])
        self.assertFalse(decode_result('L3', view.state['dispatch']['history'][0]['L3'])['success'])
        self.assertEqual(view.state['dispatch']['status'], 'awaiting_confirmation')


if __name__ == '__main__':
    unittest.main()
