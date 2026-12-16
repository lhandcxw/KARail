"""Actual queued task -> domain graph -> local models/solvers -> durable human wait."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from harness.task_store import TaskStore
from scripts.validate_harness_live import Recorder, json_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    recorder = Recorder(args.output)
    recorder.case, recorder.phase = 'actual_queued_task', 'initialization'
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.services import DispatchServices
    from railway_agent.orchestration.task_executor import TaskExecutor
    from railway_agent.snapshot_builder import SnapshotBuilder
    from web.conversation_store import ConversationStore
    engine = LLMWorkflowEngine()
    recorder.engine = engine
    recorder.instrument_generation(get_local_engine())
    services = recorder.instrument_services(DispatchServices.from_engine(engine), unavailable_once=False)
    store = TaskStore(args.output/'tasks.sqlite3')
    chats = ConversationStore(args.output/'conversations.sqlite3')
    owner = hashlib.sha256(('c'*64).encode('ascii')).hexdigest()
    session1, session2 = chats.create(owner), chats.create(owner)
    version = SnapshotBuilder._build_boundary_context().content_sha256
    store.register_workspace('operating', version)
    train = engine.trains_pydantic[0]
    stop = train.schedule.stops[0]
    prompt = (f'2026年11月4日{stop.arrival_time}，{train.train_id}列车在{stop.station_name}站发生信号设备故障，'
              '预计持续5分钟。请基于当前运行图进行调度调整，优化目标为最小化总延误。')
    request = {'user_input': prompt, 'enable_rag': True, 'optimization_objective': 'min_total_delay'}
    first = store.enqueue(owner=owner, session_id=session1, workspace_id='operating', request_key='first', request=request)
    second = store.enqueue(owner=owner, session_id=session2, workspace_id='operating', request_key='second', request=request)
    receipt = {'passed': False, 'owner': owner, 'sessions': [session1,session2], 'tasks': [first,second],
               'timetable_committed': False, 'actual_local_models': True}
    marker=args.output/'running.tmp'
    marker.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    marker.replace(args.output/'running.json')
    executor = TaskExecutor(store, args.output/'runtime', services)
    started = time.perf_counter()
    result = executor.run_next('operating', seconds=3600)
    blocked = executor.run_next('operating', seconds=3600)
    events = store.events(owner, first, limit=1000)
    stage_events = [event['payload'] for event in events if event['kind']=='stage']
    stages = [event['stage'] for event in stage_events if event['status']=='completed']
    with executor._open() as runtime:
        from harness.contracts import ExecutionIdentity
        identity = ExecutionIdentity(result['run_id'],first,result['input_version'],result['workspace_version'])
        view = runtime.inspect(identity)
        candidate = runtime.candidate(identity) if result['state']=='awaiting_confirmation' else None
        if candidate:
            receipt['explanation_validation'] = candidate['l4_result']['explanation_validation']
            receipt['explanation_response_type'] = candidate['l4_result']['llm_response_type']
        (args.output/'state.json').write_text(json.dumps(view.state,ensure_ascii=False,indent=2),encoding='utf-8')
    checks = {'first_waiting_confirmation':result['state']=='awaiting_confirmation',
              'second_still_queued':store.read(owner,second)['state']=='queued',
              'next_execute_blocked':blocked is None,
              'actual_completed_stages':stages==['L1','snapshot','L2','L3','L4'],
              'candidate_bound_to_digest':bool(result['summary'].get('candidate_sha256')),
              'summary_and_program_facts_passed':bool(receipt.get('explanation_validation',{}).get('passed')),
              'physical_generations':recorder.generations>=3,
              'other_conversation_readable':chats.read(owner,session2) is not None}
    receipt.update(passed=all(checks.values()), checks=checks, seconds=time.perf_counter()-started,
                   physical_generations=recorder.generations, task_state=result, second_task=store.read(owner,second),
                   durable_events=len(events))
    for name,data in (('summary.json',receipt),('durable_events.json',events)):
        (args.output/name).write_text(json.dumps(json_data(data),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(receipt,ensure_ascii=False,indent=2))
    if not receipt['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
