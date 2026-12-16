"""Exercise the optional rolling reference writer on real data and an actual process exit."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langgraph.checkpoint.sqlite import SqliteSaver
from config import DispatchEnvConfig
from harness.checkpoint_references import FORMAT
from harness.state_backup import create_backup, fingerprint, restore_backup
from harness.task_store import TaskStore
from railway_agent.orchestration.rolling_execution import RollingExecution
from scripts.measure_checkpoint_storage import service_for
from web.conversation_store import ConversationStore


OWNER = 'rolling-reference-pilot-validation'
EXIT = 73
FLAG = 'rolling_stage_references'


def set_references(enabled):
    return patch.dict(DispatchEnvConfig._load_config()['harness'], {FLAG:enabled})


def database_rows(root, run_id):
    path = root/'rolling_checkpoints.sqlite3'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return [(table,kind,hashlib.sha256(data).hexdigest())
                for table,column in (('checkpoints','checkpoint'),('writes','value'))
                for kind,data in db.execute(f'SELECT type,{column} FROM {table} WHERE thread_id=? ORDER BY rowid',(run_id,))]


def reference_count(rows):
    return sum(kind.startswith(FORMAT+':') for _,kind,_ in rows)


def event_form(workspace, index):
    train = workspace.baseline['trains'][0]
    schedule = workspace.read()['payload'].get('last_optimized_schedule') or {}
    stop = schedule.get(train['train_id'],train['schedule']['stops'])[index]
    return {'train_id':train['train_id'],'station_code':stop['station_code'],'time':stop['arrival_time'],'delay_minutes':2}


def confirm(service, task):
    return service.workspace().confirm(OWNER,task['id'],expected_revision=task['revision'],
        candidate_sha256=task['summary']['candidate_sha256'],command_key='pilot-confirm-'+task['id'])


def worker(root):
    record = TaskStore.record_event

    def stop_at_l3(store, lease, kind, payload):
        record(store,lease,kind,payload)
        if kind=='stage' and payload['stage']=='L3' and payload['status']=='running':
            (root/'exit.json').write_text(json.dumps({'pid':os.getpid(),'stage':'L3'}),encoding='utf-8')
            os._exit(EXIT)

    with set_references(True), patch.object(TaskStore,'record_event',stop_at_l3):
        service = service_for(root/'state')
        workspace = service.workspace()
        task_id = RollingExecution(workspace).enqueue(OWNER,event_form(workspace,1),request_key='reference-task')
        (root/'reference_task.txt').write_text(task_id,encoding='utf-8')
        service.run_once()
    raise RuntimeError('The child missed the actual L3 entry')


def verify_faults(work, good_bundle):
    missing = restore_backup(good_bundle,work/'missing-source')
    state = Path(missing['harness_state_dir'])
    with closing(sqlite3.connect(state/'rolling_checkpoints.sqlite3')) as db, db:
        db.execute('DELETE FROM karail_stage_artifacts')
    try:
        create_backup(state,missing['chat_store_path'],work/'must-not-back-up')
    except ValueError as error:
        missing_rejected = 'invalid checkpoint stage artifact' in str(error) and not (work/'must-not-back-up/manifest.json').exists()
    else:
        missing_rejected = False

    checks = {'backup_rejects_missing_artifact':missing_rejected}
    cases = {
        'damaged_artifact': ("UPDATE karail_stage_artifacts SET content=x'0001'", 'invalid checkpoint stage artifact'),
        'unknown_reference_version': ("UPDATE checkpoints SET type='karail_stage_refs_v99:msgpack' "
                                      "WHERE type GLOB 'karail_stage_refs_v1:*'", 'Unsupported checkpoint stage reference format'),
    }
    for name, (mutation, expected) in cases.items():
        bad = work/name
        shutil.copytree(good_bundle,bad)
        graph = bad/'rolling_checkpoints.sqlite3'
        with closing(sqlite3.connect(graph)) as db, db:
            db.execute(mutation)
        # Bypass the outer member hash check to exercise reference validation.
        manifest_file = bad/'manifest.json'
        manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
        member = next(row for row in manifest['members'] if row['name']==graph.name)
        member.update(bytes=graph.stat().st_size,sha256=fingerprint(graph))
        manifest_file.write_text(json.dumps(manifest),encoding='utf-8')
        target = work/('must-not-restore-'+name)
        try:
            restore_backup(bad,target,inline_checkpoints=True)
        except ValueError as error:
            checks['restore_rejects_'+name] = expected in str(error) and not target.exists()
        else:
            checks['restore_rejects_'+name] = False
    return checks


def inline_restore_cli(bundle, destination):
    result = subprocess.run([sys.executable,'-X','utf8','-B','-m','scripts.manage_harness_state','restore',
        '--bundle',str(bundle),'--destination',str(destination),'--inline-checkpoints'],
        capture_output=True,encoding='utf-8',timeout=120,check=True)
    return json.loads(result.stdout)


def verify_inline_rollback(work, bundle, restored, inline, paused, review, candidate_sha, expected_payload, legacy_rows):
    from harness.state_backup import verify_backup

    native = lambda conn, **_options: SqliteSaver(conn)
    task_id = paused['id']
    before = verify_backup(bundle)
    receipt = inline_restore_cli(bundle,work/'inline-paused')
    service = service_for(Path(receipt['harness_state_dir']))
    graph = service.root/'rolling_checkpoints.sqlite3'
    stats = receipt['inline_checkpoints'][graph.name]
    checks = {'inline_copy_keeps_source_bundle_and_legacy_rows':verify_backup(bundle)==before
              and database_rows(service.root,inline['run_id'])==legacy_rows,
              'inline_copy_has_native_rows_and_matches_receipt':stats['rows_materialized']>0
              and stats['sha256']==fingerprint(graph) and not reference_count(database_rows(service.root,paused['run_id']))}
    with set_references(False), patch('harness.checkpoint_references.ReferenceSaver',native), \
            patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('Snapshot replayed during inline rollback')):
        native_review = service.recovery(OWNER,task_id)
        result = service.resume(OWNER,task_id,expected_revision=native_review['revision'],
                                expected_next_stage=native_review['expected_next_stage'])
        committed = confirm(service,result)
        checks['stock_native_reader_resumes_and_confirms_from_inline_copy'] = (native_review==review
            and result['run_id']==paused['run_id'] and result['summary']['candidate_sha256']==candidate_sha
            and committed['payload']==expected_payload and committed['checkpoint_acknowledged'])
    service.close()

    # Also export a mixed database after confirmation, checking all historical
    # candidates and native receipts through the original serializer.
    final_bundle = work/'completed-bundle'
    create_backup(restored.root,work/'restored/conversations.sqlite3',final_bundle)
    final_receipt = inline_restore_cli(final_bundle,work/'inline-completed')
    history = service_for(Path(final_receipt['harness_state_dir']))
    records = restored.store.list(OWNER)
    with patch('harness.checkpoint_references.ReferenceSaver',native):
        checks['inline_copy_keeps_all_confirmed_history_and_effective_version'] = (
            history.workspace().read()==restored.workspace().read()
            and all(history.candidate_record(OWNER,row['id'])['task']['summary']['candidate_sha256']
                    == row['summary']['candidate_sha256'] and history.execution(OWNER,row['id'])[2].execution_done
                    for row in records))
    history.close()
    return checks


def run_pilot(work, log):
    state = work/'state'
    chat = work/'conversations.sqlite3'
    ConversationStore(chat).create(OWNER)
    with set_references(False):
        service = service_for(state)
        workspace = service.workspace()
        inline = workspace.submit_rolling(OWNER,event_form(workspace,0),request_key='legacy-inline')
        first_commit = confirm(service,inline)
        legacy_rows = database_rows(state,inline['run_id'])
        service.close(timeout=20)
    with log.open('w',encoding='utf-8') as stdout:
        child = subprocess.run([sys.executable,'-X','utf8','-B','-m','scripts.validate_rolling_reference_pilot',
            '--output',str(work),'--worker'],stdout=stdout,stderr=subprocess.STDOUT,timeout=120)
    if child.returncode != EXIT or not (work/'exit.json').is_file():
        raise RuntimeError('Actual rolling process did not exit at L3; see worker.log')
    task_id = (work/'reference_task.txt').read_text(encoding='utf-8')
    service = service_for(state)
    service.refresh(OWNER)
    paused = service.store.read(OWNER,task_id)
    before_rows = database_rows(state,paused['run_id'])
    bundle = work/'paused-bundle'
    create_backup(state,chat,bundle)
    restored = restore_backup(bundle,work/'restored')
    copy = service_for(Path(restored['harness_state_dir']))
    review = copy.recovery(OWNER,task_id)
    with set_references(True), patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('Snapshot replayed')):
        resumed = copy.resume(OWNER,task_id,expected_revision=review['revision'],expected_next_stage=review['expected_next_stage'])
    resumed_rows = database_rows(copy.root,paused['run_id'])
    candidate_sha = resumed['summary']['candidate_sha256']
    with set_references(False):
        off_restore = restore_backup(bundle,work/'off-before-recovery')
        off_copy = service_for(Path(off_restore['harness_state_dir']))
        off_review = off_copy.recovery(OWNER,task_id)
        with patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('Snapshot replayed after rollback')):
            off_resumed = off_copy.resume(OWNER,task_id,expected_revision=off_review['revision'],
                                          expected_next_stage=off_review['expected_next_stage'])
        off_rows = database_rows(off_copy.root,paused['run_id'])
        off_copy.close()
        second_commit = confirm(copy,resumed)
        after_off = database_rows(copy.root,paused['run_id'])
        workspace = copy.workspace()
        third = workspace.submit_rolling(OWNER,event_form(workspace,2),request_key='after-flag-off')
        third_commit = confirm(copy,third)
        checks = {'original_run_remains_inline_and_unchanged':bool(legacy_rows) and not reference_count(legacy_rows)
                  and database_rows(copy.root,inline['run_id'])==legacy_rows,
                  'actual_exit_saved_reference_snapshot':paused['state']=='recovery_pending' and paused['summary'][FLAG]
                  and reference_count(before_rows)>0,
                  'restore_keeps_exact_l3_boundary':review['expected_next_stage']=='L3' and review['persisted_stages']==['snapshot'],
                  'actual_fcfs_resumed_same_thread_with_reference_writes':resumed['state']=='awaiting_confirmation'
                  and resumed['run_id']==paused['run_id'] and reference_count(resumed_rows)>reference_count(before_rows),
                  'flag_off_also_resumes_the_paused_reference_thread':off_review==review
                  and off_resumed['state']=='awaiting_confirmation' and off_resumed['summary']['candidate_sha256']==candidate_sha
                  and len(off_rows)>len(before_rows) and reference_count(off_rows)==reference_count(before_rows),
                  'flag_off_acknowledges_without_new_references':second_commit['checkpoint_acknowledged']
                  and len(after_off)>len(resumed_rows) and reference_count(after_off)==reference_count(resumed_rows),
                  'after_rollback_new_task_is_inline':third_commit['checkpoint_acknowledged']
                  and not reference_count(database_rows(copy.root,third['run_id'])),
                  'mixed_history_is_readable_after_flag_off':copy.candidate_record(OWNER,task_id)['task']['summary']['candidate_sha256']==candidate_sha
                  and copy.candidate_record(OWNER,inline['id'])['task']['summary']['candidate_sha256']==inline['summary']['candidate_sha256'],
                  'rolling_versions_are_linked':paused['workspace_version']==first_commit['version']
                  and third['workspace_version']==second_commit['version']}
    checks.update(verify_faults(work,bundle))
    checks.update(verify_inline_rollback(work,bundle,copy,inline,paused,review,candidate_sha,
                                        second_commit['payload'],legacy_rows))
    service.close();copy.close()
    return {'passed':all(checks.values()),'checks':checks,'actual_process_exits':1,'physical_model_calls':0,
            'reference_rows_before_exit':reference_count(before_rows),'reference_rows_after_resume':reference_count(resumed_rows),
            'scope':'Production saver selection, actual snapshot and FCFS, isolated mixed-format databases'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.output.resolve()
    if args.worker:
        worker(root)
        return
    root.mkdir(parents=True,exist_ok=False)
    try:
        with TemporaryDirectory(prefix='isolated-',dir=root) as temporary:
            report = run_pilot(Path(temporary),root/'worker.log')
    except Exception as error:
        report = {'passed':False,'error':repr(error)}
        raise
    finally:
        (root/'summary.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
