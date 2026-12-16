"""Coordinated product SQLite snapshots; restoration never overwrites live state."""
from contextlib import ExitStack,closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time

from .ownership import WorkspaceLock
from .schema import sqlite_snapshot,validate_schema,TASK_SCHEMA_VERSION,CHAT_SCHEMA_VERSION,SERVICE_SCHEMA_VERSION

MEMBERS={'tasks.sqlite3':'tasks','conversations.sqlite3':'conversations',
    'checkpoints.sqlite3':'heavy_checkpoints','rolling_checkpoints.sqlite3':'rolling_checkpoints',
    'manual_checkpoints.sqlite3':'manual_checkpoints','service_observations.sqlite3':'service_observations'}
CHECKPOINT_MEMBERS = {name for name, role in MEMBERS.items() if role.endswith('_checkpoints')}


def fingerprint(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()


def _database(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,isolation_level=None,timeout=1)


def _required_checkpoints(db):
    required={}
    rows = db.execute("""SELECT t.run_id,t.state,t.summary,EXISTS(
        SELECT 1 FROM task_events e WHERE e.task_id=t.id AND e.run_id=t.run_id AND e.kind='stage'
        ) FROM tasks t WHERE t.run_id IS NOT NULL""")
    for run_id,state,encoded,has_stage_events in rows:
        summary=json.loads(encoded);name=summary.get('checkpoint')
        if has_stage_events or (name and (summary.get('candidate_sha256') or summary.get('persisted_stages') or
                                          state in ('needs_input','needs_manual','awaiting_confirmation'))):
            if name not in CHECKPOINT_MEMBERS:
                raise ValueError('任务引用未登记的检查点成员')
            required.setdefault(name, set()).add(run_id)
    return required


def create_backup(state_dir,chat_db,destination):
    state_dir,chat_db,destination=map(lambda value:Path(value).resolve(),(state_dir,chat_db,destination))
    sources={name:chat_db if name=='conversations.sqlite3' else state_dir/name for name in MEMBERS}
    if not sources['tasks.sqlite3'].is_file() or not chat_db.is_file():raise ValueError('须同时提供已有任务库和会话库')
    if destination.exists() or destination==state_dir or destination==chat_db.parent:raise ValueError('备份目标须为全新独立目录')
    present={name:path for name,path in sources.items() if path.is_file()}
    if len(set(present.values()))!=len(present):raise ValueError('状态库成员不得指向同一文件')
    with ExitStack() as stack:
        # Freeze task transitions before checking execution positions. New claims
        # cannot race the snapshot; lock acquisition is non-blocking for workers.
        tasks=stack.enter_context(closing(_database(sources['tasks.sqlite3'])))
        tasks.execute('BEGIN IMMEDIATE')
        task_tables={row[0] for row in tasks.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'task_commands' in task_tables and tasks.execute("SELECT 1 FROM task_commands WHERE state IN ('queued','running') LIMIT 1").fetchone():
            raise RuntimeError('存在未结束后台命令；请等待结束或先核对中断状态再备份')
        if not _required_checkpoints(tasks).keys()<=present.keys():raise ValueError('任务引用的检查点数据库缺失，拒绝不完整备份')
        for row in tasks.execute('SELECT id FROM workspaces ORDER BY id'):
            stack.enter_context(WorkspaceLock(state_dir/'locks',row[0]).hold())
        connections={'tasks.sqlite3':tasks}
        for name,path in present.items():
            if name=='tasks.sqlite3':continue
            db=stack.enter_context(closing(_database(path)));db.execute('BEGIN IMMEDIATE');connections[name]=db
        if connections['conversations.sqlite3'].execute("SELECT 1 FROM turns WHERE state='running' LIMIT 1").fetchone():
            raise RuntimeError('存在未结束会话请求；请结束请求或重启核对后再备份')
        chat_tables={row[0] for row in connections['conversations.sqlite3'].execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'operations' in chat_tables and connections['conversations.sqlite3'].execute("SELECT 1 FROM operations WHERE state='running' LIMIT 1").fetchone():
            raise RuntimeError('存在未结束调试操作；请结束操作或重启核对后再备份')
        if 'service_observations.sqlite3' in connections and connections['service_observations.sqlite3'].execute(
                "SELECT 1 FROM service_requests WHERE state='running' LIMIT 1").fetchone():
            raise RuntimeError('存在未结束服务调用；请结束调用或核对中断记录后再备份')
        manifest={'contract_version':'karail_state_backup_v1','created':time.time(),'complete':False,
            'members':[],'missing_optional':[name for name in MEMBERS if name not in present],
            'snapshot_position':{'last_task_event_seq':tasks.execute('SELECT COALESCE(MAX(seq),0) FROM task_events').fetchone()[0],
                'workspaces':dict(tasks.execute('SELECT id,version FROM workspaces'))},
            'restore_policy':'new_directory_explicit_recovery_only'}
        destination.mkdir(parents=True,exist_ok=False)
        for name,path in present.items():
            target=destination/name
            sqlite_snapshot(path,target)
            manifest['members'].append({'name':name,'role':MEMBERS[name],
                'schema_version':connections[name].execute('PRAGMA user_version').fetchone()[0],
                'bytes':target.stat().st_size,'sha256':fingerprint(target)})
        manifest['complete']=True
        _verify_members(destination,manifest)
        (destination/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    verify_backup(destination)
    return manifest


def verify_backup(bundle):
    bundle=Path(bundle).resolve()
    manifest=json.loads((bundle/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('contract_version')!='karail_state_backup_v1' or manifest.get('complete') is not True:
        raise ValueError('备份契约不匹配或未完成')
    _verify_members(bundle,manifest)
    return manifest


def _verify_members(bundle,manifest):
    seen=set()
    required_checkpoints={}
    native_checkpoints={}
    for row in manifest['members']:
        name=row['name'];path=(bundle/name).resolve()
        if name not in MEMBERS or name in seen or path.parent!=bundle or row['role']!=MEMBERS[name]:
            raise ValueError('备份成员不在允许范围或重复')
        seen.add(name)
        if not path.is_file() or path.stat().st_size!=row['bytes'] or fingerprint(path)!=row['sha256']:
            raise ValueError('备份成员摘要不一致: '+name)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('备份数据库完整性检查失败: '+name)
            version=db.execute('PRAGMA user_version').fetchone()[0]
            if version!=row['schema_version']:raise ValueError('备份数据库版本与清单不符')
            limit={'tasks':TASK_SCHEMA_VERSION,'conversations':CHAT_SCHEMA_VERSION,
                   'service_observations':SERVICE_SCHEMA_VERSION}.get(row['role'])
            if limit is not None and not 0<=version<=limit:raise ValueError('备份数据库版本不受支持')
            if limit is not None and version==limit:validate_schema(db,row['role'])
            if row['role']=='tasks':required_checkpoints=_required_checkpoints(db)
            tables={item[0] for item in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if name in CHECKPOINT_MEMBERS and {'checkpoints','writes'}<=tables:
                from .checkpoint_references import verify_checkpoint_references
                verify_checkpoint_references(db)
                native_checkpoints[name] = {row[0] for row in db.execute(
                    "SELECT DISTINCT thread_id FROM checkpoints WHERE checkpoint_ns=''")}
            required={'tasks','workspaces','task_runs','task_events'} if row['role']=='tasks' else {'conversations','turns'} if row['role']=='conversations' else set()
            if not required<=tables:raise ValueError('备份成员与数据库角色不符')
    if not {'tasks.sqlite3','conversations.sqlite3'}<=seen:raise ValueError('备份缺少任务或会话库')
    if any(not run_ids <= native_checkpoints.get(name, set()) for name, run_ids in required_checkpoints.items()):
        raise ValueError('备份缺少任务引用的有效原生检查点库或执行线程')


def restore_backup(bundle,destination,*,inline_checkpoints=False):
    bundle,destination=Path(bundle).resolve(),Path(destination).resolve()
    manifest=verify_backup(bundle)
    if destination.exists() or destination.is_relative_to(bundle):raise ValueError('恢复目标须为备份外的全新目录')
    destination.mkdir(parents=True,exist_ok=False);state=destination/'harness';state.mkdir()
    inlined={}
    for row in manifest['members']:
        target=(destination if row['name']=='conversations.sqlite3' else state)/row['name']
        shutil.copyfile(bundle/row['name'],target)
        if fingerprint(target)!=row['sha256']:raise ValueError('恢复后的数据库摘要不一致')
        if inline_checkpoints and row['name'] in CHECKPOINT_MEMBERS:
            from .checkpoint_references import materialize_checkpoint_copy
            count=materialize_checkpoint_copy(target)
            inlined[row['name']]={'rows_materialized':count,'sha256':fingerprint(target)}
    receipt={'contract_version':'karail_state_restore_v1','harness_state_dir':str(state),
        'chat_store_path':str(destination/'conversations.sqlite3'),'automatic_continue':False,
        'source_manifest_sha256':fingerprint(bundle/'manifest.json')}
    if inline_checkpoints:receipt['inline_checkpoints']=inlined
    (destination/'restore_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return receipt
