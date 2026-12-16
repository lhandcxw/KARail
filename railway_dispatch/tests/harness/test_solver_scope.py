"""Planner scope, solver configuration and cooperative cancellation."""
from datetime import datetime
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from models.workflow_models import AccidentCard, NetworkSnapshot
from railway_agent.request_budget import request_scope
from railway_agent.workflow.layer2_planner import Layer2Planner
from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
from scheduler_comparison.scheduler_interface import SchedulerRegistry
from tests.ttr_acceptance.fixtures import following


class SchedulerOptionsTests(unittest.TestCase):
    def setUp(self):
        self.layer = Layer3Scheduler()
        self.adapter = Mock(supported_options={
            'time_limit', 'optimality_gap', 'problem_spec', 'active_station_codes',
            'cancel_event', 'external_snapshot', 'warm_start_schedule'})
        self.adapter.solve.return_value = SimpleNamespace(
            success=False, message='fixture', metadata={},
            metrics=SimpleNamespace(fixed_population_avg_max_delay_seconds=0))
        self.layer._get_scheduler = Mock(return_value=self.adapter)

    def test_same_scope_and_stop_handle_on_both_paths(self):
        injection = object()
        stop = Event()
        cfg = dict(problem_spec=object(), active_station_codes=('X',), external_snapshot=True,
                   time_limit=10, delay_injection=injection, internal_note='fixture')
        with request_scope(10, stop):
            self.layer._run_single_scheduler('hierarchical', 'min_total_delay', None, [], [], cfg, '')
            captured = self.layer._with_task_stop(cfg)
        self.layer._run_one_scheduler('hierarchical', 'min_total_delay', injection, [], [], captured)
        first, second = self.layer._get_scheduler.call_args_list
        self.assertEqual(first, second)
        self.assertIs(second.kwargs['problem_spec'], cfg['problem_spec'])
        self.assertEqual(second.kwargs['active_station_codes'], ('X',))
        self.assertNotIn('cancel_event', cfg)
        self.assertEqual(self.adapter.solve.call_count, 2)
        stop.set()
        for call in self.adapter.solve.call_args_list:
            self.assertIs(call.args[0], injection)
            options = call.kwargs['solver_config']
            self.assertEqual(set(options), {'time_limit', 'problem_spec', 'active_station_codes',
                                            'cancel_event', 'external_snapshot'})
            self.assertTrue(options['cancel_event']())

    def test_portfolio_override_and_warm_start_are_per_invocation(self):
        cfg = dict(optimality_gap=0.01, portfolio_optimality_gap=0.02, warm_start_schedule={'G1': []})
        self.layer._run_one_scheduler('mip', 'min_total_delay', object(), [], [], cfg)
        options = self.adapter.solve.call_args.kwargs['solver_config']
        self.assertEqual(options['optimality_gap'], 0.02)
        self.assertIs(options['warm_start_schedule'], cfg['warm_start_schedule'])
        self.assertNotIn('portfolio_optimality_gap', options)
        self.assertEqual(cfg['optimality_gap'], 0.01)
        self.adapter.set_warm_start.assert_not_called()


