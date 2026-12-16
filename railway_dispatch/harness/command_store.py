"""Owned, immutable command inputs and durable execution receipts."""
import json
import time

from .contracts import TaskConflict
from .serialization import storage_json


ACTIVE_COMMAND_STATES = ('queued', 'running')


class CommandStore:
    def __init__(self, tasks):
        self.tasks = tasks

    @staticmethod
    def _decode(row):
        return dict(row, payload=json.loads(row['payload']), result=json.loads(row['result']))

    def read(self, owner, identifier):
        with self.tasks._db() as db:
            row = db.execute('SELECT * FROM task_commands WHERE owner=? AND id=?', (owner, identifier)).fetchone()
        if row is None:
            raise KeyError('命令不存在或不属于当前客户端')
        return self._decode(row)

    def existing(self, owner, key, task_id, kind, payload):
        if not isinstance(key,str) or not key.strip() or len(key)>200:
            raise ValueError('后台命令须提供不超过200字符的幂等标识')
        with self.tasks._db() as db:
            row = db.execute('SELECT * FROM task_commands WHERE owner=? AND command_key=?', (owner, key)).fetchone()
        if row is None:
            return None
        if (row['task_id'], row['kind'], row['payload']) != (task_id, kind, storage_json(payload)):
            raise TaskConflict('命令标识已用于其他输入')
        return self._decode(row)

    def list(self, owner, task_id):
        self.tasks.read(owner, task_id)
        with self.tasks._db() as db:
            return [self._decode(row) for row in db.execute(
                'SELECT * FROM task_commands WHERE owner=? AND task_id=? ORDER BY created DESC LIMIT 50', (owner, task_id))]

    def enqueue(self, guard, *, identifier, owner, task_id, key, kind, payload, capacity):
        guard.assert_held(identifier)
        now = time.time()
        with self.tasks._db(write=True) as db:
            task = db.execute('SELECT * FROM tasks WHERE owner=? AND id=?', (owner, task_id)).fetchone()
            if task is None:
                raise KeyError('任务不存在或不属于当前客户端')
            if task['revision'] != payload['expected_revision']:
                raise TaskConflict('任务修订号已变化，请重新核对')
            if db.execute("SELECT COUNT(*) FROM task_commands WHERE state IN ('queued','running')").fetchone()[0] >= capacity:
                raise TaskConflict('后台命令容量已满，请等待或核对中断命令')
            if db.execute("SELECT 1 FROM task_commands WHERE task_id=? AND state IN ('queued','running')", (task_id,)).fetchone():
                raise TaskConflict('该任务已有未结束后台命令，请先查看结果')
            db.execute('''INSERT INTO task_commands(id,owner,task_id,command_key,kind,payload,state,created,updated)
                VALUES(?,?,?,?,?,?,'queued',?,?)''', (identifier, owner, task_id, key, kind, storage_json(payload), now, now))
            self.tasks._event(db, task_id, task['run_id'], 'command', {'command_id': identifier, 'kind': kind, 'state': 'queued'})
        return self.read(owner, identifier)

    def transition(self, guard, owner, identifier, state, *, result=None):
        guard.assert_held(identifier)
        allowed = {'running': ('queued',), 'completed': ('running',),
                   'failed': ('running',), 'interrupted': ACTIVE_COMMAND_STATES,'canceled':('queued',)}
        if state not in allowed:
            raise ValueError('未知命令状态')
        with self.tasks._db(write=True) as db:
            row = db.execute('SELECT * FROM task_commands WHERE owner=? AND id=?', (owner, identifier)).fetchone()
            if row is None:
                raise KeyError('命令不存在')
            if row['state'] not in allowed[state]:
                raise TaskConflict('命令状态已变化')
            db.execute('UPDATE task_commands SET state=?,result=?,revision=revision+1,updated=? WHERE id=?',
                       (state, storage_json(result or {}), time.time(), identifier))
            task = db.execute('SELECT run_id FROM tasks WHERE id=?', (row['task_id'],)).fetchone()
            self.tasks._event(db, row['task_id'], task['run_id'], 'command',
                             {'command_id': identifier, 'kind': row['kind'], 'state': state,'result':result or {}})
        return self.read(owner, identifier)

    def requeue(self,guard,owner,identifier,*,command_revision,task_revision,capacity):
        guard.assert_held(identifier)
        with self.tasks._db(write=True) as db:
            row=db.execute('SELECT * FROM task_commands WHERE owner=? AND id=?',(owner,identifier)).fetchone()
            if row is None:raise KeyError('命令不存在')
            task=db.execute('SELECT revision,run_id FROM tasks WHERE owner=? AND id=?',(owner,row['task_id'])).fetchone()
            if row['state']!='interrupted' or row['revision']!=command_revision or task['revision']!=task_revision:
                raise TaskConflict('命令或任务已变化，请重新核对')
            if db.execute("SELECT COUNT(*) FROM task_commands WHERE state IN ('queued','running')").fetchone()[0]>=capacity:
                raise TaskConflict('后台命令容量已满')
            if db.execute("SELECT 1 FROM task_commands WHERE task_id=? AND state IN ('queued','running')",(row['task_id'],)).fetchone():
                raise TaskConflict('该任务已有未结束后台命令')
            db.execute("UPDATE task_commands SET state='queued',result='{}',revision=revision+1,updated=? WHERE id=?",(time.time(),identifier))
            self.tasks._event(db,row['task_id'],task['run_id'],'command',{'command_id':identifier,'kind':row['kind'],
                'state':'queued','reviewed_command_revision':command_revision,'reviewed_task_revision':task_revision})
        return self.read(owner,identifier)
