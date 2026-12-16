"""Application assembly of stop, budget, stage and observation governance.

The domain graph owns routing. Callers inject their lease/proposal writer;
callbacks and process-local cancellation state never enter graph checkpoints.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict,dataclass
import time

from harness.contracts import ExecutionIdentity
from harness.tool_runtime import observe_tools,tool_stage
from railway_agent.adapters.model_observability import observe_model_calls,model_stage
from railway_agent.request_budget import request_scope,check_budget
from .execution_control import cancellation_monitor

_CURRENT=ContextVar('karail_execution_scope',default=None)


@dataclass(frozen=True)
class ExecutionContext:
    identity:ExecutionIdentity
    workspace_id:str
    scope:str

    def record(self):
        return {'contract_version':'karail_execution_context_v1',**asdict(self),
                'label':'人工方案核验' if self.scope=='manual_proposal' else '任务执行'}


@contextmanager
def observation_scope(writer,*,stage=None):
    """One sink per scope; inner task scopes replace request observation sinks."""
    if writer is None:
        yield
        return
    with observe_model_calls(lambda event:writer('model',event)),observe_tools(lambda event:writer('tool',event)), \
            model_stage(stage),tool_stage(stage):
        yield


class _ExecutionScope:
    def __init__(self,context,writer,control):
        self.context,self.writer,self.control=context,writer,control

    def record(self,kind,event):
        self.writer(kind,dict(event,execution_context=self.context.record()))

    def check(self,label):
        self.control.check()
        check_budget(label)


@contextmanager
def execution_scope(context,writer,check_stop,*,seconds):
    with cancellation_monitor(check_stop) as control,request_scope(seconds,cancel_event=control.cancel):
        scope=_ExecutionScope(context,writer,control)
        with observation_scope(scope.record):
            token=_CURRENT.set(scope)
            try:
                scope.check('进入执行作用域')
                yield scope
                scope.check('执行结果返回')
            finally:
                _CURRENT.reset(token)


@contextmanager
def task_execution_scope(store,lease,*,seconds):
    context=ExecutionContext(lease.identity,lease.workspace_id,'task_run')
    with execution_scope(context,lambda kind,event:store.record_event(lease,kind,event),
            lambda:store.stop_requested(lease),seconds=seconds) as scope:
        yield scope


@contextmanager
def execution_stage(name,*,progress=None,metadata=None):
    """Observe one callback boundary; completion is not a checkpoint/commit receipt."""
    scope=_CURRENT.get()
    def check(label):
        if scope is not None:scope.check(label)
        else:check_budget(label)
    def record(status,**details):
        fields={**(metadata or {}),**details}
        if scope is not None:scope.record('stage',{'stage':name,'status':status,**fields})
        if progress is not None:progress(status,**fields)
    check(name)
    started=time.perf_counter()
    record('running')
    try:
        with model_stage(name),tool_stage(name):
            yield
            check(name+' 返回')
    except Exception as error:
        record('canceled_or_timed_out' if isinstance(error,TimeoutError) else 'failed',
               error=repr(error),seconds=time.perf_counter()-started)
        raise
    record('completed',seconds=time.perf_counter()-started)
