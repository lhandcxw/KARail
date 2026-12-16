"""Sequential FCFS, frozen events and snapshot recovery on explicit test data."""
from copy import deepcopy
import unittest

from solver.rolling_horizon import RollingHorizonScheduler, ScheduleState
from tests.ttr_acceptance.fixtures import config, empty, following, request


class RollingTests(unittest.TestCase):
    def setUp(self):
        self.trains, self.stations, injection = following()
        self.scheduler = RollingHorizonScheduler(self.trains, self.stations, **config('fcfs'))
        self.state, result = self.scheduler.handle_disruption(injection, current_time_sec=8 * 3600 + 300)
        self.assertTrue(result.success, result.message)

    def test_resume_keeps_past_clocks_and_original_state(self):
        before = self.state.to_dict()
        restored = ScheduleState.from_dict(before)
        after, result = self.scheduler.handle_disruption(empty(), restored, 8 * 3600 + 16 * 60)
        self.assertTrue(result.success, result.message)
        self.assertEqual(before, restored.to_dict())
        self.assertEqual(after.stage, 2)
        self.assertEqual(after.accumulated_delays, {'A': {'S2': 1200}, 'B': {'S2': 600}})
        self.assertEqual(after.passed_stations, {'A': ['S0', 'S1'], 'B': ['S0', 'S1']})
        for tid, rows in after.last_optimized_schedule.items():
            self.assertEqual(rows[:2], self.state.last_optimized_schedule[tid][:2])
        with self.assertRaises(ValueError):
            self.scheduler.handle_disruption(request('A', 'S0'), after, after.frozen_before_sec)

    def test_invalid_snapshot_never_supplies_frozen_events(self):
        for mutation in ('train', 'count', 'order', 'clock'):
            with self.subTest(mutation=mutation):
                state = deepcopy(self.state)
                schedule = state.last_optimized_schedule
                if mutation == 'train':
                    del schedule['B']
                elif mutation == 'count':
                    schedule['A'].pop()
                elif mutation == 'order':
                    schedule['A'].reverse()
                else:
                    schedule['A'][0]['departure_time'] = '07:59'
                before = state.to_dict()
                with self.assertRaises(ValueError):
                    self.scheduler.handle_disruption(empty(), state, 8 * 3600 + 16 * 60)
                self.assertEqual(state.to_dict(), before)

    def test_legacy_sparse_state_and_explicit_partial_read_overlay(self):
        state = ScheduleState(accumulated_delays={'A': {'S0': 90}})
        baseline = [train.model_dump() for train in self.trains]
        partial = {'A': [{'station_code': 'S1', 'arrival_time': '08:13', 'departure_time': '08:14'}]}
        rows = state.reconstruct_full_timetable(baseline, partial)
        self.assertEqual(rows['A'][0]['current_arrival'], '08:01:30')
        self.assertEqual(rows['A'][1]['current_departure'], '08:14:00')
        self.assertEqual(rows['B'][0]['current_arrival'], '08:03:00')
