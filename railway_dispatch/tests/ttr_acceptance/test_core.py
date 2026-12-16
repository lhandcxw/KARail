"""Permanent focused regressions for the four requested acceptance conditions."""
import copy
from dataclasses import asdict,replace
import unittest
import time
from unittest.mock import patch

from models.data_loader import get_trains_pydantic,get_stations_pydantic
from models.data_models import Station
from rules.ttr_validator import validate_ttr
from scheduler_comparison.scheduler_interface import SchedulerRegistry
from solver.order_graph import earliest_times
from solver.problem import compile_problem,ProblemError,Schedule
from solver.timetable_diagnostics import diagnose_plan,plan_times
from solver.contract import dwell_lower,section_lower
from tests.ttr_acceptance.fixtures import (NAMES,OBJECTIVES,SEEDS,train,stations,empty,request,following,
    licensed_profile,config,internal,floors,invoke)
from tests.ttr_acceptance.reference import fixed_reference,objective_values,two_train_order_reference

class CoreTests(unittest.TestCase):
    def test_platform_order_checks_nonadjacent_arrivals(self):
        trains = [train('A', [('08:00', '08:10')]), train('B', [('08:01', '08:11')]),
                  train('C', [('08:02', '08:05')])]
        profile = {
            'profile': 'P_ORDER',
            'station_overtake_permissions': {
                'S0': {'allowed': True, 'provenance': 'SYNTHETIC_TEST_ONLY', 'non_conflicting_routes': True}},
            'platform_assignments': [
                {'train_id': tid, 'station_code': 'S0', 'platform_id': platform}
                for tid, platform in [('A', '1'), ('B', '2'), ('C', '1')]],
        }
        with self.assertRaisesRegex(ProblemError, '同一站内轨道'):
            compile_problem(trains, stations(1), constraint_profile=profile)
        profile['platform_assignments'][1]['platform_id'] = '1'
        profile['platform_assignments'][2]['platform_id'] = '2'
        spec = compile_problem(trains, stations(1), constraint_profile=profile)
        self.assertEqual(spec.station_departure_orders, (('S0', ('C', 'A', 'B')),))

    def test_metrics_once_after_validation_for_every_adapter(self):
        from scheduler_comparison.metrics import MetricsDefinition

        trains, nodes, injection = following()
        for name in NAMES:
            with self.subTest(solver=name), patch.object(
                MetricsDefinition, 'calculate_metrics', wraps=MetricsDefinition.calculate_metrics
            ) as measure:
                adapter = SchedulerRegistry.create(name, trains, nodes, **config(name))
                result = adapter.solve(injection)
                self.assertTrue(result.success, result.message)
                self.assertTrue(result.metadata['validation_passed'])
                measure.assert_called_once()
                result.optimized_schedule.pop('A')
                measure.reset_mock()
                with patch.object(adapter, '_solve', return_value=result):
                    self.assertFalse(adapter.solve(injection).success)
                measure.assert_not_called()

    def test_exact_section_inversion_and_legal_following(self):
        trains=[train('B',[('08:15','08:15'),('08:30','08:30')]),train('A',[('08:22','08:22'),('08:42','08:42')])]
        spec=compile_problem(trains,stations(2),headway_time=180,constraint_profile={'run_minima':[
            {'train_id':tid,'from_station':'S0','to_station':'S1','minimum_seconds':600} for tid in ('A','B')]})
        legal=plan_times(spec);self.assertTrue(validate_ttr(spec,legal).valid)
        self.assertGreater(legal[('B','S1')][0],legal[('A','S0')][1])
        bad=copy.deepcopy(legal);bad[('B','S1')]=[30900,30900];bad[('A','S1')]=[30720,30720]
        checked=validate_ttr(spec,bad)
        self.assertFalse(checked.valid)
        self.assertIn('SECTION_ORDER_VIOLATION',[r['violation_type'] for r in checked.violations])

    def test_inversion_injected_into_all_eight_public_entries(self):
        trains=[train('B',[('08:15','08:15'),('08:30','08:30')]),train('A',[('08:22','08:22'),('08:42','08:42')])]
        nodes=stations(2)
        for name in NAMES:
            with self.subTest(solver=name):
                adapter=SchedulerRegistry.create(name,trains,nodes,**config(name))
                valid=adapter.solve(empty());self.assertTrue(valid.success,valid.message)
                for tid,rows in valid.optimized_schedule.items():rows[-1]['arrival_time']=rows[-1]['departure_time']='08:35:00' if tid=='B' else '08:32:00'
                with patch.object(adapter,'_solve',return_value=valid):
                    rejected=invoke(name,trains,nodes,empty(),cfg={},adapter=adapter,label='fault_inversion')
                self.assertFalse(rejected.success)
                self.assertIn('SECTION_ORDER_VIOLATION',[v['violation_type'] for v in rejected.metadata['validation_errors']])

    def test_eight_entries_three_objectives_same_hard_profile(self):
        trains,nodes,injection=following();spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        reference=fixed_reference(spec,floors(injection));expected=objective_values(spec,reference)
        fingerprints=set()
        for name in NAMES:
            for objective in OBJECTIVES:
                with self.subTest(solver=name,objective=objective):
                    result=invoke(name,trains,nodes,injection,objective,label='eight_by_three')
                    self.assertTrue(result.success,result.message)
                    checked=validate_ttr(spec,internal(result),floors(injection),result.metadata['resource_orders'])
                    self.assertTrue(checked.valid,checked.violations)
                    self.assertAlmostEqual(checked.objectives[objective],result.metadata['objective_value_seconds'])
                    self.assertGreaterEqual(checked.objectives[objective],expected[objective]-1e-6)
                    if name=='mip':self.assertAlmostEqual(checked.objectives[objective],expected[objective])
                    fingerprints.add(result.metadata['constraint_profile_fingerprint'])
                    phases=result.metadata['timing_breakdown_seconds']
                    self.assertTrue(all(value>=0 for value in phases.values()))
                    self.assertAlmostEqual(sum(phases.values()),result.metadata['pipeline_time_seconds'],places=5)
                    self.assertFalse(result.metadata['strict_real_time_deadline_enforced'])
        self.assertEqual(fingerprints,{spec.fingerprint})

    def test_backend_reference_both_backends_three_objectives(self):
        trains,nodes,injection=following();spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        expected=objective_values(spec,fixed_reference(spec,floors(injection)))
        for backend in ('cbc','highs'):
            for objective in OBJECTIVES:
                cfg=config('mip');cfg['backend']=backend
                with self.subTest(backend=backend,objective=objective):
                    result=invoke('mip',trains,nodes,injection,objective,cfg,label='native_oracle')
                    self.assertTrue(result.success,result.message)
                    self.assertTrue(result.metadata['optimality_proven'])
                    self.assertAlmostEqual(result.metadata['objective_value_seconds'],expected[objective])

    def test_through_trains_are_separated_all_eight(self):
        trains=[train('A',[('08:00','08:00'),('08:10','08:10')]),train('B',[('08:01','08:01'),('08:11','08:11')])]
        nodes=stations(2);spec=compile_problem(trains,nodes,headway_time=180)
        self.assertFalse(validate_ttr(spec,plan_times(spec)).valid)
        for name in NAMES:
            with self.subTest(solver=name):
                result=invoke(name,trains,nodes,empty(),label='through')
                self.assertTrue(result.success,result.message)
                values=internal(result)
                self.assertTrue(validate_ttr(spec,values,{},result.metadata['resource_orders']).valid)
                self.assertTrue(all(a==d for a,d in values.values()))

    def test_declared_resources_and_missing_middle_node(self):
        trains=[train('A',[('08:00','08:00'),('08:10','08:10')]),train('B',[('08:00','08:00'),('08:10','08:10')])]
        nodes=stations(2);profile={'train_resources':{tid:{'S0->S1':'SYNTHETIC_TRACK:'+tid} for tid in ('A','B')},'provenance':'SYNTHETIC_ONLY'}
        for name in NAMES:
            cfg=config(name);cfg['constraint_profile']=profile
            good=invoke(name,trains,nodes,empty(),cfg=cfg,label='distinct_tracks')
            self.assertTrue(good.success,good.message);self.assertEqual(good.metadata['objective_value_seconds'],0)
            missing=[train('A',[('08:00','08:00'),('08:20','08:20')],codes=['S0','S2'])]
            bad=invoke(name,missing,stations(),empty(),label='missing_physical_node')
            self.assertFalse(bad.success);self.assertEqual(bad.metadata['status'],'NEED_MORE_DATA')

    def test_licensed_order_oracle_and_honest_unsupported(self):
        trains,nodes,injection=following();profile=licensed_profile()
        spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60,constraint_profile=profile)
        candidates=two_train_order_reference(spec,floors(injection));self.assertEqual(len(candidates),2)
        for name in NAMES:
            for objective in OBJECTIVES:
                cfg=config(name);cfg['constraint_profile']=profile
                with self.subTest(solver=name,objective=objective):
                    result=invoke(name,trains,nodes,injection,objective,cfg=cfg,label='licensed_order')
                    if name in ('fcfs','mip','hierarchical'):
                        self.assertFalse(result.success);self.assertEqual(result.metadata['status'],'UNSUPPORTED')
                    else:
                        self.assertTrue(result.success,result.message)
                        checked=validate_ttr(spec,internal(result),floors(injection),result.metadata['resource_orders'])
                        self.assertTrue(checked.valid,checked.violations)
                        self.assertGreaterEqual(result.metadata['objective_value_seconds'],min(row[2][objective] for row in candidates))
                        self.assertFalse(result.metadata['optimality_proven'])
                        self.assertEqual(result.metadata['search_space_group'],'LICENSED_LOCAL_ORDER_HEURISTIC')
        orders,times,_=min(candidates,key=lambda row:row[2]['min_total_delay'])
        self.assertTrue(validate_ttr(spec,times,floors(injection),orders).valid)
        forbidden=replace(spec,permitted_stations=())
        self.assertFalse(validate_ttr(forbidden,times,floors(injection),orders).valid)

    def test_independent_validator_does_not_use_production_graph(self):
        trains,nodes,injection=following();spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        times=fixed_reference(spec,floors(injection))
        with patch('solver.order_graph.constraint_edges',side_effect=AssertionError('shared checker')):
            self.assertTrue(validate_ttr(spec,times,floors(injection),spec.orders()).valid)

    def test_one_second_mutations_coverage_and_finite_clocks(self):
        trains,nodes,injection=following();spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        legal=fixed_reference(spec,floors(injection))
        cases=[]
        running=copy.deepcopy(legal);running[('A','S1')][0]=running[('A','S0')][1]+spec.run_map()[('A','S0','S1')].minimum-1;cases.append((running,'RUNNING_TIME'))
        dwell=copy.deepcopy(legal);dwell[('A','S0')][1]=dwell[('A','S0')][0]+59;cases.append((dwell,'DWELL_TIME'))
        nan=copy.deepcopy(legal);nan[('A','S0')][0]=float('nan');cases.append((nan,'INVALID_TIME'))
        missing=copy.deepcopy(legal);del missing[('B','S2')];cases.append((missing,'EVENT_COVERAGE'))
        for times,kind in cases:
            checked=validate_ttr(spec,times,floors(injection),spec.orders())
            self.assertFalse(checked.valid);self.assertIn(kind,[v['violation_type'] for v in checked.violations])

    def test_validator_exception_and_partial_output_fail_closed(self):
        trains,nodes,injection=following()
        for name in NAMES:
            adapter=SchedulerRegistry.create(name,trains,nodes,**config(name))
            valid=adapter.solve(injection);self.assertTrue(valid.success,valid.message)
            bad=copy.deepcopy(valid);bad.optimized_schedule['A'].pop()
            with patch.object(adapter,'_solve',return_value=bad):
                result=invoke(name,trains,nodes,injection,adapter=adapter,cfg={},label='partial_output')
            self.assertFalse(result.success)
            with patch.object(adapter,'_solve',return_value=valid),patch('rules.ttr_validator.validate_ttr',side_effect=RuntimeError('validator_fault')):
                result=invoke(name,trains,nodes,injection,adapter=adapter,cfg={},label='validator_fault')
            self.assertFalse(result.success)

    def test_budget_invalid_config_and_cancellation_all_eight(self):
        trains,nodes,injection=following()
        for name in NAMES:
            for extra,status in (({'unknown_setting':1},None),({'time_limit':float('nan')},None),
                                 ({'cancel_event':True},'CANCELLED'),({'time_limit':1e-9},'NO_SOLUTION_FOUND')):
                cfg=config(name);cfg.update(extra)
                with self.subTest(solver=name,config=extra):
                    result=invoke(name,trains,nodes,injection,cfg=cfg,label='runtime_and_config')
                    self.assertFalse(result.success)
                    if status:self.assertEqual(result.metadata['status'],status)

    def test_native_constructor_time_is_in_public_budget(self):
        from solver.fcfs_scheduler import FCFSScheduler
        original=FCFSScheduler.__init__
        def delayed(instance,*args,**kwargs):
            time.sleep(.025)
            original(instance,*args,**kwargs)
        trains,nodes,injection=following()
        cfg=config('fcfs',budget=.01)
        with patch.object(FCFSScheduler,'__init__',delayed):
            result=invoke('fcfs',trains,nodes,injection,cfg=cfg,label='constructor_budget')
        self.assertFalse(result.success)
        self.assertEqual(result.metadata['status'],'NO_SOLUTION_FOUND')

    def test_fixed_seed_and_adapter_A_B_A_state_isolation(self):
        trains,nodes,injection=following()
        for name in ('ils','alns','ga','pso'):
            for seed in SEEDS:
                first=invoke(name,trains,nodes,injection,cfg=config(name,seed),label='seed_first')
                second=invoke(name,trains,nodes,injection,cfg=config(name,seed),label='seed_repeat')
                self.assertTrue(first.success,first.message);self.assertEqual(first.optimized_schedule,second.optimized_schedule)
            adapter=SchedulerRegistry.create(name,trains,nodes,**config(name))
            first=invoke(name,trains,nodes,injection,cfg={},adapter=adapter,label='A_first')
            invoke(name,trains,nodes,empty(),cfg={},adapter=adapter,label='B_empty')
            last=invoke(name,trains,nodes,injection,cfg={},adapter=adapter,label='A_repeat')
            self.assertEqual(first.optimized_schedule,last.optimized_schedule)

    def test_small_property_reference_and_24_hour_translation(self):
        trains,nodes,_=following();spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        for value in (0,1,179,180,601,1200):
            offsets={('A','S2'):value}
            actual=earliest_times(spec,offsets,spec.orders());reference=fixed_reference(spec,offsets)
            self.assertEqual(actual,reference)
            self.assertTrue(validate_ttr(spec,actual,offsets,spec.orders()).valid)
        shifted=replace(spec,events=tuple(replace(e,arrival=e.arrival+86400,departure=e.departure+86400) for e in spec.events))
        original=fixed_reference(spec,{});later=fixed_reference(shifted,{})
        self.assertEqual(objective_values(spec,original),objective_values(shifted,later))

    def test_redundancy_parameter_semantics(self):
        # These configured fractions recover the time margin, rather than
        # multiplying the entire original duration directly.
        self.assertEqual(section_lower(600,.85),549)
        self.assertEqual(dwell_lower(120,60,.8),72)

    def test_actual_recorded_routes_and_original_plan_diagnosis(self):
        trains,nodes=get_trains_pydantic(),get_stations_pydantic()
        spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
        indices={s:i for i,s in enumerate(spec.topology)}
        self.assertEqual(len(trains),147);self.assertEqual(len(spec.events),1485)
        self.assertTrue(all(indices[r.destination]==indices[r.origin]+1 for r in spec.runs))
        # This verifies declared contiguous research spans, not unknown full routes.
        result=diagnose_plan(spec)
        self.assertFalse(result['original_plan_validation']['valid'])
        self.assertEqual(len(result['planned_station_relative_order_changes']),95)
        self.assertEqual(result['original_violation_counts']['DEPARTURE_HEADWAY'],25)
        self.assertEqual(result['current_profile_closures']['shared_minima']['objectives']['min_total_delay'],287651)
        self.assertFalse(result['formal_performance_claims_allowed'])
        rows=[r for r in result['counterfactuals'] if r['station_order_policy']=='planned_segment_queues' and r['departure_arrival_headway_seconds']==0 and not r['fixed_macro_platforms']]
        self.assertTrue(all(r['status']=='VALID_MACRO_MODEL' and r['objectives']['min_total_delay']==0 and r['diagnostic_only'] for r in rows))

if __name__=='__main__':unittest.main(verbosity=2)
