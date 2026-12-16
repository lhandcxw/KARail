"""Functional paired matrix; formal ranking is paused because the raw plan fails."""
import argparse
from dataclasses import asdict
import json
import logging
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from rules.ttr_validator import validate_ttr
from solver.problem import compile_problem
from tests.ttr_acceptance.fixtures import NAMES,OBJECTIVES,config,internal,empty,request,floors,digest
from scheduler_comparison.scheduler_interface import SchedulerRegistry

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--budget',type=float,default=5)
    args=parser.parse_args()
    if args.budget<=0 or not __import__('math').isfinite(args.budget):parser.error('budget必须为有限正秒数')
    logging.disable(logging.CRITICAL)
    trains,nodes=get_trains_pydantic(),get_stations_pydantic()
    spec=compile_problem(trains,nodes,headway_time=180,min_stop_time=60)
    inputs={'trains':[t.model_dump() for t in trains],'stations':[s.model_dump() for s in nodes]}
    original_hash=digest(inputs)
    requests={'no_injection':empty(),'late_600':request('G1215','XSD',600)}
    original_validation=validate_ttr(spec,{e.key:[e.arrival,e.departure] for e in spec.events},{},spec.orders())
    payload={'comparison_kind':'FUNCTIONAL_MATRIX_ONLY_NOT_FORMAL_PERFORMANCE_RANKING',
        'formal_performance_ranking':'PAUSED_BY_USER','raw_baseline_compatible':original_validation.valid,
        'input':inputs,'input_hash':original_hash,'problem_spec':asdict(spec),
        'constraint_fingerprint':spec.fingerprint,'budget_seconds':args.budget,
        'requests':{label:r.model_dump() for label,r in requests.items()},'calls':[]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    for name in NAMES:
        for objective in OBJECTIVES:
            for case,injection in requests.items():
                cfg=config(name,budget=args.budget);cfg['problem_spec']=spec
                started=time.perf_counter()
                result=SchedulerRegistry.create(name,trains,nodes).solve(injection,objective,cfg)
                wall=time.perf_counter()-started
                checked=validate_ttr(spec,internal(result),floors(injection),result.metadata.get('resource_orders')) if result.success else None
                row={'solver':name,'objective':objective,'case':case,'seed':11,
                    'budget_seconds':args.budget,'config':{k:v for k,v in cfg.items() if k!='problem_spec'},
                    'input_hash':original_hash,'request_hash':digest(injection.model_dump()),
                    'success':result.success,'wall_seconds':wall,'message':result.message,
                    'metadata':result.metadata,'metrics':result.metrics.to_dict(),
                    'schedule':result.optimized_schedule,'independent_validation':asdict(checked) if checked else None,
                    'pass':bool(result.success and checked.valid and
                                abs(checked.objectives[objective]-result.metadata['objective_value_seconds'])<1e-6)}
                payload['calls'].append(row)
                payload['input_unchanged']=digest({'trains':[t.model_dump() for t in trains],
                                                  'stations':[s.model_dump() for s in nodes]})==original_hash
                payload['passed']=sum(c['pass'] for c in payload['calls'])
                payload['failed']=sum(not c['pass'] for c in payload['calls'])
                args.output.write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
                print(json.dumps({'solver':name,'objective':objective,'case':case,'pass':row['pass'],
                                  'status':result.metadata.get('status'),'wall_seconds':wall}),flush=True)
    return 0 if payload['failed']==0 and payload['input_unchanged'] else 1

if __name__=='__main__':raise SystemExit(main())
