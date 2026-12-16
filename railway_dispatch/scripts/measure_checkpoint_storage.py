"""Measure product checkpoint growth, reads and coordinated backups on isolated state."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from statistics import median
import time

from harness.state_backup import create_backup, restore_backup
from models.data_loader import get_stations_pydantic, get_trains_pydantic
from railway_agent.orchestration.dispatch_service import DispatchService
from harness.task_store import TaskStore
from web.conversation_store import ConversationStore


def measure_call(action):
    started = time.perf_counter()
    result = action()
    return result, time.perf_counter()-started


def measure_reads(action, count=7):
    durations = [measure_call(action)[1] for _ in range(count)]
    return {'samples':count, 'median_seconds':median(durations), 'max_seconds':max(durations)}


def checkpoint_size(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        checkpoints, checkpoint_payload = db.execute(
            'SELECT COUNT(*),COALESCE(SUM(LENGTH(checkpoint)+COALESCE(LENGTH(metadata),0)),0) FROM checkpoints').fetchone()
        writes, writes_payload = db.execute('SELECT COUNT(*),COALESCE(SUM(LENGTH(value)),0) FROM writes').fetchone()
        pages = db.execute('PRAGMA page_count').fetchone()[0]
        page_size = db.execute('PRAGMA page_size').fetchone()[0]
    wal = path.with_name(path.name+'-wal')
    return {'database_bytes':path.stat().st_size, 'wal_bytes':wal.stat().st_size if wal.exists() else 0,
            'logical_page_bytes':pages*page_size, 'checkpoint_rows':checkpoints, 'checkpoint_payload_bytes':checkpoint_payload,
            'pending_write_rows':writes, 'pending_write_payload_bytes':writes_payload}


def service_for(root):
    def unexpected_model():
        raise AssertionError('Storage benchmark initialized Heavy stages')

    return DispatchService(TaskStore(root/'tasks.sqlite3'), root,
        lambda:(get_trains_pydantic(),get_stations_pydantic()), unexpected_model, lambda *_:False)


def measure_candidate(service, owner, task):
    return {'candidate_read':measure_reads(lambda:service.candidate_record(owner,task)),
            'checkpoint_inspection':measure_reads(lambda:service.execution(owner,task))}


def backup_sample(service, chat, output, owner, task):
    expected = service.candidate_record(owner,task)['task']['summary']['candidate_sha256']
    bundle, backup_seconds = measure_call(lambda:create_backup(service.root,chat,output/'bundle'))
    restored, restore_seconds = measure_call(lambda:restore_backup(output/'bundle',output/'restored'))
    reopened = service_for(Path(restored['harness_state_dir']))
    try:
        got = reopened.candidate_record(owner,task)['task']['summary']['candidate_sha256']
        if got != expected or restored['automatic_continue'] or reopened._engine is not None:
            raise RuntimeError('Restoration did not preserve the candidate and idle execution state')
    finally:
        reopened.close()
    return {'backup_seconds':backup_seconds, 'restore_seconds':restore_seconds,
            'bundle_bytes':sum(member['bytes'] for member in bundle['members']), 'candidate_digest_verified':True}


def rolling_samples(output, count):
    owner = 'checkpoint-storage-validation'
    service = service_for(output/'rolling-state')
    chat = output/'rolling-chats.sqlite3'
    ConversationStore(chat).create(owner)
    workspace = service.workspace()
    train = workspace.baseline['trains'][0]
    if count > len(train['schedule']['stops']):
        raise ValueError('Task count exceeds the actual stops of the reference train')
    samples = []
    try:
        for index in range(count):
            view = workspace.read()
            schedule = view['payload'].get('last_optimized_schedule') or {}
            stop = schedule.get(train['train_id'], train['schedule']['stops'])[index]
            started = time.perf_counter()
            task = service.submit_rolling(owner, {'train_id':train['train_id'], 'station_code':stop['station_code'],
                'time':stop['arrival_time'], 'delay_minutes':2}, request_key=f'event-{index+1}')
            task_id = task['id']
            deadline = time.monotonic()+120
            while task['state'] in ('queued','running') and time.monotonic()<deadline:
                time.sleep(.1)
                task = service.store.read(owner,task_id)
            if task['state'] != 'awaiting_confirmation' or task['workspace_version'] != view['version']:
                raise RuntimeError(f"Rolling event {index+1} did not admit a candidate on its current version: {task['state']}")
            sample = {'confirmed_tasks':index+1, 'solve_and_review_seconds':time.perf_counter()-started,
                      **measure_candidate(service,owner,task_id)}
            committed = service.confirm(owner,task_id,expected_revision=task['revision'],
                candidate_sha256=task['summary']['candidate_sha256'],command_key=f'confirm-{index+1}')
            if not committed['checkpoint_acknowledged']:
                raise RuntimeError('Native rolling receipt was not recorded')
            sample.update(checkpoint_size(service.root/'rolling_checkpoints.sqlite3'))
            if index+1 in (1, (count+1)//2, count):
                sample['backup'] = backup_sample(service,chat,output/f'backup-{index+1}',owner,task_id)
            samples.append(sample)
            (output/'rolling_samples.json').write_text(json.dumps(samples,indent=2)+'\n',encoding='utf-8')
            print(json.dumps(sample),flush=True)
    finally:
        service.close(timeout=20)
    return samples


def heavy_sample(output, bundle, candidate):
    identity = json.loads(candidate.read_text(encoding='utf-8'))['task']
    restored = restore_backup(bundle,output/'heavy-source-copy')
    service = service_for(Path(restored['harness_state_dir']))
    try:
        owner, task = identity['owner'], identity['id']
        if service.candidate_record(owner,task)['task']['summary']['candidate_sha256']!=identity['summary']['candidate_sha256']:
            raise RuntimeError('Archived Heavy candidate digest changed')
        return {**checkpoint_size(service.root/'checkpoints.sqlite3'), **measure_candidate(service,owner,task),
                'backup':backup_sample(service,Path(restored['chat_store_path']),output/'heavy-backup',owner,task)}
    finally:
        service.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tasks',type=int,choices=range(1,10),default=6)
    parser.add_argument('--heavy-bundle',type=Path)
    parser.add_argument('--heavy-candidate',type=Path)
    args = parser.parse_args()
    if bool(args.heavy_bundle) != bool(args.heavy_candidate):
        parser.error('Provide both archived Heavy arguments together')
    output = args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    rolling = rolling_samples(output,args.tasks)
    heavy = heavy_sample(output,args.heavy_bundle,args.heavy_candidate) if args.heavy_bundle else None
    report = {'passed':True,'rolling':rolling,'archived_heavy':heavy,'physical_generations':0,
              'scope':'Sequential confirmed FCFS runs and optional archived Heavy read/backup/restore on isolated state'}
    (output/'summary.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
