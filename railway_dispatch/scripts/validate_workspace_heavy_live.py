"""Actual local L1/L2/L4 inference on a previously committed shared timetable."""
import argparse
import json
from pathlib import Path
import time

from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from scripts.validate_harness_live import Recorder,json_data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    trains,stations=get_trains_pydantic(),get_stations_pydantic()
    store=TaskStore(args.output/'tasks.sqlite3')
    workspace=EffectiveWorkspace(store,args.output,trains,stations)
    original=workspace.initialize()
    train,stop=trains[0],trains[0].schedule.stops[0]
    first=workspace.submit_rolling('actual-heavy',{'train_id':train.train_id,'station_code':stop.station_code,
        'time':stop.arrival_time,'delay_minutes':5,'solver':'fcfs'},request_key='rolling-first')
    committed=workspace.confirm('actual-heavy',first['id'],expected_revision=first['revision'],
        candidate_sha256=first['summary']['candidate_sha256'],command_key='rolling-confirm')
    current=committed['payload']['last_optimized_schedule'][train.train_id][1]
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.task_executor import TaskExecutor
    from railway_agent.orchestration.services import DispatchServices
    engine=LLMWorkflowEngine()
    recorder=Recorder(args.output)
    recorder.case,recorder.phase,recorder.engine='actual_effective_workspace_heavy','initialization',engine
    recorder.instrument_generation(get_local_engine())
    def services(lease):
        return recorder.instrument_services(workspace.bind_services(engine,lease.identity.workspace_version),unavailable_once=False)
    prompt=(f'{workspace.service_date.isoformat()} {current["arrival_time"]}，{train.train_id}列车在'
            f'{current["station_code"]}站发生信号设备故障，预计持续2分钟。请基于当前已确认运行图调度，优化总延误。')
    task=store.enqueue(owner='actual-heavy',session_id='actual-heavy-chat',workspace_id=workspace.id,
        request_key='heavy-second',request={'user_input':prompt,'enable_rag':True,'optimization_objective':'min_total_delay'})
    executor=TaskExecutor(store,args.output,DispatchServices.from_engine(engine),service_factory=services,
                          contract_version='karail_dispatch_graph_v5')
    started=time.perf_counter()
    result=executor.run_next(workspace.id,seconds=3600)
    (args.output/'task.json').write_text(json.dumps(json_data(result),ensure_ascii=False,indent=2),encoding='utf-8')
    checks={'awaiting_confirmation':result['state']=='awaiting_confirmation',
            'claimed_committed_version':result['workspace_version']==committed['version'],
            'actual_generations':recorder.generations>=3}
    candidate=None
    if checks['awaiting_confirmation']:
        candidate=workspace.candidate(result)
        context=candidate['network_snapshot'].operating_context
        checks['snapshot_uses_committed_timetable']=context['schedule']==committed['payload']['last_optimized_schedule']
        checks['explanation_checked']=candidate['l4_result']['explanation_validation']['passed']
        final=workspace.confirm('actual-heavy',task,expected_revision=result['revision'],
            candidate_sha256=result['summary']['candidate_sha256'],command_key='heavy-confirm')
        checks['heavy_commit_shared_with_rolling']=final['payload']['stage']==2 and store.read('actual-heavy',task)['state']=='completed'
        from solver.rolling_horizon import ScheduleState
        rows=workspace.scheduler().query_train(ScheduleState.from_dict(final['payload']),train.train_id)
        checks['rolling_reads_same_heavy_candidate']=all(r['current_arrival']==c['arrival_time'] and r['current_departure']==c['departure_time']
            for r,c in zip(rows,candidate['l3_result']['skill_execution_result']['optimized_schedule'][train.train_id]))
        restored=workspace.reset('actual-heavy',expected_version=final['version'],command_key='after-heavy-reset')
        checks['reset_preserves_original_baseline']=restored['payload']==original['payload']
    report={'passed':all(checks.values()),'checks':checks,'seconds':time.perf_counter()-started,
        'physical_generations':recorder.generations,'kind':'actual_local_inference_shared_effective_workspace',
        'production_timetable_committed':False,'request':prompt}
    (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if candidate:
        (args.output/'candidate.json').write_text(json.dumps(json_data(candidate),ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
