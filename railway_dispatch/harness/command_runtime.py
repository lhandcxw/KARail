"""Bounded command handoff; OS-held tickets distinguish live work from orphans."""
from collections import deque
import hashlib
import logging
from pathlib import Path
import threading

from .command_store import ACTIVE_COMMAND_STATES, CommandStore
from .ownership import WorkspaceBusy, WorkspaceLock
from .contracts import TaskConflict, portable_copy

logger = logging.getLogger(__name__)


class CommandInterrupted(RuntimeError):
    """The host identified a recoverable interruption requiring explicit review."""


class BackgroundCommands:
    def __init__(self, tasks, root, execute, *, capacity=8):
        self.store = CommandStore(tasks)
        self.root, self.execute, self.capacity = Path(root), execute, capacity
        self._lock, self._pending = threading.Lock(), deque()
        with tasks._db() as db:
            abandoned=list(db.execute("SELECT DISTINCT owner,task_id FROM task_commands WHERE state IN ('queued','running')"))
        for row in abandoned:self.inspect(row['owner'],row['task_id'])

    def _ticket(self, identifier):
        return WorkspaceLock(self.root / 'command_locks', identifier).hold()

    def existing(self, owner, key, task_id, kind, payload):
        return self.store.existing(owner, key, task_id, kind, payload)

    def submit(self, owner, task_id, key, kind, payload):
        if not isinstance(key, str) or not key.strip() or len(key) > 200:
            raise ValueError('后台命令须提供不超过200字符的幂等标识')
        prior = self.existing(owner, key, task_id, kind, payload)
        if prior is not None:
            return prior
        identifier = 'cmd_' + hashlib.sha256((owner + '\0' + key).encode()).hexdigest()
        ticket = self._ticket(identifier)
        try:
            guard = ticket.__enter__()
        except WorkspaceBusy as error:
            prior = self.existing(owner, key, task_id, kind, payload)
            if prior is not None:
                return prior
            raise TaskConflict('相同命令正在登记，请稍后使用原标识重试') from error
        try:
            # Check again after ownership acquisition: the previous holder may
            # have completed between the first lookup and this acquisition.
            prior = self.existing(owner, key, task_id, kind, payload)
            if prior is not None:
                ticket.__exit__(None, None, None)
                return prior
            row = self.store.enqueue(guard, identifier=identifier, owner=owner, task_id=task_id,
                key=key, kind=kind, payload=payload, capacity=self.capacity)
            with self._lock:
                self._pending.append((row, ticket, guard))
            return row
        except BaseException:
            ticket.__exit__(None, None, None)
            raise

    def run_next(self):
        with self._lock:
            if not self._pending:
                return None
            row, ticket, guard = self._pending.popleft()
        try:
            row=self.store.transition(guard, row['owner'], row['id'], 'running')
            try:
                result = portable_copy(self.execute(row))
                if not isinstance(result,dict):raise ValueError('后台命令结果须为JSON对象')
            except CommandInterrupted as error:
                return self.store.transition(guard,row['owner'],row['id'],'interrupted',result={
                    'error_type':type(error).__name__,'message':str(error)[:2000],
                    'retry_required':True})
            except Exception as error:
                logger.exception('后台命令失败: %s', row['id'])
                return self.store.transition(guard, row['owner'], row['id'], 'failed', result={
                    'error_type': type(error).__name__, 'message': str(error)[:2000]})
            return self.store.transition(guard, row['owner'], row['id'], 'completed', result=result)
        finally:
            ticket.__exit__(None, None, None)

    def retry(self,owner,identifier,*,command_revision,task_revision):
        ticket=self._ticket(identifier)
        guard=ticket.__enter__()
        try:
            row=self.store.requeue(guard,owner,identifier,command_revision=command_revision,
                task_revision=task_revision,capacity=self.capacity)
            with self._lock:self._pending.append((row,ticket,guard))
            return row
        except BaseException:
            ticket.__exit__(None,None,None)
            raise

    def inspect(self, owner, task_id):
        for row in self.store.list(owner, task_id):
            self._recover_if_orphaned(row)
        return self.store.list(owner, task_id)

    def inspect_command(self, command):
        self._recover_if_orphaned(command)
        return self.store.read(command['owner'], command['id'])

    def _recover_if_orphaned(self, command):
        if command['state'] not in ACTIVE_COMMAND_STATES:
            return
        owner, identifier = command['owner'], command['id']
        try:
            with self._ticket(identifier) as guard:
                current = self.store.read(owner, identifier)
                if current['state'] in ACTIVE_COMMAND_STATES:
                    self.store.transition(guard, owner, identifier, 'interrupted', result={
                        'message': '原命令执行位置已释放；请核对任务／人工方案记录后显式继续，不自动重跑'})
        except WorkspaceBusy:
            pass

    def cancel_pending(self,owner,task_id):
        with self._lock:
            canceled=[item for item in self._pending if item[0]['owner']==owner and item[0]['task_id']==task_id]
            self._pending=deque(item for item in self._pending if item not in canceled)
        for row,ticket,guard in canceled:
            try:
                self.store.transition(guard,owner,row['id'],'canceled',
                    result={'message':'任务已显式终止，尚未开始的后台命令已取消'})
            finally:ticket.__exit__(None,None,None)
        return len(canceled)

    def close_pending(self,message='服务已停止，排队命令未执行；须重新核对'):
        with self._lock:
            rows, self._pending = list(self._pending), deque()
        for row, ticket, guard in rows:
            try:
                terminated=self.store.tasks.read(row['owner'],row['task_id'])['state']=='terminated'
                self.store.transition(guard,row['owner'],row['id'],'canceled' if terminated else 'interrupted',
                    result={'message':'任务已显式终止，未执行排队命令' if terminated else message})
            finally:
                ticket.__exit__(None, None, None)
