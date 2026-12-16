"""Actual L2 inference on recorded product inputs; no generated-result substitutes."""
import argparse
import json
from pathlib import Path
import time

from harness.workspace_store import digest
from models.workflow_models import AccidentCard, NetworkSnapshot
from scripts.validate_harness_live import Recorder, json_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    recorded = json.loads(args.candidate.read_text(encoding='utf-8'))
    candidate = recorded['candidate']
    card = AccidentCard.model_validate(candidate['accident_card'])
    snapshot = NetworkSnapshot.model_validate(candidate['network_snapshot'])
    original = recorded['task']['request']['user_input']
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from config import DispatchEnvConfig
    engine = LLMWorkflowEngine()
    original_engine_sha256 = digest(json_data(engine.trains_pydantic))
    # Actual FCFS creates a confirmed working version. Bind the unchanged L2
    # implementation to that version, retaining original engine data separately.
    from harness.task_store import TaskStore
    from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
    from railway_agent.workflow.layer2_planner import Layer2Planner
    from unittest.mock import patch
    workspace = EffectiveWorkspace(TaskStore(args.output/'state'/'tasks.sqlite3'),args.output/'state',
        engine.trains_pydantic,engine.stations_pydantic)
    workspace.initialize()
    train, stop = engine.trains_pydantic[0],engine.trains_pydantic[0].schedule.stops[0]
    task = workspace.submit_rolling('planner-validation',{'train_id':train.train_id,'station_code':stop.station_code,
        'delay_minutes':5,'time':stop.arrival_time,'solver':'fcfs'},request_key='prior-disruption')
    committed = workspace.confirm('planner-validation',task['id'],expected_revision=task['revision'],
        candidate_sha256=task['summary']['candidate_sha256'],command_key='confirm-prior')
    services = workspace.bind_services(engine,committed['version'])
    _, snapshot = services.build_snapshot(card,original)
    probes = []
    original_execute = Layer2Planner.execute
    def observed_execute(planner, *args, **kwargs):
        # Observer queries are actual program reads, not model-chosen tool calls.
        queries = {'query_timetable':{'train_id':train.train_id},
                   'get_train_status':{'train_id':train.train_id},
                   'network_status':{'query_type':'train','train_id':train.train_id}}
        probes.append({name:json_data(planner._exec_awareness_tool(name,card,arguments))
                       for name,arguments in queries.items()})
        return original_execute(planner,*args,**kwargs)
    recorder = Recorder(args.output)
    recorder.instrument_generation(get_local_engine())
    started = time.perf_counter()
    records = []
    for name, text, explicit, expected in (
        ('original_total_delay_request',original,None,'min_total_delay'),
        ('explicit_objective_priority',original,'min_max_delay','min_max_delay')):
        recorder.phase = 'L2'
        recorder.case = name
        with patch.object(Layer2Planner,'execute',new=observed_execute):
            result = services.plan(accident_card=card,network_snapshot=snapshot,user_input=text,
                                   optimization_objective=explicit,enable_rag=True)
        expected_stops = committed['payload']['last_optimized_schedule'][train.train_id]
        probes_match = all(row['success'] and row['read_provenance']['workspace_version']==committed['version']
            and len(row['data']['stops'])==len(expected_stops)
            and all((actual['arrival_time'],actual['departure_time'])==(expected_row['arrival_time'],expected_row['departure_time'])
                for actual,expected_row in zip(row['data']['stops'],expected_stops)) for row in probes[-1].values())
        records.append({'name':name,'request':{'user_input':text,'optimization_objective':explicit},
            'expected_objective':expected,'passed':result['planner_decision']['optimization_objective']==expected and probes_match,
            'observer_program_queries':probes[-1],
            'result':json_data(result)})
        (args.output/(name+'.json')).write_text(json.dumps(records[-1],ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    unchanged = digest(json_data(engine.trains_pydantic))==original_engine_sha256
    report = {'passed':all(row['passed'] for row in records) and unchanged, 'kind':'actual_local_planner_request',
        'seconds':time.perf_counter()-started,'physical_generations':recorder.generations,
        'input_source':str(args.candidate.resolve()),'input_sha256':digest(candidate),
        'agent_max_tokens':DispatchEnvConfig.get('llm_params.agent_max_tokens',512),
        'bound_workspace_version':committed['version'],
        'baseline_engine_unchanged':unchanged,'original_engine_sha256':original_engine_sha256,
        'cases':[{'name':row['name'],'passed':row['passed'],
                  'objective':row['result']['planner_decision']['optimization_objective']} for row in records],
        'production_timetable_committed':False}
    (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
