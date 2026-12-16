"""请求预算与协作式取消；不强制中断GPU原生调用或求解器。

ContextVar隔离并发请求；流式生成线程必须显式继承RequestBudget对象。
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
import inspect
import math
import threading
import time


@dataclass(frozen=True)
class RequestBudget:
    deadline: float
    cancel_events: tuple = ()

    def cancelled(self):
        """仅表示显式取消，超时仍按独立的截止时间判断。"""
        return any(event.is_set() for event in self.cancel_events)

    def check(self, label='请求'):
        if self.cancelled():
            raise TimeoutError(f'[{label}] 请求已取消')
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f'[{label}] 请求时间预算已耗尽')
        return remaining

    def stopped(self):
        return (time.monotonic() >= self.deadline
                or self.cancelled())


_CURRENT = ContextVar('railway_request_budget', default=None)


_MEMO = ContextVar('railway_request_memo', default=None)


def request_memo():
    # Scratch space belongs to this binding, never to the process or checkpoint.
    return _MEMO.get()


def current_budget():
    return _CURRENT.get()


def check_budget(label='请求'):
    budget = current_budget()
    return budget.check(label) if budget else None


@contextmanager
def use_budget(budget):
    token = _CURRENT.set(budget)
    memo = _MEMO.set({} if budget is not None else None)
    try:
        yield budget
    finally:
        _MEMO.reset(memo)
        _CURRENT.reset(token)


@contextmanager
def request_scope(seconds=None, cancel_event=None):
    parent = current_budget()
    if seconds is None:
        deadline = parent.deadline if parent else math.inf
    else:
        value = float(seconds)
        if isinstance(seconds, bool) or not math.isfinite(value) or value <= 0:
            raise TimeoutError('请求时间预算必须为有限正数')
        deadline = time.monotonic() + value
        if parent:
            deadline = min(deadline, parent.deadline)
    events = parent.cancel_events if parent else ()
    if cancel_event is not None:
        if not isinstance(cancel_event, threading.Event):
            raise TypeError('cancel_event必须为threading.Event')
        events += (cancel_event,)
    with use_budget(RequestBudget(deadline, events)) as budget:
        yield budget


@contextmanager
def inference_guard(lock):
    budget = current_budget()
    if budget is None:
        lock.acquire()
    else:
        # 短轮询使取消事件也能结束锁等待；总等待不超出当前预算。
        while True:
            remaining = budget.check('等待推理锁')
            if lock.acquire(timeout=min(remaining, 0.1)):
                break
    try:
        check_budget('推理开始')
        yield
    finally:
        lock.release()


def generation_stopping_criteria(budget=None):
    """在token边界检查；prefill或单个GPU forward执行期间无法检查。"""
    budget = budget or current_budget()
    if budget is None:
        return None
    import torch
    from transformers import StoppingCriteria, StoppingCriteriaList

    class BudgetStop(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs):
            return torch.full((input_ids.shape[0],), budget.stopped(),
                              device=input_ids.device, dtype=torch.bool)

    return StoppingCriteriaList([BudgetStop()])


def workflow_budget(function):
    """为独立工作流入口建立预算；嵌套调用使用较早截止时刻。"""
    signature = inspect.signature(function)

    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = signature.bind_partial(*args, **kwargs)
        seconds = bound.arguments.get('time_budget_seconds')
        with request_scope(seconds):
            check_budget('工作流开始')
            result = function(*args, **kwargs)
            check_budget('工作流结果返回')
            return result
    return wrapped
