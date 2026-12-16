"""Run the three scoped M0-A examples. No data/config changes or result files.

Windows: .tools/mcp-env/Scripts/python.exe -B railway_dispatch/scripts/m0a_demo.py
Use --small-only to run the vertical slice before the real-data demonstration.
"""
import json
import sys
import unittest
from dataclasses import asdict, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from models.data_loader import get_trains_pydantic, get_stations_pydantic
from models.data_models import Train, Station, DelayInjection
from rules.ttr_validator import validate_ttr
from solver.base import BaseSolver
from solver.contract import time_seconds
from solver.m0a import compile_m0a, solve_m0a
from solver.order_graph import constraint_edges, FixedOrderInfeasible
from solver.problem import ProblemSpec, ProblemError, compile_problem


def emit(case, **values):
    print(json.dumps({'case': case, **values}, ensure_ascii=False), flush=True)


def make_train(tid, clocks):
    return Train.model_validate({'train_id': tid, 'schedule': {'stops': [
        {'station_code': f'S{k}', 'station_name': f'S{k}',
         'arrival_time': a, 'departure_time': d,
         'is_stopped': a != d, 'stop_duration': time_seconds(d)-time_seconds(a)}
        for k, (a, d) in enumerate(clocks)]}})


def plan(spec):
    return {e.key: [e.arrival, e.departure] for e in spec.events}


