"""Terminate an actual isolated worker at L3; explicitly resume its real checkpoint."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from harness.contracts import ExecutionIdentity
from harness.task_store import TaskStore
from harness.ownership import WorkspaceBusy
from railway_agent.orchestration.task_executor import TaskExecutor
from railway_agent.orchestration.dispatch_graph import inspect_dispatch
from scripts.validate_harness_live import Recorder, json_data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--continue-existing',action='store_true',help='Continue inspection of this isolated already-interrupted worker')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=args.continue_existing)
    child_root=args.output/'before_crash'
    with (args.output/'worker.log').open('a' if args.continue_existing else 'w',encoding='utf-8') as log:
        child=None if args.continue_existing else subprocess.Popen([sys.executable,'-u','-B','-m','scripts.validate_task_execution_live',
                                '--output',str(child_root)],stdout=log,stderr=subprocess.STDOUT,
                               cwd=Path(__file__).resolve().parents[1],
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        deadline=time.monotonic()+3600
        try:
            while child is not None:
                if child.poll() is not None:
                    raise RuntimeError('Worker exited before the intended L3 interruption point')
                if time.monotonic()>deadline:
                    raise TimeoutError('Actual worker did not reach L3 within validation budget')
                if (child_root/'running.json').exists():
                    setup=json.loads((child_root/'running.json').read_text(encoding='utf-8'))
                    store=TaskStore(child_root/'tasks.sqlite3')
                    events=store.events(setup['owner'],setup['tasks'][0],limit=1000)
                    if any(event['kind']=='stage' and event['payload'].get('stage')=='L3'
                           and event['payload'].get('status')=='running' for event in events):
                        child.kill()
                        child.wait(timeout=30)
                        (args.output/'worker_exit.json').write_text(json.dumps(
                            {'pid':child.pid,'returncode':child.returncode,'interrupted_stage':'L3'}),encoding='utf-8')
                        break
                time.sleep(0.05)
        finally:
            if child is not None and child.poll() is None:
                child.kill();child.wait(timeout=30)
    setup=json.loads((child_root/'running.json').read_text(encoding='utf-8'))
    store=TaskStore(child_root/'tasks.sqlite3')
    first,second=setup['tasks']
    task=store.read(setup['owner'],first)
    identity=ExecutionIdentity(task['run_id'],first,task['input_version'],task['workspace_version'])
    inspector=TaskExecutor(store,child_root/'runtime',None)
    deadline=time.monotonic()+30
    busy_observations=0
    while True:
        try:
            assert inspector.run_next('operating') is None
            break
        except WorkspaceBusy:
            busy_observations+=1
            if time.monotonic()>=deadline:raise
            time.sleep(0.1)
    quarantined=store.read(setup['owner'],first)
    before=inspect_dispatch(child_root/'runtime'/'checkpoints.sqlite3',identity)
    if before.next_nodes!=('L3',):
        raise RuntimeError(f'Unexpected actual recovery position: {before.next_nodes}')
    recovery={'task_state':quarantined['state'],'revision':quarantined['revision'],'identity':asdict(identity),
              'next_nodes':list(before.next_nodes),'persisted_stages':list(before.state['outputs']),
              'torch_imported_before_explicit_continue':'torch' in sys.modules}
    recovery['busy_lock_observations']=busy_observations
    (args.output/'recovery_summary.json').write_text(json.dumps(recovery,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.services import DispatchServices
    engine=LLMWorkflowEngine()
    recorder=Recorder(args.output);recorder.engine=engine;recorder.case='explicit_resume'
    recorder.instrument_generation(get_local_engine())
    services=recorder.instrument_services(DispatchServices.from_engine(engine),unavailable_once=False)
    executor=TaskExecutor(store,child_root/'runtime',services)
    # Explicit test-operator continuation, tied to the actual inspected phase.
    result=executor.resume(setup['owner'],first,expected_revision=quarantined['revision'],expected_next_stage='L3',seconds=3600)
    after=inspect_dispatch(child_root/'runtime'/'checkpoints.sqlite3',identity)
    old_records=[json.loads(line) for line in (child_root/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    new_records=[json.loads(line) for line in (args.output/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    calls=[record['service'] for record in new_records if record['event']=='domain_call']
    checks={'restart_quarantined':quarantined['state']=='recovery_pending',
            'no_model_before_continue':not recovery['torch_imported_before_explicit_continue'],
            'upstream_actual_results_retained':set(before.state['outputs'])=={'L1','snapshot','L2'},
            'resumed_only_l3_l4':calls==['L3','L4'],
            'only_one_new_generation':recorder.generations==1,
            'same_run_identity':after.state['identity']==before.state['identity'],
            'human_confirmation_wait':result['state']=='awaiting_confirmation',
            'second_task_queued':store.read(setup['owner'],second)['state']=='queued',
            'explanation_passed':after.state['outputs']['L4']['payload']['explanation_validation']['passed']}
    report={'passed':all(checks.values()),'kind':'actual_worker_exit_and_explicit_checkpoint_resume',
            'checks':checks,'child_completed_generations':sum(record['event']=='model_generation_finished' for record in old_records),
            'new_generations':recorder.generations,'recovery':recovery,'task':result,'timetable_committed':False}
    (args.output/'summary.json').write_text(json.dumps(json_data(report),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
