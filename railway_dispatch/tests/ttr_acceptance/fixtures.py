"""Explicit synthetic resources. No fixture claims real railway permissions."""
import hashlib
import json
import math

from models.data_models import Train,Station,DelayInjection
from solver.contract import time_seconds
from scheduler_comparison.scheduler_interface import SchedulerRegistry

NAMES=('fcfs','mip','max-delay-first','hierarchical','ils','alns','ga','pso')
OBJECTIVES=('min_total_delay','min_max_delay','min_avg_delay')
SEEDS=(11,23,47,89,131)
CALLS=[]

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest()

def train(tid,times,codes=None):
    codes=codes or [f'S{i}' for i in range(len(times))]
    return Train.model_validate({'train_id':tid,'schedule':{'stops':[
        {'station_code':s,'station_name':s,'arrival_time':a,'departure_time':d,
         'is_stopped':a!=d,'stop_duration':time_seconds(d)-time_seconds(a)}
        for s,(a,d) in zip(codes,times)]}})

def stations(count=3):
    return [Station(station_code=f'S{i}',station_name=f'S{i}',track_count=2) for i in range(count)]

def empty():
    return DelayInjection(scenario_type='sudden_failure',scenario_id='empty',injected_delays=[],affected_trains=[])

def request(tid='A',station='S2',seconds=1200):
    return DelayInjection.model_validate({'scenario_type':'sudden_failure','scenario_id':f'acceptance-{seconds}',
        'injected_delays':[{'train_id':tid,'location':{'location_type':'station','station_code':station},
        'initial_delay_seconds':seconds,'timestamp':'2026-10-13T00:00:00+08:00'}],
        'affected_trains':[tid]})

def following():
    return [train('A',[('08:00','08:01'),('08:11','08:12'),('08:22','08:23')]),
            train('B',[('08:03','08:04'),('08:14','08:15'),('08:35','08:36')])],stations(),request()

def licensed_profile():
    return {'profile':'P_ORDER','provenance':'SYNTHETIC_TEST_ONLY',
        'platform_assignments':[{'train_id':tid,'station_code':f'S{i}','platform_id':f'S{i}:{tid}'}
                                for tid in ('A','B') for i in range(3)],
        'station_overtake_permissions':{'S1':{'allowed':True,'provenance':'SYNTHETIC_TEST_ONLY',
                                             'non_conflicting_routes':True}}}

def config(name,seed=11,budget=5):
    cfg={'headway_time':180,'min_stop_time':60,'time_limit':budget}
    if name=='mip':cfg.update(backend='highs',optimality_gap=0)
    if name=='hierarchical':cfg.update(backend='highs',optimality_gap=0,use_snapshot=False,skip_quality_gate=True)
    if name in ('max-delay-first','ils','alns','ga','pso'):cfg.update(max_iterations=5)
    if name in ('ils','alns','ga','pso'):cfg['seed']=seed
    if name=='ga':cfg['pop_size']=8
    if name=='pso':cfg['swarm_size']=8
    return cfg

def internal(result):
    return {(tid,row['station_code']):[time_seconds(row['arrival_time']),time_seconds(row['departure_time'])]
            for tid,rows in result.optimized_schedule.items() for row in rows}

def floors(injection):
    return {(r.train_id,r.location.station_code):r.initial_delay_seconds for r in injection.injected_delays}

def invoke(name,trains,nodes,injection,objective='min_total_delay',cfg=None,adapter=None,label=''):
    import time
    cfg=config(name) if cfg is None else cfg
    inputs={'trains':[t.model_dump() for t in trains],'stations':[s.model_dump() for s in nodes],
            'request':injection.model_dump()}
    start=time.perf_counter()
    result=(adapter or SchedulerRegistry.create(name,trains,nodes)).solve(injection,objective,cfg)
    CALLS.append({'label':label,'solver':name,'objective':objective,'config':cfg,'input_hash':digest(inputs),
                  'input':inputs,'wall_seconds':time.perf_counter()-start,'success':result.success,
                  'metadata':result.metadata,'schedule':result.optimized_schedule,'metrics':result.metrics.to_dict()})
    return result

def json_safe(value):
    if isinstance(value,float) and not math.isfinite(value):return repr(value)
    if isinstance(value,dict):return {str(k):json_safe(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [json_safe(v) for v in value]
    return value