class M0ADemo(unittest.TestCase):
    def check_result(self, spec, schedule, floors=None):
        checked = validate_ttr(spec, schedule, floors or {}, schedule.orders)
        self.assertTrue(checked.valid, checked.violations[:5])
        self.assertEqual(schedule.orders, spec.orders())
        self.assertTrue(all(e.platform is None for e in spec.events))
        self.assertEqual(spec.platform_orders, ())
        self.assertEqual(spec.permitted_stations, ())
        return checked

    def test_01_two_train_slice(self):
        nodes = [Station(station_code=f'S{k}', station_name=f'S{k}', track_count=2)
                 for k in range(2)]
        trains = [make_train('A', [('08:00', '08:00'), ('08:10', '08:10')]),
                  make_train('B', [('08:03', '08:03'), ('08:13', '08:13')])]
        spec = compile_m0a(trains, nodes)
        schedule = solve_m0a(spec)
        checked = self.check_result(spec, schedule)
        self.assertEqual(checked.objectives['min_total_delay'], 0)
        self.assertEqual(schedule, plan(spec))
        # Snapshot shape is unchanged; new opt-in policy survives round-tripping.
        restored = ProblemSpec.from_dict(json.loads(json.dumps(asdict(spec))))
        self.assertEqual(restored, spec)
        legacy = compile_problem(trains, nodes)
        self.assertEqual(ProblemSpec.from_dict(json.loads(json.dumps(asdict(legacy)))), legacy)
        self.assertEqual(legacy.model_policy, 'LEGACY')
        self.assertTrue(all(e.platform is not None for e in legacy.events))
        self.assertEqual(legacy.departure_headway, legacy.arrival_headway)
        # A positive-duration stop of one minute remains compatible with its plan.
        short_stop = make_train('C', [('08:00', '08:01'), ('08:11', '08:11')])
        short_spec = compile_m0a([short_stop], nodes)
        self.assertLessEqual(short_spec.event_map()[('C', 'S0')].dwell, 60)
        self.check_result(short_spec, solve_m0a(short_spec))
        # Fixed-order changes are rejected in graph generation and validation.
        changed = {r: list(reversed(ids)) for r, ids in spec.orders().items()}
        with self.assertRaises(ProblemError):
            constraint_edges(spec, changed)
        self.assertFalse(validate_ttr(spec, schedule, {}, changed).valid)
        with self.assertRaises(ProblemError):
            compile_m0a(trains, nodes, constraint_profile={'profile': 'P_ORDER'})
        # Frozen observed times are not shifted to hide an injected conflict.
        frozen = replace(spec, frozen_events=(('A', 'S1', 0, time_seconds('08:10')),))
        with self.assertRaises(FixedOrderInfeasible):
            solve_m0a(frozen, {('A', 'S0'): 300})
        # A nonadjacent special pair must remain active in the shared graph.
        third = make_train('C', [('08:06', '08:06'), ('08:16', '08:16')])
        pair_spec = compile_m0a(trains+[third], nodes, constraint_profile={'pair_headways': [
            {'resource_id': 'S0->S1:FORWARD', 'first_train': 'A', 'second_train': 'C',
             'departure_seconds': 600, 'arrival_seconds': 600}]})
        paired = solve_m0a(pair_spec)
        self.check_result(pair_spec, paired)
        self.assertGreaterEqual(paired[('C', 'S0')][1]-paired[('A', 'S0')][1], 600)
        self.assertFalse(validate_ttr(pair_spec, plan(pair_spec)).valid)
        emit('two_train_zero', status='PASS', objectives=checked.objectives,
             snapshot_roundtrip=True, legacy_default_preserved=True,
             fixed_order_mutation_rejected=True, frozen_conflict_rejected=True,
             nonadjacent_pair_headway_checked=True)

    def test_02_recorded_transition(self):
        nodes = [s for s in get_stations_pydantic() if s.station_code in ('DJK', 'ZBD', 'GBD')]
        trains = []
        for train in get_trains_pydantic():
            if train.train_id in ('G83', 'G4611'):
                trains.append(train.model_copy(update={'schedule': train.schedule.model_copy(update={
                    'stops': [s for s in train.schedule.stops if s.station_code in ('DJK', 'ZBD', 'GBD')]
                })}))
        spec = compile_m0a(trains, nodes)
        self.assertEqual(spec.orders()['DJK->ZBD:FORWARD'], ['G4611', 'G83'])
        self.assertEqual(spec.orders()['ZBD->GBD:FORWARD'], ['G83', 'G4611'])
        self.assertEqual(len(spec.planned_transitions()), 1)
        schedule = solve_m0a(spec)
        checked = self.check_result(spec, schedule)
        self.assertEqual(checked.objectives['min_total_delay'], 0)
        # Exercise the existing shared solver initialization without changing it.
        engine = BaseSolver(trains, nodes, problem_spec=spec)
        request = DelayInjection(scenario_type='sudden_failure', scenario_id='m0a-zero',
                                 injected_delays=[], affected_trains=[])
        existing, _, _ = engine.build_initial_schedule(request, allow_compression=True)
        self.assertEqual(existing, schedule)
        self.assertEqual(existing.orders, spec.orders())
        emit('G83_G4611', status='PASS', objectives=checked.objectives,
             orders=spec.orders(), planned_transitions=spec.planned_transitions(),
             common_solver_initialization=True)

    def test_03_real_baseline_and_one_delay(self):
        trains, nodes = get_trains_pydantic(), get_stations_pydantic()
        spec = compile_m0a(trains, nodes)
        self.assertEqual((len(trains), len(nodes), len(spec.events), len(spec.runs), len(spec.fixed_orders)),
                         (147, 13, 1485, 1338, 12))
        # Independent raw-input construction of Q0: not spec.orders() as oracle.
        raw = {t.train_id: {s.station_code: s for s in t.schedule.stops} for t in trains}
        expected = {}
        for a, b in zip(nodes, nodes[1:]):
            ids = [tid for tid, stops in raw.items() if a.station_code in stops and b.station_code in stops]
            expected[f'{a.station_code}->{b.station_code}:FORWARD'] = sorted(ids, key=lambda tid: (
                time_seconds(raw[tid][a.station_code].departure_time), tid))
        self.assertEqual(spec.orders(), expected)
        baseline = validate_ttr(spec, plan(spec), {}, expected)
        emit('147_raw_baseline', status='PASS' if baseline.valid else 'PARTIAL',
             objectives=baseline.objectives, violations=baseline.violations[:5],
             headways=[spec.departure_headway, spec.arrival_headway],
             planned_transitions=len(spec.planned_transitions()))
        if not baseline.valid:
            self.fail('原图与显式研究时距不相容；不自动修改参数或输入')
        zero = solve_m0a(spec)
        self.assertEqual(self.check_result(spec, zero).objectives['min_total_delay'], 0)
        self.assertEqual(zero, plan(spec))
        # G83 at ZBD has both a recorded incoming and an outgoing activity.
        floors = {('G83', 'ZBD'): 300}
        delayed = solve_m0a(spec, floors)
        checked = self.check_result(spec, delayed, floors)
        self.assertEqual(delayed.orders, expected)
        # Recompute objective from raw departure times, independently of validator.
        total = sum(delayed[(tid, code)][1]-time_seconds(stop.departure_time)
                    for tid, stops in raw.items() for code, stop in stops.items())
        self.assertEqual(total, checked.objectives['min_total_delay'])
        changes = [{'train': e.train, 'station': e.station,
                    'before': [e.arrival, e.departure], 'after': delayed[e.key],
                    'departure_delay': delayed[e.key][1]-e.departure}
                   for e in spec.events if delayed[e.key] != [e.arrival, e.departure]]
        focus = [r for r in changes if r['station'] in ('DJK', 'ZBD', 'GBD', 'XSD')]
        emit('147_single_300s', status='PASS', injection={'train': 'G83', 'station': 'ZBD', 'seconds': 300},
             objectives=checked.objectives, changed_events=len(changes),
             delayed_departure_events=sum(r['departure_delay'] > 0 for r in changes),
             affected_trains=len({r['train'] for r in changes}),
             changed_resource_queues=0, main_changes=focus[:14])


if __name__ == '__main__':
    small = '--small-only' in sys.argv
    names = ['test_01_two_train_slice', 'test_02_recorded_transition']
    if not small:
        names.append('test_03_real_baseline_and_one_delay')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(M0ADemo(n) for n in names))
    sys.exit(0 if result.wasSuccessful() else 1)