class SolverScopeTests(unittest.TestCase):
    def test_comparison_respects_parent_budget_and_preserves_queue(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills
        trains, stations, injection = following()
        skill = skills.MultiSolverComparisonSkill(trains, stations)
        queue = ['mip', 'hierarchical', 'fcfs']
        with request_scope(10), patch.object(skill, '_build_delay_injection', return_value=injection), patch.object(
                skills, '_get_scheduler_instance', return_value=None) as create:
            result = skill.execute(['A'], ['S0'], {}, strategies=queue, time_budget=300)
        self.assertEqual(queue, ['mip', 'hierarchical', 'fcfs'])
        self.assertEqual([call.args[0] for call in create.call_args_list], ['fcfs'])
        self.assertLessEqual(create.call_args.kwargs['time_limit'], 10)
        self.assertEqual(result.delay_statistics['strategies_skipped'], 2)

    def test_oversized_mip_reports_limits_without_creating_solver(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills
        trains, stations, injection = following()
        skill = skills.MultiSolverComparisonSkill(trains, stations)
        limit = skills.DispatchEnvConfig.get("solver_selection.hard_constraints.mip_max_trains", 150)
        with patch.object(skill, '_build_delay_injection', return_value=injection), patch.object(
                skills, '_get_scheduler_instance') as create:
            result = skill.execute(['A'] * (limit + 1), ['S0'], {}, strategies=['mip'])
        create.assert_not_called()
        self.assertEqual(result.delay_statistics['strategies_skipped'], 1)
        self.assertIn(str(limit), result.delay_statistics['results'][0]['error'])

    def test_cancel_during_comparison_stops_before_next_solver(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills
        trains, stations, injection = following()
        skill = skills.MultiSolverComparisonSkill(trains, stations)
        stop = Event()
        scheduler = Mock()
        scheduler.solve.side_effect = lambda *args, **kwargs: stop.set()
        with request_scope(60, stop), patch.object(skill, '_build_delay_injection', return_value=injection), patch.object(
                skills, '_get_scheduler_instance', return_value=scheduler) as create:
            with self.assertRaises(TimeoutError):
                skill.execute(['A'], ['S0'], {}, strategies=['fcfs', 'mip'])
        create.assert_called_once()
        self.assertTrue(scheduler.solve.call_args.kwargs['solver_config']['cancel_event']())

    def test_recommendation_does_not_expand_explicit_comparison_budget(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills
        with patch.object(skills.MultiSolverComparisonSkill, 'execute', return_value=Mock(success=False)) as compare:
            skills.SolverRecommendationSkill()._run_actual_comparison(
                ['A'], ['S0'], {}, 'min_total_delay', time_budget=40)
        self.assertEqual(compare.call_args.kwargs['time_budget'], 40)

    def test_recommendation_distinguishes_measured_rule_and_fallback_sources(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills

        skill = skills.SolverRecommendationSkill([], [])
        card = SimpleNamespace(affected_train_ids=["A"], expected_duration=5)
        rows = [{"scheduler": "fcfs", "success": True, "total_delay_minutes": 8},
                {"scheduler": "mip", "success": True, "skipped": True, "total_delay_minutes": 0}]
        for budget, outcome, source, legacy in (
            (1, None, "rule", False),
            (120, Mock(success=True, delay_statistics={"results": rows}), "comparison", True),
            (120, Mock(success=False, delay_statistics={"results": rows[1:]}), "no_candidate_fallback", True),
            (120, Mock(success=False, delay_statistics={"results": rows}), "comparison_failed_fallback", True),
            (120, ValueError("fixture"), "rule_after_error", False),
        ):
            with self.subTest(source=source), patch.object(
                skills.MultiSolverComparisonSkill, "execute", side_effect=[outcome]
            ) as compare:
                stats = skill.execute(["A"], ["S0"], {}, accident_card=card, time_budget=budget).delay_statistics
                self.assertEqual(stats["recommendation_source"], source)
                self.assertEqual(stats["scenario_analysis"]["small_scale_exact"], legacy)
                self.assertEqual(compare.called, budget == 120)
                if legacy:
                    self.assertEqual(stats["execution_pipeline"], ["fcfs"])
        with patch.object(skills.MultiSolverComparisonSkill, "execute", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                skill.execute(["A"], ["S0"], {}, accident_card=card)

    def test_recommendation_forwards_requested_candidates_and_preserves_defaults(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills

        skill = skills.SolverRecommendationSkill([], [])
        card = SimpleNamespace(affected_train_ids=["A"], expected_duration=5)
        with patch.object(skills.MultiSolverComparisonSkill, "execute", return_value=Mock(success=False)) as compare:
            for requested in (["mip"], [], None):
                skill.execute(["A"], ["S0"], {}, accident_card=card, strategies=requested)
                self.assertEqual(compare.call_args.kwargs["strategies"],
                                 requested or ["fcfs", "max-delay-first", "hierarchical", "mip"])

    def test_missing_objective_does_not_become_zero_in_tool_ranking(self):
        from railway_agent.adapters.skill_impl import solver_skills as skills

        trains, stations, injection = following()
        skill = skills.MultiSolverComparisonSkill(trains, stations)
        metrics = {"total_delay_seconds": 60, "max_delay_seconds": 30, "avg_delay_seconds": 60}
        for value in (None, float("nan"), -1, False, 0):
            with self.subTest(value=value), patch.object(skill, "_build_delay_injection", return_value=injection), \
                    patch.object(skills, "_get_scheduler_instance") as create:
                row = dict(metrics)
                if value is not None:
                    row["fixed_population_avg_max_delay_seconds"] = value
                create.return_value.solve.return_value = SimpleNamespace(
                    success=True, metrics=row, message="", metadata={"constraint_profile_fingerprint": "fixture"})
                output = skill.execute(["A"], ["S0"], {}, "min_avg_delay", strategies=["fcfs"])
                self.assertEqual(output.success, type(value) is int and value == 0)

    def test_average_objective_uses_fixed_population_in_ranking_table_and_baseline(self):
        from scheduler_comparison.comparator import SchedulerComparator, ComparisonCriteria
        from scheduler_comparison.metrics import EvaluationMetrics
        from scheduler_comparison.scheduler_interface import SchedulerResult, SchedulerType

        trains, stations, injection = following()
        comparator = SchedulerComparator(trains, stations)
        for name, total, avg, fixed in [("fcfs", 180, 90, 60), ("mip", 200, 100, 50)]:
            metrics = EvaluationMetrics(total_delay_seconds=total, avg_delay_seconds=avg,
                                        fixed_population_avg_max_delay_seconds=fixed)
            response = SchedulerResult(True, name, SchedulerType.HIERARCHICAL, {}, metrics,
                                       metadata={"constraint_profile_fingerprint": "common"})
            comparator._schedulers[name] = Mock(solve=Mock(return_value=response))
        report = comparator.compare_all(injection, objective="min_avg_delay")
        self.assertEqual(report.winner.scheduler_name, "mip")
        self.assertEqual(report.baseline_metrics.fixed_population_avg_max_delay_seconds, 55)
        self.assertAlmostEqual(report.winner.improvement_over_baseline["fixed_population_avg_max_delay_improvement"],
                               500 / 55)
        self.assertIn("固定集合平均最大延误", report.get_ranking_table())
        self.assertIn("0.83", report.get_ranking_table())
        explicit = comparator.compare_all(injection, criteria=ComparisonCriteria.MIN_TOTAL_DELAY,
                                          objective="min_avg_delay")
        self.assertEqual(explicit.winner.scheduler_name, "fcfs")

    def test_comparison_requires_one_known_profile_and_retains_failure_evidence(self):
        from railway_agent.adapters.skill_impl.solver_skills import (
            MultiSolverComparisonSkill, SolverRecommendationSkill)
        from scheduler_comparison.comparator import SchedulerComparator
        from scheduler_comparison.metrics import EvaluationMetrics
        from scheduler_comparison.scheduler_interface import SchedulerResult, SchedulerType

        trains, stations, injection = following()
        names = ['fcfs', 'max-delay-first']
        for second, success, comparable in [('other', True, False), ('', True, False),
                                             (None, True, False), (None, False, True), ('same', True, True)]:
            with self.subTest(second=second, success=success):
                cmp = SchedulerComparator(trains, stations)
                for name, profile, ok, delay in [('fcfs', 'same', True, 120), (names[1], second, success, 60)]:
                    response = SchedulerResult(
                        ok, name, SchedulerType.HIERARCHICAL, {}, EvaluationMetrics(total_delay_seconds=delay),
                        metadata={'constraint_profile_fingerprint': profile})
                    cmp._schedulers[name] = Mock(solve=Mock(return_value=response))
                report = cmp.compare_all(injection)
                self.assertEqual(report.success, comparable)
                self.assertEqual(report.winner is not None, comparable)
                skill = MultiSolverComparisonSkill(trains, stations)
                with patch.object(skill, '_build_delay_injection', return_value=injection), patch(
                        'railway_agent.adapters.skill_impl.solver_skills._get_scheduler_instance',
                        side_effect=lambda name, *args, **kw: cmp._schedulers[name]):
                    output = skill.execute(['A'], ['S0'], {}, strategies=names)
                stats = output.delay_statistics
                self.assertEqual(len(stats['results']), 2)
                self.assertEqual(output.success, comparable)
                if comparable:
                    self.assertEqual(stats['best_scheduler'], names[1] if success else 'fcfs')
                    continue
                layer = Layer3Scheduler()
                with patch.object(layer, '_build_delay_injection', return_value=injection), patch.object(
                        layer, '_run_recommended', return_value=stats['results']):
                    refused = layer._run_multi_scheduler_comparison(
                        names, 'min_total_delay', self.card, trains, stations,
                        [{'solver': name} for name in names], '', planner_decision={})
                self.assertFalse(refused['success'])
                self.assertEqual(refused['skill_execution_result']['error'], output.message)
                self.assertIsNone(stats['best_scheduler'])
                self.assertEqual(stats['pareto_solvers'], [])
                self.assertIsNone(stats['mip_value_report'])
                with patch.object(MultiSolverComparisonSkill, 'execute', return_value=output):
                    choice, _, pipeline, _ = SolverRecommendationSkill(trains, stations)._run_actual_comparison(
                        ['A'], ['S0'], {}, 'min_total_delay')
                self.assertEqual((choice, pipeline), ('fcfs', ['fcfs']))

    def test_stop_reaches_serial_parallel_and_fallback_solvers(self):

        trains, stations, injection = following()
        layer = Layer3Scheduler()
        stop = Event()
        received = {}

        def fail(name, objective, request, trains, stations, config):
            received[name] = config.get("cancel_event")
            return {"scheduler": name, "success": False, "error": "controlled failure"}

        names = ["fcfs", "max-delay-first", "mip"]
        with request_scope(60, cancel_event=stop), patch.object(layer, "_run_one_scheduler", side_effect=fail), \
                patch.object(layer, "_build_delay_injection", return_value=injection):
            layer._run_multi_scheduler_comparison(
                names, "min_total_delay", self.card, trains, stations,
                [{"solver": name} for name in names], "", planner_decision={"fallback_plan": "使用ils"})
            self.assertEqual(set(received), {*names, "ils"})
            for signal in received.values():
                self.assertTrue(callable(signal))
                self.assertFalse(signal())
            stop.set()
            self.assertTrue(all(signal() for signal in received.values()))

    def test_single_fcfs_honors_parent_stop_without_leaking_to_next_call(self):

        trains, stations, injection = following()
        layer = Layer3Scheduler()
        card = self.card.model_copy(update={"affected_train_ids": ["A"]})
        config = {"delay_injection": injection}
        stop = Event()
        stop.set()
        with request_scope(60, cancel_event=stop), request_scope(30):
            result = layer._run_single_scheduler("fcfs", "min_total_delay", card, trains, stations, config, "")
        self.assertFalse(result["success"])
        self.assertNotIn("cancel_event", config)
        result = layer._run_single_scheduler("fcfs", "min_total_delay", card, trains, stations, config, "")
        self.assertTrue(result["success"], result)

    def setUp(self):
        with patch.object(Layer2Planner, '_build_registry', return_value=None):
            self.planner = Layer2Planner([], [])
        self.card = AccidentCard(scene_category='突发故障', fault_type='设备故障', expected_duration=5,
                                 affected_train_ids=['G1215'], is_complete=True)
        self.snapshot = NetworkSnapshot(snapshot_time=datetime(2026, 11, 4, 8))
        self.prompts = []

    def plan(self, snapshot, names, feedback=None, **request):
        def generation(llm, messages, card):
            self.prompts.append(messages)
            # Explicit model substitute; execute, parsing and scope admission are real.
            import json
            return self.planner._parse_output(json.dumps({'solver_names': names}))
        with patch.object(self.planner, '_get_llm_caller', return_value=object()), \
                patch.object(self.planner, '_run_agent_loop', side_effect=generation), \
                patch.object(self.planner, '_execute_tool', return_value={'available': False}):
            self.last_output = self.planner.execute(self.card, network_snapshot=snapshot,
                                                    previous_feedback=feedback, enable_rag=False, **request)
            return self.last_output['planner_decision']

    def test_original_request_and_explicit_objective_reach_planning_prompt(self):
        raw = '请优化总延误；保留这段原文。'
        result = self.plan(self.snapshot,['fcfs'],user_input=raw,optimization_objective='min_max_delay')
        prompt = self.prompts[0][1]['content']
        self.assertIn(raw,prompt)
        self.assertIn('调用方显式指定优化目标：min_max_delay',prompt)
        self.assertEqual(result['optimization_objective'],'min_max_delay')

    def test_invalid_objective_is_rejected_before_inference(self):
        with self.assertRaisesRegex(ValueError,'Unsupported planning objective'):
            self.planner.execute(self.card,optimization_objective='unknown')

    def test_snapshot_excludes_hierarchical_but_preserves_mip_and_evidence(self):
        result = self.plan(self.snapshot, ['hierarchical', 'mip'])
        self.assertEqual([item['solver'] for item in result['recommended_solvers']], ['fcfs', 'mip'])
        self.assertEqual(result['solver_scope']['excluded_solvers'][0]['solver'], 'hierarchical')
        self.assertEqual(result['solver_scope']['excluded_solvers'][0]['code'], 'REQUIRES_COMPLETE_MODEL')
        self.assertEqual(result['solver_scope'], self.last_output['tool_evidence']['solver_scope'])
        self.assertIn('本轮求解器输入契约', self.prompts[0][1]['content'])

    def test_full_model_recommendation_remains_available(self):
        result = self.plan(None, ['hierarchical'])
        self.assertEqual([item['solver'] for item in result['recommended_solvers']], ['fcfs', 'hierarchical'])

    def test_fcfs_parse_fallback_cannot_reintroduce_incompatible_solver(self):
        for names in (['fcfs'], [], ['hierarchical']):
            with self.subTest(names=names):
                result = self.plan(self.snapshot, names)
                self.assertEqual([item['solver'] for item in result['recommended_solvers']], ['fcfs'])

    def test_scope_and_ardo_bans_do_not_leak_between_calls(self):
        first = self.plan(self.snapshot, ['hierarchical', 'mip'], {'banned_solvers': ['mip', 'fcfs']})
        second = self.plan(None, ['hierarchical', 'mip'])
        third = self.plan(self.snapshot, ['hierarchical', 'mip'])
        self.assertEqual([item['solver'] for item in first['recommended_solvers']], ['fcfs'])
        self.assertEqual([item['solver'] for item in second['recommended_solvers']], ['fcfs', 'hierarchical', 'mip'])
        self.assertEqual([item['solver'] for item in third['recommended_solvers']], ['fcfs', 'mip'])

    def test_hierarchical_requirement_is_declared_on_registered_adapter(self):
        self.assertTrue(SchedulerRegistry.get('hierarchical').requires_complete_model)
        self.assertFalse(SchedulerRegistry.get('mip').requires_complete_model)

    def test_l3_textual_fallback_cannot_reintroduce_snapshot_incompatibility(self):
        from models.data_loader import get_trains_pydantic, get_stations_pydantic
        trains, stations = get_trains_pydantic(), get_stations_pydantic()
        snapshot = NetworkSnapshot(snapshot_time=datetime(2026, 11, 4, 8),
                                   trains=[trains[0].model_dump(mode='json')],
                                   stations=[station.model_dump(mode='json') for station in stations])
        card = self.card.model_copy(update={'affected_train_ids': [trains[0].train_id],
                                            'location_type': 'station',
                                            'location_code': trains[0].schedule.stops[0].station_code})
        scheduler = Layer3Scheduler()
        # Actual L3 constructs failures; a factory outage forces its fallback branch.
        with patch.object(scheduler, '_get_scheduler', return_value=None) as factory:
            result = scheduler.execute(accident_card=card, trains=trains, stations=stations,
                                       network_snapshot=snapshot, enable_rag=False,
                                       planner_decision={'recommended_solvers': [{'solver': 'mip'}],
                                                         'fallback_plan': '使用hierarchical'})
        self.assertFalse(result['success'])
        self.assertNotIn('hierarchical', [call.args[0] for call in factory.call_args_list])


if __name__ == '__main__':
    unittest.main()
