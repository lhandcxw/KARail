"""Kill isolated product workers at durable graph and commit boundaries."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch


OWNER = 'crash-matrix-validation'
EXIT_CODE = 73
NODES = ('L1', 'snapshot', 'L2', 'L3', 'L4', 'wait')
CUTS = (*NODES, 'commit_ack', 'ack_ledger')


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def service_for(root, *, run_stages):
    from harness.task_store import TaskStore
    from models.data_loader import get_stations_pydantic, get_trains_pydantic
    from railway_agent.orchestration.dispatch_service import DispatchService
    from railway_agent.orchestration.stage_assembly import DispatchStages

    def unexpected_initialization():
        raise AssertionError('Read/reconciliation path initialized domain stages')

    return DispatchService(TaskStore(root/'tasks.sqlite3'), root,
        lambda: (get_trains_pydantic(), get_stations_pydantic()),
        DispatchStages.create if run_stages else unexpected_initialization,
        lambda owner, session: owner == OWNER and session == 'crash-matrix')


def worker(root, cut):
    from harness.task_store import TaskStore
    from harness.workspace_store import WorkspaceStore
    from railway_agent.orchestration.effective_workspace import EffectiveWorkspace

    service = service_for(root, run_stages=cut in NODES)
    record_event = TaskStore.record_event
    finish_run = TaskStore.finish_run

    def crash():
        write_json(root/f'{cut}_exit.json', {'cut':cut, 'pid':os.getpid()})
        os._exit(EXIT_CODE)

    def record(store, lease, kind, payload):
        record_event(store, lease, kind, payload)
        if kind == 'stage' and payload['status'] == 'running' and payload['stage'] == cut:
            crash()

    def finish(store, guard, lease, state, summary, **options):
        if cut == 'wait' and state == 'awaiting_confirmation':
            crash()
        return finish_run(store, guard, lease, state, summary, **options)

    if cut in NODES:
        with patch.object(TaskStore, 'record_event', record), patch.object(TaskStore, 'finish_run', finish):
            if cut == 'L1':
                workspace = service.workspace()
                train = workspace.baseline['trains'][0]
                stop = train['schedule']['stops'][0]
                date = workspace.service_date.strftime('%Y年%m月%d日')
                prompt = (f'{date}{stop["arrival_time"]}，{train["train_id"]}列车在{stop["station_name"]}站'
                          '发生信号设备故障，预计持续5分钟。请调整运行图，优化总延误。')
                task_ids = [service.store.enqueue(owner=OWNER, session_id='crash-matrix',
                    workspace_id=workspace.id, request_key=key,
                    request={'user_input':prompt, 'enable_rag':True, 'optimization_objective':'min_total_delay'})
                    for key in ('first', 'later')]
                write_json(root/'tasks.json', task_ids)
                result = service.run_once()
            else:
                approved = json.loads((root/'approval.json').read_text(encoding='utf-8'))
                result = service.resume(OWNER, approved['task_id'], expected_revision=approved['revision'],
                                        expected_next_stage=approved['expected_next_stage'])
    else:
        task_id = json.loads((root/'tasks.json').read_text(encoding='utf-8'))[0]
        task = service.store.read(OWNER, task_id)
        target, method = ((EffectiveWorkspace, '_acknowledge_commit') if cut == 'commit_ack'
                          else (WorkspaceStore, 'record_checkpoint_ack'))
        with patch.object(target, method, lambda *_args, **_kwargs: crash()):
            if cut == 'commit_ack':
                result = service.confirm(OWNER, task_id, expected_revision=task['revision'],
                    candidate_sha256=task['summary']['candidate_sha256'], command_key='explicit-commit')
            else:
                result = service.sync_confirmation(OWNER, task_id, expected_revision=task['revision'])
    raise RuntimeError(f'Worker missed the selected crash point {cut}: {str(result)[:250]}')


def run_matrix(root):
    from harness.state_backup import fingerprint

    root.mkdir(parents=True, exist_ok=False)
    checks, samples = {}, []
    report = {'passed':False, 'checks':checks, 'samples':samples,
              'scope':'Real native Heavy, local model, operating data and OS process exits before callbacks and receipt writes',
              'production_timetable_committed':False}
    started = time.perf_counter()
    checkpoint = root/'checkpoints.sqlite3'
    identity = None
    baseline = None
    commit = None
    try:
        for cut in CUTS:
            phase_start = time.perf_counter()
            with (root/f'{cut}.log').open('w', encoding='utf-8') as log:
                child = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-m',
                    'scripts.validate_crash_matrix_live', '--output', str(root), '--worker-cut', cut],
                    stdout=log, stderr=subprocess.STDOUT, timeout=1200)
            if child.returncode != EXIT_CODE or not (root/f'{cut}_exit.json').is_file():
                raise RuntimeError(f'{cut} did not exit at its declared boundary. See {cut}.log')
            service = service_for(root, run_stages=False)
            first, later = json.loads((root/'tasks.json').read_text(encoding='utf-8'))
            task = service.store.read(OWNER, first)
            current = service.workspace(task['workspace_id']).read()
            baseline = baseline or current['version']
            identity = identity or (task['run_id'], task['input_version'], task['workspace_version'])
            checks[f'{cut}_same_identity_and_later_queued'] = (identity == (task['run_id'],task['input_version'],task['workspace_version'])
                and service.store.read(OWNER, later)['state'] == 'queued')
            if cut in NODES:
                service.refresh(OWNER)
                t = time.perf_counter()
                review = service.recovery(OWNER, first)
                review_seconds = time.perf_counter()-t
                checks[f'{cut}_exact_explicit_recovery'] = (task['state']=='running' and review['state']=='recovery_pending'
                    and review['resume_allowed'] and review['expected_next_stage']==cut and current['version']==baseline)
                expected = list(NODES[:NODES.index(cut)])
                checks[f'{cut}_prior_stage_outputs_retained'] = review['persisted_stages']==expected
                if not checks[f'{cut}_exact_explicit_recovery']:
                    raise RuntimeError(f'Unexpected recovery review at {cut}: {review}')
                write_json(root/'approval.json', review)
                sample = {'cut':cut, 'next_stage':review['expected_next_stage'], 'review_seconds':review_seconds}
                if cut == 'wait':
                    digest = fingerprint(checkpoint)
                    reconciled = service.resume(OWNER, first, expected_revision=review['revision'], expected_next_stage='wait')
                    checks['wait_reconciles_without_replay_or_publish'] = (reconciled['state']=='awaiting_confirmation'
                        and fingerprint(checkpoint)==digest and service._engine is None
                        and service.workspace(task['workspace_id']).read()['version']==baseline)
            else:
                commit = commit or current['version']
                _, _, view = service.execution(OWNER, first)
                checks[f'{cut}_committed_once_without_ledger_ack'] = (task['state']=='completed' and current['version']==commit
                    and commit!=baseline and not task['summary'].get('checkpoint_commit_ack',{}).get('recorded')
                    and view.execution_done==(cut=='ack_ledger'))
                sample = {'cut':cut, 'graph_complete':view.execution_done}
            samples.append(dict(sample, child_seconds=time.perf_counter()-phase_start,
                                checkpoint_bytes=checkpoint.stat().st_size))
            write_json(root/'summary.json', report)
            print(json.dumps(samples[-1], ensure_ascii=False), flush=True)
        synced = service.sync_confirmation(OWNER, first, expected_revision=task['revision'])
        checks['receipt_repair_reuses_single_committed_version'] = synced['version']==commit and synced['checkpoint_acknowledged']
        checks['one_confirmed_episode'] = len(service.memory_service().store.list(OWNER))==1
        report['physical_model_calls'] = service.store.model_usage(OWNER, first)['recorded_calls']
    except Exception as error:
        report['error'] = repr(error)
        raise
    finally:
        report.update(seconds=time.perf_counter()-started, passed=bool(checks) and all(checks.values()) and 'error' not in report)
        write_json(root/'summary.json', report)
    if not report['passed']:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--worker-cut', choices=CUTS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.output.resolve()
    if args.worker_cut:
        worker(root, args.worker_cut)
    else:
        run_matrix(root)


if __name__ == '__main__':
    main()
