"""Actual operating data, SQLite, LangGraph and FCFS sequential workspace checks."""
import argparse
import json
from pathlib import Path
import time

from harness.task_store import TaskStore, TaskConflict
from models.data_loader import get_trains_pydantic, get_stations_pydantic
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from solver.contract import time_seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    trains, stations = get_trains_pydantic(), get_stations_pydantic()
    store = TaskStore(args.output/'tasks.sqlite3')
    workspace = EffectiveWorkspace(store,args.output,trains,stations)
    original = workspace.initialize()
    form = {'train_id':trains[0].train_id,'station_code':trains[0].schedule.stops[0].station_code,
            'delay_minutes':5,'time':trains[0].schedule.stops[0].arrival_time,'solver':'fcfs'}
    first = workspace.submit_rolling('actual-validation',form,request_key='first')
    candidate = workspace.candidate(first)
    checks = {'actual_first_candidate':first['state']=='awaiting_confirmation',
              'candidate_not_implicitly_committed':workspace.read()['version']==original['version']}
    try:
        workspace.reset('actual-validation',expected_version=original['version'],command_key='blocked-reset')
        checks['active_task_blocks_reset'] = False
    except TaskConflict:
        checks['active_task_blocks_reset'] = True
    version1 = workspace.confirm('actual-validation',first['id'],expected_revision=first['revision'],
        candidate_sha256=first['summary']['candidate_sha256'],command_key='confirm-first')
    same = workspace.confirm('actual-validation',first['id'],expected_revision=first['revision'],
        candidate_sha256=first['summary']['candidate_sha256'],command_key='confirm-first')
    checks['confirmation_idempotent'] = version1['version']==same['version']
    checks['task_completed_on_commit'] = store.read('actual-validation',first['id'])['state']=='completed'
    reopened = EffectiveWorkspace(TaskStore(store.path),args.output,trains,stations)
    checks['effective_state_survives_reopen'] = reopened.initialize()['payload']==version1['payload']
    rows = version1['payload']['last_optimized_schedule'][form['train_id']]
    next_stop = rows[1]
    form2 = dict(form,station_code=next_stop['station_code'],time=next_stop['arrival_time'],delay_minutes=2)
    second = reopened.submit_rolling('actual-validation',form2,request_key='second')
    checks['actual_second_candidate'] = second['state']=='awaiting_confirmation'
    candidate2 = reopened.candidate(second)
    context = candidate2['network_snapshot'].operating_context
    checks['second_uses_confirmed_version'] = (second['workspace_version']==version1['version']
        and context['workspace_version']==version1['version']
        and context['schedule']==version1['payload']['last_optimized_schedule'])
    metadata = candidate2['l3_result']['skill_execution_result']['solver_metadata']
    times = {(tid,row['station_code']):(time_seconds(row['arrival_time']),time_seconds(row['departure_time']))
             for tid,stops in candidate2['l3_result']['skill_execution_result']['optimized_schedule'].items() for row in stops}
    checks['frozen_events_retained'] = all(times[(tid,sc)][side]==value
        for tid,sc,side,value in metadata['problem_spec_snapshot']['frozen_events'])
    base_times = {(t.train_id,s.station_code):(time_seconds(s.arrival_time),time_seconds(s.departure_time))
                  for t in trains for s in t.schedule.stops}
    checks['original_constraint_clocks_retained'] = all(
        base_times[(e['train'],e['station'])]==(e['arrival'],e['departure'])
        for e in metadata['problem_spec_snapshot']['events'])
    from solver.problem import ProblemSpec
    actual_spec=ProblemSpec.from_dict(metadata['problem_spec_snapshot'])
    baseline_spec=reopened.scheduler().problem_spec
    checks['physical_bounds_and_resource_orders_retained']=(actual_spec.runs==baseline_spec.runs
        and [(e.key,e.dwell) for e in actual_spec.events]==[(e.key,e.dwell) for e in baseline_spec.events]
        and actual_spec.fixed_orders==baseline_spec.fixed_orders)
    target=times[(form['train_id'],next_stop['station_code'])]
    checks['second_disruption_added_to_current_clocks']=all(
        target[side]>=time_seconds(next_stop[key])+120
        for side,key in ((0,'arrival_time'),(1,'departure_time')))
    version2 = reopened.confirm('actual-validation',second['id'],expected_revision=second['revision'],
        candidate_sha256=second['summary']['candidate_sha256'],command_key='confirm-second')
    checks['second_commit_advances_stage'] = version2['payload']['stage']==2
    reset = reopened.reset('actual-validation',expected_version=version2['version'],command_key='reset')
    checks['reset_new_version_exact_baseline'] = (reset['version']!=version2['version']
        and reset['payload']==original['payload'] and reopened.read(version2['version'])['payload']==version2['payload'])
    third = reopened.submit_rolling('actual-validation',form,request_key='after-reset')
    checks['after_reset_claims_new_baseline_version'] = third['workspace_version']==reset['version']
    checks['after_reset_actual_solve'] = third['state']=='awaiting_confirmation'
    report = {'passed':all(checks.values()),'checks':checks,'seconds':time.perf_counter()-started,
        'kind':'actual_operating_sequential_workspace', 'actual_models_called':False,
        'actual_solver':'fcfs','versions':[original['version'],version1['version'],version2['version'],reset['version']],
        'tasks':[first['id'],second['id'],third['id']], 'second_scope':candidate2['l3_result'].get('snapshot_scope'),
        'first_policy':candidate['l4_result']['policy_decision'],'second_policy':candidate2['l4_result']['policy_decision'],
        'production_timetable_committed':False}
    (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
