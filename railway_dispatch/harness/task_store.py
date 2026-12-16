"""Durable business tasks/events, separate from conversations and graph checkpoints."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .contracts import ExecutionIdentity, TaskConflict
from .serialization import portable_copy, storage_json

# Compatibility for callers of the former private encoder.
_json = storage_json


@dataclass(frozen=True)
class TaskLease:
    identity: ExecutionIdentity
    workspace_id: str
    token: str
    request: dict


@dataclass(frozen=True)
class QueueHead:
    workspace_id: str
    task_id: str
    revision: int


class TaskStore:
    """Host supplies verified owner/session identifiers; this is not a login service."""
    def __init__(self, path):
        from .schema import ensure_schema,SchemaError
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        try:
            with self._db() as db:ensure_schema(db,'tasks')
        except SchemaError as error:raise TaskConflict(str(error)) from error

    @contextmanager
    def _db(self, *, write=False):
        db = sqlite3.connect(str(self.path), timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _event(db, task_id, run_id, kind, payload):
        db.execute('INSERT INTO task_events(task_id,run_id,kind,payload,created) VALUES(?,?,?,?,?)',
                   (task_id, run_id, kind, storage_json(payload), time.time()))

    def register_workspace(self, workspace_id, version):
        if not all(isinstance(value, str) and value.strip() for value in (workspace_id, version)):
            raise ValueError('Workspace identity/version required')
        with self._db(write=True) as db:
            row = db.execute('SELECT version FROM workspaces WHERE id=?', (workspace_id,)).fetchone()
            if row is not None and row['version'] != version:
                raise TaskConflict('Workspace version change requires an effective-graph commit')
            db.execute('INSERT OR IGNORE INTO workspaces(id,version) VALUES(?,?)', (workspace_id, version))

    def enqueue(self, *, owner, session_id, workspace_id, request_key, request):
        if not all(isinstance(value, str) and value.strip() for value in (owner, session_id, workspace_id, request_key)):
            raise ValueError('Owner, session, workspace and request key required')
        request_json = storage_json(request)
        if not isinstance(request, dict) or not isinstance(request.get('user_input'), str) or not request['user_input'].strip():
            raise ValueError('A nonempty task user_input is required')
        with self._db(write=True) as db:
            existing = db.execute('SELECT * FROM tasks WHERE owner=? AND request_key=?', (owner, request_key)).fetchone()
            if existing is not None:
                original=db.execute("SELECT request FROM task_inputs WHERE task_id=? AND version='1'",(existing['id'],)).fetchone()
                original_request=original['request'] if original is not None else existing['request']
                if (storage_json(json.loads(original_request)), existing['session_id'], existing['workspace_id']) != (request_json, session_id, workspace_id):
                    raise TaskConflict('Request key reused with different task input')
                return existing['id']
            task_id, now = 'task_' + uuid.uuid4().hex, time.time()
            db.execute('''INSERT INTO tasks(id,owner,session_id,workspace_id,request_key,request,state,
                          input_version,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                       (task_id, owner, session_id, workspace_id, request_key, request_json, 'queued', '1', now, now))
            self._event(db, task_id, None, 'task_queued', {'session_id': session_id, 'workspace_id': workspace_id})
            db.execute('INSERT INTO task_inputs VALUES(?,?,?,?,?)',(task_id,'1',request_json,'original',now))
            return task_id

    def record_start_failure(self, owner, task_id):
        """Keep an accepted queued task visible when its local worker fails."""
        notice = {'code': 'worker_start_failed', 'retry_action': 'activate',
                  'message': '后台线程启动未确认；任务已保留，可显式启动后台执行'}
        with self._db(write=True) as db:
            row = self._owned(db, owner, task_id)
            if row['state'] != 'queued':
                return
            summary = json.loads(row['summary'])
            if summary.get('execution_notice') == notice:
                return
            summary['execution_notice'] = notice
            db.execute('UPDATE tasks SET summary=?,revision=revision+1,updated=? WHERE id=?',
                       (storage_json(summary), time.time(), task_id))
            self._event(db, task_id, None, 'worker_start_failed', notice)

    def approve_queued_start(self, owner, task_id, *, expected_revision):
        """Record explicit cold-queue approval without claiming a running lease."""
        with self._db(write=True) as db:
            row=self._owned(db,owner,task_id)
            if (isinstance(expected_revision,bool) or not isinstance(expected_revision,int)
                    or row['revision']!=expected_revision or row['state']!='queued'):
                raise TaskConflict('排队恢复摘要已变化，请重新核对任务修订号')
            db.execute('UPDATE tasks SET revision=revision+1,updated=? WHERE id=?',(time.time(),task_id))
            self._event(db,task_id,None,'queue_start_reviewed',{'reviewed_revision':expected_revision,
                'input_version':row['input_version'],'execution_basis':'latest_committed_workspace_at_claim'})

    def revise_waiting(self,guard,*,owner,task_id,expected_revision,request,reason):
        guard.assert_held(guard.workspace_id)
        if not isinstance(request.get('user_input'),str) or not request['user_input'].strip():
            raise ValueError('非空原始补充／纠正文本必需')
        with self._db(write=True) as db:
            task=self._owned(db,owner,task_id)
            workspace=db.execute('SELECT * FROM workspaces WHERE id=?',(guard.workspace_id,)).fetchone()
            if (task['workspace_id']!=guard.workspace_id or workspace['active_task']!=task_id
                    or task['state'] not in ('needs_input','needs_manual','awaiting_confirmation')
                    or task['revision']!=expected_revision or task['lease_token'] is not None):
                raise TaskConflict('只可修订已停止计算且正在等待人工的当前任务；请刷新或显式停止运行')
            db.execute('INSERT OR IGNORE INTO task_inputs VALUES(?,?,?,?,?)',
                (task_id,task['input_version'],task['request'],'original_import',task['created']))
            version=str(int(task['input_version'])+1)
            db.execute('INSERT INTO task_inputs VALUES(?,?,?,?,?)',(task_id,version,storage_json(request),reason,time.time()))
            if task['run_id']:
                db.execute("UPDATE task_runs SET state='superseded',updated=? WHERE id=?",(time.time(),task['run_id']))
            db.execute("UPDATE tasks SET state='queued',request=?,input_version=?,run_id=NULL,workspace_version=NULL,summary='{}',revision=revision+1,updated=? WHERE id=?",
                (storage_json(request),version,time.time(),task_id))
            db.execute('UPDATE workspaces SET active_task=NULL WHERE id=?',(guard.workspace_id,))
            self._event(db,task_id,task['run_id'],'task_input_revised',{'prior_input_version':task['input_version'],
                'input_version':version,'reason':reason})

    @staticmethod
    def _owned(db, owner, task_id):
        row = db.execute('SELECT * FROM tasks WHERE id=? AND owner=?', (task_id, owner)).fetchone()
        if row is None:
            raise KeyError('Task not found for this owner')
        return row

    @staticmethod
    def _view(row, db=None):
        # Execution fencing tokens are internal, never exposed by query methods.
        result = {key: json.loads(row[key]) if key in ('request', 'summary') else row[key]
                for key in row.keys() if key not in ('lease_token', 'worker_id', 'request_key')}
        if db is not None:
            correction = db.execute("SELECT id,request,created FROM task_corrections WHERE task_id=? AND state='pending'",(row['id'],)).fetchone()
            if correction:
                result['pending_correction'] = {**dict(correction),'request':json.loads(correction['request'])}
        return result

    def read(self, owner, task_id):
        with self._db() as db:
            return self._view(self._owned(db, owner, task_id),db)

    def inputs(self,owner,task_id):
        with self._db() as db:
            self._owned(db,owner,task_id)
            return [dict(row,request=json.loads(row['request'])) for row in db.execute(
                'SELECT version,request,reason,created FROM task_inputs WHERE task_id=? ORDER BY CAST(version AS INTEGER)',
                (task_id,)).fetchall()]

    def run_history(self, owner, task_id, *, run_id=None, request_kind=None, limit=50):
        """Owned execution identities and immutable input versions, never leases."""
        if request_kind not in (None, 'dispatch'):
            raise ValueError('未知执行历史类型')
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError('执行历史条数须为1至50的整数')
        with self._db() as db:
            self._owned(db, owner, task_id)
            rows = db.execute('''SELECT r.*,i.request FROM task_runs r
                LEFT JOIN task_inputs i ON i.task_id=r.task_id AND i.version=r.input_version
                WHERE r.task_id=? AND (? IS NULL OR r.id=?)
                AND (? IS NULL OR (i.request IS NOT NULL
                    AND json_extract(i.request,'$.manual_proposal') IS NULL
                    AND json_type(i.request,'$.rolling_request') IS NULL))
                ORDER BY r.created DESC,r.rowid DESC LIMIT ?''',
                (task_id, run_id, run_id, request_kind, limit)).fetchall()
        if run_id is not None and not rows:
            raise KeyError('执行记录不存在或不属于此任务')
        return [dict(row, request=json.loads(row['request']) if row['request'] else None) for row in rows]

    def task_index(self, owner, *, session_id=None):
        """List identities needed for polling and abandoned-run checks, in queue order."""
        with self._db() as db:
            rows = db.execute('''SELECT id, workspace_id, state FROM tasks
                                 WHERE owner=? AND (? IS NULL OR session_id=?)
                                 ORDER BY rowid''', (owner, session_id, session_id))
            return [dict(row) for row in rows]

    def list(self, owner, *, session_id=None):
        with self._db() as db:
            rows = db.execute('''SELECT * FROM tasks WHERE owner=? AND (? IS NULL OR session_id=?)
                                 ORDER BY rowid''', (owner, session_id, session_id)).fetchall()
            return [self._view(row,db) for row in rows]

    def request_correction(self, *, owner, task_id, expected_revision, request, command_key):
        if isinstance(expected_revision,bool) or not isinstance(expected_revision,int):
            raise ValueError('纠正命令须提供整数修订号')
        if not isinstance(command_key,str) or not command_key.strip():
            raise ValueError('纠正命令须提供幂等标识')
        payload = storage_json(request)
        with self._db(write=True) as db:
            row = self._owned(db,owner,task_id)
            prior = db.execute('SELECT * FROM task_corrections WHERE owner=? AND command_key=?',(owner,command_key)).fetchone()
            if prior:
                if prior['task_id']!=task_id or prior['request']!=payload:
                    raise TaskConflict('纠正命令标识已用于其他内容')
                return self._view(row,db)
            if (row['state']!='running' or row['revision']!=expected_revision
                    or row['lease_token'] is None or 'rolling_request' in json.loads(row['request'])):
                raise TaskConflict('仅可纠正修订号匹配的运行中Heavy任务')
            if not isinstance(request.get('user_input'),str) or not request['user_input'].strip():
                raise ValueError('纠正原文不能为空')
            identifier = 'correction_'+uuid.uuid4().hex
            db.execute('INSERT INTO task_corrections VALUES(?,?,?,?,?,?,?,?,?,?)',
                (identifier,task_id,owner,command_key,expected_revision,row['input_version'],payload,'pending',None,time.time()))
            db.execute("UPDATE tasks SET state='stop_requested',revision=revision+1,updated=? WHERE id=?",(time.time(),task_id))
            self._event(db,task_id,row['run_id'],'correction_requested',{'correction_id':identifier,
                'base_input_version':row['input_version'],'user_input':request['user_input']})
            return self._view(self._owned(db,owner,task_id),db)

    def correction_receipt(self, owner, task_id, command_key):
        with self._db() as db:
            self._owned(db,owner,task_id)
            row=db.execute('SELECT * FROM task_corrections WHERE owner=? AND command_key=?',(owner,command_key)).fetchone()
            if row is None:return None
            if row['task_id']!=task_id:raise TaskConflict('纠正命令标识属于其他任务')
            return dict(row,request=json.loads(row['request']))

    def _apply_pending_correction(self, db, row, summary, revision_context=None):
        correction = db.execute("SELECT * FROM task_corrections WHERE task_id=? AND state='pending'",(row['id'],)).fetchone()
        if correction is None:return False
        if correction['base_input_version']!=row['input_version']:
            raise TaskConflict('待应用纠正与任务输入版本不一致')
        request = json.loads(correction['request'])
        if revision_context and revision_context.get('previous_accident_card'):
            request['previous_accident_card'] = revision_context['previous_accident_card']
        db.execute('INSERT OR IGNORE INTO task_inputs VALUES(?,?,?,?,?)',
            (row['id'],row['input_version'],row['request'],'original_import',row['created']))
        version = str(int(row['input_version'])+1)
        db.execute('INSERT INTO task_inputs VALUES(?,?,?,?,?)',
            (row['id'],version,storage_json(request),'running_human_correction',time.time()))
        db.execute("UPDATE task_runs SET state='superseded',updated=? WHERE id=?",(time.time(),row['run_id']))
        self._event(db,row['id'],row['run_id'],'run_superseded',{'correction_id':correction['id'],
            'summary':portable_copy(summary),'prior_input_version':row['input_version']})
        db.execute("UPDATE tasks SET state='queued',request=?,input_version=?,run_id=NULL,workspace_version=NULL,lease_token=NULL,worker_id=NULL,summary='{}',revision=revision+1,updated=? WHERE id=?",
            (storage_json(request),version,time.time(),row['id']))
        db.execute("UPDATE task_corrections SET state='applied',applied_input_version=? WHERE id=?",(version,correction['id']))
        db.execute('UPDATE workspaces SET active_task=NULL WHERE active_task=?',(row['id'],))
        self._event(db,row['id'],row['run_id'],'correction_applied',{'correction_id':correction['id'],'input_version':version})
        return True

    def apply_recovered_correction(self, guard, *, owner, task_id, expected_revision,revision_context=None):
        guard.assert_held(guard.workspace_id)
        with self._db(write=True) as db:
            row = self._owned(db,owner,task_id)
            if isinstance(expected_revision,bool) or not isinstance(expected_revision,int) or row['revision']!=expected_revision:
                raise TaskConflict('纠正恢复摘要已变化，请重新核对')
            workspace=db.execute('SELECT * FROM workspaces WHERE id=?',(guard.workspace_id,)).fetchone()
            if row['workspace_id']!=guard.workspace_id or row['state']!='recovery_pending' or row['lease_token'] is not None:
                raise TaskConflict('纠正恢复须先核对无运行者的恢复状态')
            if workspace['active_task']!=task_id or workspace['version']!=row['workspace_version']:
                raise TaskConflict('纠正恢复的工作区或输入版本已变化')
            if not self._apply_pending_correction(db,row,json.loads(row['summary']),revision_context):
                raise TaskConflict('没有待应用纠正')
            self._event(db,task_id,row['run_id'],'correction_recovery_approved',{'reviewed_revision':expected_revision})
            return QueueHead(guard.workspace_id, task_id, row['revision'] + 1)

    def events(self, owner, task_id, *, after=0, limit=200):
        # SQLite INTEGER parameters are signed 64-bit values.
        if (isinstance(after, bool) or not isinstance(after, int) or not 0 <= after < 2**63
                or isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000):
            raise ValueError('Invalid event cursor/limit')
        with self._db() as db:
            self._owned(db, owner, task_id)
            rows = db.execute('SELECT * FROM task_events WHERE task_id=? AND seq>? ORDER BY seq LIMIT ?',
                              (task_id, after, limit)).fetchall()
            return [dict(row, payload=json.loads(row['payload'])) for row in rows]

    def model_usage(self,owner,task_id):
        from .model_usage import summarize_model_events
        with self._db() as db:
            self._owned(db,owner,task_id)
            rows=db.execute("SELECT run_id,payload FROM task_events WHERE task_id=? AND kind='model' ORDER BY seq",(task_id,)).fetchall()
            return summarize_model_events([{'run_id':row['run_id'],'payload':json.loads(row['payload'])} for row in rows])

    def tool_audit(self,owner,task_id):
        from .tool_audit import summarize_tool_events
        with self._db() as db:
            self._owned(db,owner,task_id)
            rows=db.execute("SELECT run_id,payload FROM task_events WHERE task_id=? AND kind='tool' ORDER BY seq",(task_id,)).fetchall()
            return summarize_tool_events([{'run_id':row['run_id'],'payload':json.loads(row['payload'])} for row in rows])

    def recover_abandoned(self, guard):
        """Only after acquiring the OS lock, proving no older executor still owns it."""
        guard.assert_held(guard.workspace_id)
        with self._db(write=True) as db:
            row = db.execute('''SELECT t.* FROM tasks t JOIN workspaces w ON w.active_task=t.id
                                WHERE w.id=?''', (guard.workspace_id,)).fetchone()
            if row is None or row['state'] not in ('running', 'stop_requested'):
                return False
            if row['state'] == 'stop_requested' and not db.execute(
                    "SELECT 1 FROM task_corrections WHERE task_id=? AND state='pending'", (row['id'],)).fetchone():
                now = time.time()
                db.execute("UPDATE tasks SET state='terminated',lease_token=NULL,worker_id=NULL,revision=revision+1,updated=? WHERE id=?",
                           (now, row['id']))
                db.execute("UPDATE task_runs SET state='terminated',updated=? WHERE id=?", (now, row['run_id']))
                db.execute('UPDATE workspaces SET active_task=NULL WHERE id=?', (guard.workspace_id,))
                self._event(db, row['id'], row['run_id'], 'task_terminated', {'reason': 'owner_released_after_explicit_stop'})
                return True
            db.execute("UPDATE tasks SET state='recovery_pending',lease_token=NULL,worker_id=NULL,revision=revision+1,updated=? WHERE id=?",
                       (time.time(), row['id']))
            db.execute("UPDATE task_runs SET state='interrupted',updated=? WHERE id=?", (time.time(), row['run_id']))
            self._event(db, row['id'], row['run_id'], 'recovery_required', {'prior_state': row['state'], 'reason': 'Previous executor no longer owns OS lock'})
            return True

    def has_stage_events(self, identity):
        with self._db() as db:
            return db.execute("SELECT 1 FROM task_events WHERE task_id=? AND run_id=? AND kind='stage' LIMIT 1",
                              (identity.task_id, identity.run_id)).fetchone() is not None

    def queued_task_ids(self):
        """Snapshot the queued tasks present when a local service starts."""
        with self._db() as db:
            return {row['id'] for row in db.execute("SELECT id FROM tasks WHERE state='queued'")}

    def ready_queue_heads(self):
        """One FIFO head per free workspace, ordered by task insertion."""
        with self._db() as db:
            rows = db.execute('''SELECT w.id AS workspace_id, t.id AS task_id, t.revision
                FROM workspaces w JOIN tasks t ON t.rowid = (
                    SELECT q.rowid FROM tasks q WHERE q.workspace_id=w.id AND q.state='queued'
                    ORDER BY q.rowid LIMIT 1
                ) WHERE w.active_task IS NULL ORDER BY t.rowid''').fetchall()
        return [QueueHead(row['workspace_id'], row['task_id'], row['revision']) for row in rows]

    def claim_next(self, guard, worker_id, *, request_kind=None, expected_head=None):
        """Claim the current head, optionally binding it to a prior admission check."""
        guard.assert_held(guard.workspace_id)
        if request_kind not in (None,'dispatch','rolling'):
            raise ValueError('Unknown task request kind')
        with self._db(write=True) as db:
            workspace = db.execute('SELECT * FROM workspaces WHERE id=?', (guard.workspace_id,)).fetchone()
            if workspace is None:
                raise KeyError('Unknown workspace')
            if workspace['active_task'] is not None:
                return None
            # Tasks are retained for audit. Their insertion order, not a wall-clock
            # timestamp that can move backwards, defines local FIFO admission.
            row = db.execute("SELECT * FROM tasks WHERE workspace_id=? AND state='queued' ORDER BY rowid LIMIT 1",
                             (guard.workspace_id,)).fetchone()
            if row is None:
                return None
            if expected_head is not None and expected_head != QueueHead(guard.workspace_id, row['id'], row['revision']):
                return None
            request = json.loads(row['request'])
            kind = 'rolling' if 'rolling_request' in request else 'dispatch'
            if request_kind is not None and kind != request_kind:
                return None  # Preserve FIFO; a worker cannot skip an unsupported head.
            run_id, token, now = 'run_' + uuid.uuid4().hex, uuid.uuid4().hex, time.time()
            db.execute("UPDATE tasks SET state='running',run_id=?,workspace_version=?,lease_token=?,worker_id=?,revision=revision+1,updated=? WHERE id=?",
                       (run_id, workspace['version'], token, worker_id, now, row['id']))
            db.execute('UPDATE workspaces SET active_task=? WHERE id=?', (row['id'], guard.workspace_id))
            db.execute('INSERT INTO task_runs VALUES(?,?,?,?,?,?,?)',
                       (run_id, row['id'], row['input_version'], workspace['version'], 'running', now, now))
            self._event(db, row['id'], run_id, 'run_started', {'workspace_version': workspace['version'], 'input_version': row['input_version']})
            return TaskLease(ExecutionIdentity(run_id, row['id'], row['input_version'], workspace['version']),
                             guard.workspace_id, token, request)

    @staticmethod
    def _leased(db, lease):
        row = db.execute('SELECT * FROM tasks WHERE id=?', (lease.identity.task_id,)).fetchone()
        if (row is None or row['lease_token'] != lease.token or row['run_id'] != lease.identity.run_id
                or row['state'] not in ('running', 'stop_requested')):
            raise TaskConflict('Stale or inactive execution lease')
        return row

    def record_event(self, lease, kind, payload):
        with self._db(write=True) as db:
            self._leased(db, lease)
            self._event(db, lease.identity.task_id, lease.identity.run_id, kind, payload)

    def set_execution_info(self, lease, summary):
        with self._db(write=True) as db:
            self._leased(db, lease)
            db.execute('UPDATE tasks SET summary=?,updated=? WHERE id=?',
                       (storage_json(summary), time.time(), lease.identity.task_id))
            self._event(db, lease.identity.task_id, lease.identity.run_id, 'run_configured', summary)

    def stop_requested(self, lease):
        with self._db() as db:
            return self._leased(db, lease)['state'] == 'stop_requested'

    def read_lease_pending(self, lease):
        with self._db() as db:
            self._leased(db,lease)
            return db.execute("SELECT 1 FROM task_corrections WHERE task_id=? AND state='pending'",(lease.identity.task_id,)).fetchone() is not None

    def lease_result(self, lease, *, allow_superseded=False):
        with self._db() as db:
            row = db.execute('SELECT * FROM tasks WHERE id=? AND run_id=?',
                             (lease.identity.task_id, lease.identity.run_id)).fetchone()
            if row is None:
                prior = db.execute("SELECT state FROM task_runs WHERE id=? AND task_id=?",(lease.identity.run_id,lease.identity.task_id)).fetchone()
                if not allow_superseded or prior is None or prior['state']!='superseded':
                    raise TaskConflict('Execution result no longer belongs to this task')
                row = db.execute('SELECT * FROM tasks WHERE id=?',(lease.identity.task_id,)).fetchone()
            return self._view(row,db)

    def request_stop(self, owner, task_id):
        with self._db(write=True) as db:
            row = self._owned(db, owner, task_id)
            pending = db.execute("UPDATE task_corrections SET state='canceled' WHERE task_id=? AND state='pending'",(task_id,))
            if pending.rowcount:
                self._event(db,task_id,row['run_id'],'correction_canceled',{'reason':'explicit_task_stop'})
            if row['state'] == 'terminated':
                return
            if row['state'] in ('running', 'stop_requested'):
                state = 'stop_requested'
            elif row['state'] in ('queued', 'needs_input', 'needs_manual', 'awaiting_confirmation', 'recovery_pending'):
                state = 'terminated'
                db.execute('UPDATE workspaces SET active_task=NULL WHERE active_task=?', (task_id,))
            else:
                raise TaskConflict('Task cannot be stopped in this state')
            db.execute('UPDATE tasks SET state=?,revision=revision+1,updated=? WHERE id=?', (state, time.time(), task_id))
            if state == 'terminated' and row['run_id'] is not None:
                db.execute("UPDATE task_runs SET state='terminated',updated=? WHERE id=?", (time.time(), row['run_id']))
            self._event(db, task_id, row['run_id'], 'stop_requested' if state == 'stop_requested' else 'task_terminated', {})

    def finish_run(self, guard, lease, state, summary, *, revision_context=None):
        guard.assert_held(lease.workspace_id)
        if state not in ('needs_input', 'needs_manual', 'awaiting_confirmation', 'recovery_pending'):
            raise ValueError('Run may only finish at an explicit waiting/recovery boundary')
        with self._db(write=True) as db:
            row = self._leased(db, lease)
            if row['state']=='stop_requested' and self._apply_pending_correction(db,row,summary,revision_context):
                return
            final_state = 'terminated' if row['state'] == 'stop_requested' else state
            db.execute('UPDATE tasks SET state=?,summary=?,lease_token=NULL,worker_id=NULL,revision=revision+1,updated=? WHERE id=?',
                       (final_state, storage_json(summary), time.time(), lease.identity.task_id))
            db.execute('UPDATE task_runs SET state=?,updated=? WHERE id=?', (final_state, time.time(), lease.identity.run_id))
            if final_state == 'terminated':
                db.execute('UPDATE workspaces SET active_task=NULL WHERE active_task=?', (lease.identity.task_id,))
            self._event(db, lease.identity.task_id, lease.identity.run_id, 'run_waiting' if final_state != 'terminated' else 'task_terminated',
                        {'state': final_state, 'summary': portable_copy(summary)})

    def resume_lease(self, guard, owner, task_id, worker_id, *,expected_revision):
        guard.assert_held(guard.workspace_id)
        with self._db(write=True) as db:
            row = self._owned(db, owner, task_id)
            if isinstance(expected_revision,bool) or not isinstance(expected_revision,int) or row['revision']!=expected_revision:
                raise TaskConflict('恢复摘要修订号已变化，请重新核对')
            workspace = db.execute('SELECT * FROM workspaces WHERE id=?', (guard.workspace_id,)).fetchone()
            if (row['workspace_id'] != guard.workspace_id or workspace['active_task'] != task_id
                    or row['state'] != 'recovery_pending' or row['lease_token'] is not None
                    or workspace['version'] != row['workspace_version']):
                raise TaskConflict('Explicit recovery requires matching workspace/version and inspected recovery state')
            token = uuid.uuid4().hex
            db.execute("UPDATE tasks SET state='running',lease_token=?,worker_id=?,revision=revision+1,updated=? WHERE id=?",
                       (token, worker_id, time.time(), task_id))
            db.execute("UPDATE task_runs SET state='running',updated=? WHERE id=?", (time.time(), row['run_id']))
            self._event(db, task_id, row['run_id'], 'recovery_continued', {'reviewed_revision':expected_revision})
            return TaskLease(ExecutionIdentity(row['run_id'], task_id, row['input_version'], row['workspace_version']),
                             guard.workspace_id, token, json.loads(row['request']))
