"""Compare reference-packed SQLite checkpoints with actual archives and FCFS recovery."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langgraph.checkpoint.sqlite import SqliteSaver
from harness.state_backup import create_backup, restore_backup
from railway_agent.orchestration.rolling_execution import RollingExecution
from scripts.checkpoint_reference_store import ReferenceSaver, convert_copy, isolated_reference_runtime
from scripts.measure_checkpoint_storage import measure_call, measure_reads, service_for
from web.conversation_store import ConversationStore


def open_copy(bundle, root):
    paths = restore_backup(bundle, root)
    return service_for(Path(paths['harness_state_dir'])), Path(paths['chat_store_path'])


def bytes_on_disk(path):
    wal = path.with_name(path.name+'-wal')
    return path.stat().st_size + (wal.stat().st_size if wal.exists() else 0)


def evidence(service, owner, ids, *, handoff):
    records = []
    for task_id in ids:
        candidate = service.candidate_record(owner,task_id)
        task = candidate['task']
        _, _, view = service.execution(owner,task_id)
        records.append((task['summary']['candidate_sha256'],view,
                        service.handoff(owner,task_id,full=True) if handoff else None,
                        service.handoff(owner,task_id) if handoff else None))
    return records


def archived_profile(root, bundle, filename, owner, ids=None, *, handoff=False):
    original, original_chat = open_copy(bundle, root/'baseline')
    packed, chat = open_copy(bundle, root/'prototype')
    db = packed.root/filename
    ids = ids or [task['id'] for task in original.store.list(owner)]
    baseline = evidence(original,owner,ids,handoff=handoff)
    original_db = original.root/filename
    source_bytes = bytes_on_disk(original_db)
    with closing(sqlite3.connect(original_db)) as connection:
        connection.execute('VACUUM')
        connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    original_bytes = bytes_on_disk(original_db)
    original_reads = measure_reads(lambda:original.candidate_record(owner,ids[-1]),count=5)
    _, baseline_backup_seconds = measure_call(lambda:create_backup(original.root,original_chat,root/'baseline-backup'))
    packing, pack_time = measure_call(lambda:convert_copy(db))
    with isolated_reference_runtime():
        checks = {'legacy_inline_rows_readable':evidence(original,owner,ids,handoff=handoff)==baseline,
                  'candidate_and_native_state_equal':evidence(packed,owner,ids,handoff=handoff)==baseline}
        reads = measure_reads(lambda:packed.candidate_record(owner,ids[-1]),count=5)
        manifest, backup_seconds = measure_call(lambda:create_backup(packed.root,chat,root/'prototype-backup'))
        (restored, _), restore_seconds = measure_call(lambda:open_copy(root/'prototype-backup',root/'prototype-restored'))
        checks['coordinated_restore_preserves_candidate_and_native_state'] = evidence(restored,owner,ids,handoff=handoff)==baseline
        checks['prototype_did_not_initialize_heavy'] = all(service._engine is None for service in (original,packed,restored))
        restored.close()
    original.close()
    packed.close()
    return {'checks':checks,'tasks_checked':len(ids),'source_bytes':source_bytes,
            'before_bytes':original_bytes,'prototype_bytes':bytes_on_disk(db),
            'pack_seconds':pack_time,'baseline_candidate_reads':original_reads,'prototype_candidate_reads':reads,
            'baseline_backup_seconds':baseline_backup_seconds,'backup_seconds':backup_seconds,'restore_seconds':restore_seconds,
            'backup_bundle_bytes':sum(item['bytes'] for item in manifest['members']), **packing}


def write_failure_checks(source, run_id, target):
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True,check_same_thread=False)) as db:
        saved = SqliteSaver(db).get_tuple({'configurable':{'thread_id':run_id,'checkpoint_ns':''}})
    with closing(sqlite3.connect(target)) as db:
        SqliteSaver(db).setup()
    convert_copy(target)
    with closing(sqlite3.connect(target)) as db:
        saver = ReferenceSaver(db)
        operations = {
            'checkpoints': lambda: saver.put(saved.config,saved.checkpoint,saved.metadata,{}),
            'writes': lambda: saver.put_writes(saved.config,[('outputs',saved.checkpoint['channel_values']['outputs'])],'validation-write'),
        }
        checks = {}
        for table, action in operations.items():
            db.execute(f"CREATE TRIGGER fail_{table} BEFORE INSERT ON {table} "
                       "WHEN EXISTS (SELECT 1 FROM karail_stage_artifacts) "
                       "BEGIN SELECT RAISE(ABORT,'controlled SQLite write failure'); END")
            try:
                action()
            except sqlite3.IntegrityError as error:
                count = db.execute('SELECT COUNT(*) FROM karail_stage_artifacts').fetchone()[0]
                checks[f'{table}_write_rolls_back_new_artifacts'] = ('controlled SQLite write failure' in str(error)
                    and count==0 and not db.in_transaction)
            else:
                checks[f'{table}_write_rolls_back_new_artifacts'] = False
        return checks


def resume_profile(root):
    owner = 'checkpoint-reference-validation'
    original = service_for(root/'paused-source')
    chat = root/'paused-conversations.sqlite3'
    ConversationStore(chat).create(owner)
    workspace = original.workspace()
    train = workspace.baseline['trains'][0]
    stop = train['schedule']['stops'][0]
    with patch.object(RollingExecution,'_rolling_solve',side_effect=RuntimeError('validation cut at L3 entry')):
        paused = workspace.submit_rolling(owner, {'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':2}, request_key='paused-rolling')
    if paused['state'] != 'recovery_pending':
        raise RuntimeError('The real rolling snapshot did not reach the validation cut')
    task = paused['id']
    create_backup(original.root,chat,root/'paused-bundle')
    baseline, _ = open_copy(root/'paused-bundle',root/'resume-baseline')
    packed, _ = open_copy(root/'paused-bundle',root/'resume-prototype')
    db = packed.root/'rolling_checkpoints.sqlite3'
    convert_copy(db)
    original_review = baseline.recovery(owner,task)
    original_view = baseline.execution(owner,task)[2]
    atomic = write_failure_checks(baseline.root/'rolling_checkpoints.sqlite3',paused['run_id'],root/'atomic-test.sqlite3')

    def continue_and_confirm(service):
        review = service.recovery(owner,task)
        result = service.resume(owner,task,expected_revision=review['revision'],expected_next_stage=review['expected_next_stage'])
        candidate = service.candidate_record(owner,task)['candidate']
        confirmed = service.workspace().confirm(owner,task,expected_revision=result['revision'],
            candidate_sha256=result['summary']['candidate_sha256'],command_key='confirm-resumed')
        return result, candidate, confirmed

    with patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('Saved snapshot replayed')):
        plain, plain_seconds = measure_call(lambda:continue_and_confirm(baseline))
        with isolated_reference_runtime():
            checks = {'same_recovery_summary':packed.recovery(owner,task)==original_review,
                      'same_saved_snapshot':packed.execution(owner,task)[2]==original_view, **atomic}
            referenced, ref_seconds = measure_call(lambda:continue_and_confirm(packed))
            checks.update(same_resumed_candidate_digest=plain[0]['summary']['candidate_sha256']==referenced[0]['summary']['candidate_sha256'],
                          same_committed_timetable=plain[2]['payload']==referenced[2]['payload'],
                          native_receipt_complete=referenced[2]['checkpoint_acknowledged'] and packed.execution(owner,task)[2].execution_done)
            with closing(sqlite3.connect(db)) as connection:
                artifact = connection.execute('SELECT digest,content FROM karail_stage_artifacts ORDER BY LENGTH(content) DESC LIMIT 1').fetchone()
                with connection:
                    connection.execute('UPDATE karail_stage_artifacts SET content=? WHERE digest=?', (b'corrupted',artifact[0]))
                try:
                    try:
                        packed.candidate_record(owner,task)
                    except ValueError as error:
                        checks['corrupted_reference_rejected'] = 'invalid checkpoint stage artifact' in str(error)
                    else:
                        checks['corrupted_reference_rejected'] = False
                finally:
                    with connection:
                        connection.execute('UPDATE karail_stage_artifacts SET content=? WHERE digest=?', (artifact[1],artifact[0]))
    for service in (original,baseline,packed):
        service.close()
    return {'checks':checks,'baseline_resume_and_confirm_seconds':plain_seconds,
            'prototype_resume_and_confirm_seconds':ref_seconds, 'resume_node':original_review['expected_next_stage']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output','rolling-bundle','heavy-bundle','heavy-candidate'):
        parser.add_argument('--'+name,type=Path,required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    source = json.loads(args.heavy_candidate.read_text(encoding='utf-8'))['task']
    report = {'scope':'Isolated reference experiment on actual archived graphs and real FCFS checkpoint recovery',
              'physical_model_calls':0}
    try:
        with TemporaryDirectory(prefix='isolated-',dir=root) as temp:
            work = Path(temp).resolve()
            report['rolling'] = archived_profile(work/'rolling',args.rolling_bundle,'rolling_checkpoints.sqlite3','checkpoint-storage-validation')
            report['heavy'] = archived_profile(work/'heavy',args.heavy_bundle,'checkpoints.sqlite3',source['owner'],[source['id']],handoff=True)
            report['actual_resume'] = resume_profile(work/'recovery')
        report['passed'] = all(all(report[key]['checks'].values()) for key in ('rolling','heavy','actual_resume'))
    except Exception as error:
        report.update(passed=False,error=repr(error))
        raise
    finally:
        (root/'summary.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
