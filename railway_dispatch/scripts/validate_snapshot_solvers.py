"""Run actual L3 solvers against one operating snapshot; no model substitutes."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import time

from models.preprocess_models import CanonicalDispatchRequest
from models.workflow_models import AccidentCard
from railway_agent.snapshot_builder import SnapshotBuilder
from railway_agent.snapshot_scope import prepare_snapshot_scope
from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
from railway_agent.request_budget import request_scope
from rules.ttr_validator import validate_ttr
from scheduler_comparison.scheduler_interface import SchedulerRegistry
from solver.base import BaseSolver
from solver.contract import time_seconds
from solver.problem import Schedule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-state', type=Path, required=True,
                        help='Recorded real L1/canonical request; incident remains a labeled test scenario')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=3600)
    solvers = SchedulerRegistry.list_available()
    parser.add_argument('--solver', action='append', choices=solvers,
                        help='Validate the selected solver over all three objectives; repeat to select several')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    state = json.loads(args.input_state.read_text(encoding='utf-8'))
    card = AccidentCard.model_validate(state['outputs']['L1']['payload']['accident_card'])
    canonical = CanonicalDispatchRequest.model_validate(state['outputs']['snapshot']['payload']['canonical_request'])
    snapshot = SnapshotBuilder.build(canonical)
    scheduler = Layer3Scheduler()
    injection = scheduler._build_delay_injection(card, {})
    report = {'passed': False, 'kind': 'actual_solver_snapshot_matrix', 'input_state': str(args.input_state),
              'test_incident': True, 'model_generation': False, 'seconds_budget': args.seconds, 'cases': []}

    def save():
        (args.output / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    with request_scope(args.seconds):
        scope = prepare_snapshot_scope(snapshot, injection, 'min_total_delay')
        report['snapshot_scope'] = scope.evidence
        (args.output / 'snapshot.json').write_text(snapshot.model_dump_json(indent=2), encoding='utf-8')
        (args.output / 'common_problem.json').write_text(json.dumps(asdict(scope.problem_spec), ensure_ascii=False,
                                                                  indent=2), encoding='utf-8')
        checker = BaseSolver(scope.trains, scope.stations, problem_spec=scope.problem_spec)
        checker.build_initial_schedule(injection, allow_compression=True)
        for name in dict.fromkeys(args.solver or solvers):
            for objective in ('min_total_delay', 'min_max_delay', 'min_avg_delay'):
                started = time.perf_counter()
                result = scheduler.execute(accident_card=card, network_snapshot=snapshot,
                                           trains=scope.trains, stations=scope.stations, enable_rag=False,
                                           planner_decision={'recommended_solvers': [{'solver': name}],
                                                             'optimization_objective': objective})
                response = result.get('solver_response') or {}
                candidates = (response.get('comparison_results') or {}).get('all_results', [])
                target = next((candidate for candidate in candidates if candidate['scheduler'] == name), None)
                outcome = {'solver': name, 'objective': objective, 'seconds': time.perf_counter() - started,
                           'passed': False, 'target_success': bool(target and target.get('success'))}
                if target and target.get('success'):
                    metadata = target['solver_metadata']
                    times = {(tid, row['station_code']): [time_seconds(row['arrival_time']), time_seconds(row['departure_time'])]
                             for tid, rows in target['optimized_schedule'].items() for row in rows}
                    checked = validate_ttr(scope.problem_spec, Schedule(times, metadata['resource_orders']),
                                           checker._initial_delays, metadata['resource_orders'])
                    mismatches = sum(times[(tid, station)][side] != value
                                     for tid, station, side, value in scope.problem_spec.frozen_events)
                    outcome.update(independent_valid=checked.valid, violations=checked.violations,
                                   frozen_event_mismatch_count=mismatches,
                                   fingerprint_matches=metadata['constraint_profile_fingerprint'] == scope.problem_spec.fingerprint,
                                   selected_stations=metadata.get('selected_stations'))
                    outcome['passed'] = checked.valid and mismatches == 0 and outcome['fingerprint_matches']
                else:
                    outcome['error'] = target.get('error') if target else result
                (args.output / f'{name}_{objective}.json').write_text(json.dumps(result, ensure_ascii=False,
                                                                               indent=2), encoding='utf-8')
                report['cases'].append(outcome)
                print(json.dumps(outcome, ensure_ascii=False), flush=True)
                save()
    report['passed'] = bool(report['cases']) and all(case['passed'] for case in report['cases'])
    save()
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
