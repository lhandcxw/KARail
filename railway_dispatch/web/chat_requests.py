"""明确取消、会话内互斥及有界后台任务；终态提交与取消共用锁。"""
from dataclasses import dataclass, field
import threading
import time


@dataclass
class ChatRequest:
    request_id: str
    session_id: str
    stop_event: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)


class ChatRequests:
    def __init__(self):
        self._lock = threading.RLock()
        self._requests = {}
        self._canceled_ids = {}

    def begin(self, session_id, request_id, *, correction=False, before_begin=None):
        with self._lock:
            now = time.monotonic()
            self._canceled_ids = {key: timestamp for key, timestamp in self._canceled_ids.items()
                                  if now - timestamp < 60}
            if (session_id, request_id) in self._canceled_ids:
                raise ValueError("该请求已登记停止，请使用新的请求标识")
            if request_id in self._requests:
                raise ValueError("请求标识重复")
            prior = [r for r in self._requests.values() if r.session_id == session_id]
            if prior and not correction:
                raise ValueError("当前会话仍有任务，请停止或使用纠正方向")
            # 已取消但尚未退出的原生计算也计入容量，不能持续创建替代线程。
            if len(prior) >= 2 or len(self._requests) >= 8:
                raise ValueError("后台仍在退出或排队，请稍后重试")
            # Persist admission before canceling any existing work. A duplicate
            # ID, full ledger or storage error must leave the prior request alive.
            # The callback runs under the same lock as cancel/commit.
            if before_begin is not None:
                before_begin()
            for r in prior:
                r.stop_event.set()
            record = ChatRequest(request_id, session_id)
            self._requests[request_id] = record
            return record

    def cancel(self, session_id, request_id=None):
        with self._lock:
            if request_id:
                if len(self._canceled_ids) >= 1024:
                    self._canceled_ids.pop(next(iter(self._canceled_ids)))
                self._canceled_ids[(session_id, request_id)] = time.monotonic()
            found = []
            for r in self._requests.values():
                if r.session_id == session_id and (request_id is None or r.request_id == request_id):
                    r.stop_event.set()
                    found.append(r.request_id)
            return found

    def commit(self, record, callback):
        with self._lock:
            if record.stop_event.is_set() or self._requests.get(record.request_id) is not record:
                return False
            return callback()

    def finish(self, record):
        with self._lock:
            if self._requests.get(record.request_id) is record:
                self._requests.pop(record.request_id)

    def status(self, session_id):
        with self._lock:
            return [dict(request_id=r.request_id, canceled=r.stop_event.is_set(),
                         elapsed_seconds=round(time.monotonic()-r.started, 2))
                    for r in self._requests.values() if r.session_id == session_id]


chat_requests = ChatRequests()
