"""Permanent diagnosis entry; emits complete current evidence, not old audit data."""
import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from solver.problem import compile_problem
from solver.timetable_diagnostics import diagnose_plan,compare_running_parameters,baseline_compatibility
from config import DispatchEnvConfig

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    spec=compile_problem(get_trains_pydantic(),get_stations_pydantic(),headway_time=180,min_stop_time=60)
    payload=diagnose_plan(spec)
    payload['effective_parameters']={'headway_seconds':180,'min_stop_parameter_seconds':60,
                                    'source':'EXPLICIT_PREVIOUS_AUDIT_PROFILE_NOT_DEFAULT_CONFIG'}
    default_spec=compile_problem(get_trains_pydantic(),get_stations_pydantic())
    payload['runtime_defaults_profile']={
        'effective_parameters':{'headway_seconds':DispatchEnvConfig.headway_time(),
                                'min_stop_parameter_seconds':DispatchEnvConfig.min_stop_time()},
        **baseline_compatibility(default_spec)}
    with (Path(__file__).resolve().parents[2]/'data/min_running_time_matrix.csv').open(encoding='utf-8-sig',newline='') as stream:
        minutes=[int(row['min_running_time_min']) for row in csv.DictReader(stream)]
    payload['running_parameter_comparison']=compare_running_parameters(spec,minutes)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({'original_feasible':payload['original_plan_validation']['valid'],
        'violation_counts':payload['original_violation_counts'],
        'station_changes':len(payload['planned_station_relative_order_changes']),
        'closures':{k:v.get('objectives',v['status']) for k,v in payload['current_profile_closures'].items()},
        'counterfactuals':[{k:v for k,v in r.items() if k in ('station_order_policy','departure_arrival_headway_seconds','fixed_macro_platforms','preserve_planned_durations','status','objectives')} for r in payload['counterfactuals']]}))

if __name__=='__main__':main()
