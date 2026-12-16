"""Clock, reference and population contracts shared by adapters and HTTP."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from scheduler_comparison import timetable_metrics
from scheduler_comparison.metrics import MetricsDefinition


class TimetableMetricTests(TestCase):
    def setUp(self):
        self.plan = {
            'A': [{'station_code': 'X', 'delay_seconds': 120}, {'station_code': 'Y', 'delay_seconds': 60}],
            'B': [{'station_code': 'X', 'delay_seconds': 60}],
            'C': [{'station_code': 'Y', 'delay_seconds': 0}],
        }
        self.actual = deepcopy(self.plan)
        self.actual['A'][0]['delay_seconds'] = 90
        self.actual['B'][0]['delay_seconds'] = 30

    def test_fixed_order_breakdown_matches_independent_fcfs_runs(self):
        from railway_agent.workflow.l4_grounding import quality_reference, validate_input
        from tests.ttr_acceptance.fixtures import empty, following, invoke, request

        trains, stations, _ = following()
        injection = request(station="S0", seconds=420)
        base = invoke("fcfs", trains, stations, empty())
        propagated = invoke("fcfs", trains, stations, injection)
        candidate = invoke("mip", trains, stations, injection)
        for result in (base, propagated, candidate):
            self.assertTrue(result.success)
        schedule, metadata = candidate.optimized_schedule, candidate.metadata
        validation = validate_input(schedule, metadata=metadata)
        ref = quality_reference(schedule, metadata, validation)
        parts = ref["total_delay_breakdown"]
        self.assertEqual(parts["base_seconds"], base.metrics.total_delay_seconds)
        self.assertEqual(parts["injection_increment_seconds"],
                         propagated.metrics.total_delay_seconds - base.metrics.total_delay_seconds)
        self.assertEqual(parts["improvement_seconds"],
                         propagated.metrics.total_delay_seconds - candidate.metrics.total_delay_seconds)
        self.assertEqual(parts["candidate_seconds"], candidate.metrics.total_delay_seconds)
        self.assertGreater(parts["improvement_seconds"], 0)
        from railway_agent.workflow.l4_grounding import quality_reference_note
        self.assertIn(f"减少{parts['improvement_seconds']}秒", quality_reference_note(ref))
        with patch("solver.timetable_diagnostics.total_delay_breakdown", side_effect=RuntimeError("fixture")):
            failed = quality_reference(schedule, metadata, validation)
            self.assertTrue(failed["is_valid"])
            self.assertEqual(failed["total_delay_breakdown"]["status"], "unavailable")
        with patch("solver.timetable_diagnostics.total_delay_breakdown", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                quality_reference(schedule, metadata, validation)
        missing = dict(metadata)
        missing.pop("injection_floors")
        legacy = quality_reference(schedule, missing, validation)
        self.assertTrue(legacy["is_valid"])
        self.assertEqual(legacy["total_delay_breakdown"]["status"], "unavailable")
        self.assertEqual(legacy["additional_max_delay_minutes"], ref["additional_max_delay_minutes"])

    def test_invalid_injection_records_cannot_pass_validation(self):
        from railway_agent.workflow.l4_grounding import validate_input
        from tests.ttr_acceptance.fixtures import following, invoke, request

        trains, stations, _ = following()
        result = invoke("fcfs", trains, stations, request(station="S0", seconds=420))
        row = result.metadata["injection_floors"][0]
        for records in ([dict(row, seconds=99999), row], [dict(row, station_code="UNKNOWN")],
                        [dict(row, seconds=-1)], [dict(row, seconds=True)], [dict(row, seconds=0.5)],
                        {}, None):
            with self.subTest(records=records):
                metadata = dict(result.metadata, injection_floors=records)
                checked = validate_input(result.optimized_schedule, metadata=metadata)
                self.assertFalse(checked["is_valid"])
                self.assertEqual(checked["status"], "unavailable")

    def test_reference_reuse_is_scoped_and_recomputes_each_candidate(self):
        from threading import Event
        from railway_agent.request_budget import request_scope
        from railway_agent.workflow.l4_grounding import quality_reference, validate_input
        from solver import timetable_diagnostics as diagnostics
        from tests.ttr_acceptance.fixtures import following, invoke, request

        trains, stations, _ = following()
        injection = request(station="S0", seconds=420)
        fcfs, mip = [invoke(name, trains, stations, injection) for name in ("fcfs", "mip")]
        changed = invoke("fcfs", trains, stations, request(station="S0", seconds=421))

        def evaluate(result):
            schedule = result.optimized_schedule
            validation = validate_input(schedule, metadata=result.metadata)
            return quality_reference(schedule, result.metadata, validation)

        expected = evaluate(mip)
        cancel = Event()
        with patch.object(diagnostics, "validated_closure", wraps=diagnostics.validated_closure) as solve:
            with request_scope(60, cancel):
                first = evaluate(fcfs)
                self.assertEqual(first["total_delay_breakdown"]["improvement_seconds"], 0)
                first["total_delay_breakdown"]["base_seconds"] = -1
                self.assertEqual(evaluate(mip), expected)
                self.assertEqual(solve.call_count, 3)
                with request_scope(60):
                    self.assertEqual(evaluate(mip), expected)
                    self.assertEqual(solve.call_count, 6)
                floors = mip.metadata["injection_floors"]
                validation = validate_input(mip.optimized_schedule, metadata=mip.metadata)
                for invalid in (tuple(floors), object(), floors + floors):
                    with patch.dict(mip.metadata, injection_floors=invalid):
                        result = quality_reference(mip.optimized_schedule, mip.metadata, validation)
                        self.assertEqual(result["status"], "checked")
                        self.assertEqual(result["total_delay_breakdown"]["status"], "unavailable")
                solve.reset_mock()
                self.assertEqual(evaluate(mip), expected)
                solve.assert_not_called()
                self.assertNotEqual(evaluate(changed)["total_delay_breakdown"], expected["total_delay_breakdown"])
                self.assertEqual(solve.call_count, 3)
                cancel.set()
                with self.assertRaises(TimeoutError):
                    evaluate(changed)
            solve.reset_mock()
            with request_scope(60):
                self.assertEqual(evaluate(mip), expected)
                self.assertEqual(solve.call_count, 3)

    def test_one_validated_summary_per_http_payload(self):
        with patch.object(timetable_metrics, 'summarize_schedule',
                          wraps=timetable_metrics.summarize_schedule) as summarize:
            payload = timetable_metrics.metric_payload(self.plan, self.actual)
        self.assertEqual(summarize.call_count, 1)
        self.assertEqual(payload['dispatcher_metrics'], timetable_metrics.dispatcher_metrics(self.plan, self.actual))
        self.assertFalse(payload['operational_metrics']['arrival_available'])

    def test_explicit_broken_reference_cannot_become_counter_only_input(self):
        for invalid in (None, [None, None]):
            with self.subTest(reference=invalid):
                plan = dict(self.plan, A=invalid)
                self.assertFalse(timetable_metrics.dispatcher_metrics(plan, self.actual)['available'])
                with self.assertRaises(ValueError):
                    timetable_metrics.metric_payload(plan, self.actual)
        self.assertTrue(timetable_metrics.dispatcher_metrics(None, self.actual)['available'])

    def test_metrics_distinguish_affected_and_full_populations(self):
        original = deepcopy(self.actual)
        metrics = MetricsDefinition.calculate_metrics(self.actual, self.plan)
        self.assertEqual(self.actual, original)
        self.assertEqual(metrics.total_delay_seconds, 180)
        self.assertEqual(metrics.avg_delay_seconds, 90)
        self.assertEqual(metrics.fixed_population_avg_max_delay_seconds, 40)
        self.assertEqual(metrics.median_delay_seconds, 60)
        self.assertEqual(metrics.delay_variance, 1400)
        self.assertEqual(metrics.recovery_rate, 0.25)
        self.assertEqual(metrics.delay_by_station['X']['delays'], [90, 30])
        self.assertEqual(metrics.delay_by_train['C']['count'], 0)
        self.assertEqual(metrics.propagation_depth, 2)
        self.assertEqual(metrics.propagation_breadth, 2)

    def test_legacy_fractional_counters_keep_flat_sum_order(self):
        values = [0.1, 0.1, 0.7, 0.1]
        rows = {tid: [dict(station_code=str(i), delay_seconds=delay) for i, delay in enumerate(delays)]
                for tid, delays in [('A', values[:2]), ('B', values[2:])]}
        result = MetricsDefinition.calculate_metrics(rows)
        self.assertEqual(result.total_delay_seconds, int(sum(values)))
        self.assertEqual(result.avg_delay_seconds, sum(values) / 2)
