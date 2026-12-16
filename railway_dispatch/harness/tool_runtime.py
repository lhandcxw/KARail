"""Portable tool-call boundary shared by protocol adapters and domain planners."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import time
import uuid

from .contracts import portable_copy

_OBSERVER=ContextVar('karail_tool_observer',default=None)
_STAGE=ContextVar('karail_tool_stage',default=None)
TOOL_EVENT_VERSION='karail_tool_event_v2'
TOOL_CONTRACT_VERSION='1.0'


@contextmanager
def observe_tools(callback):
    token=_OBSERVER.set(callback)
    try:yield
    finally:_OBSERVER.reset(token)


@contextmanager
def tool_stage(name):
    token=_STAGE.set(name)
    try:yield
    finally:_STAGE.reset(token)


class ToolResultError(ValueError):
    """Returned data does not satisfy the caller's registered output contract."""


class ToolRuntime:
    def __init__(self,capabilities,*,argument_validator,budget_check,observer=None):
        self.capabilities=frozenset(capabilities)
        self.argument_validator,self.budget_check=argument_validator,budget_check
        self.observer=observer

    def invoke(self,name,arguments,function,*,schema,result_validator,call_id=None,
               actor='caller',access='read_only',result_contract,cache_hit=False,source_call_id=None):
        identifier=call_id or 'call_'+uuid.uuid4().hex
        if not isinstance(identifier,str) or not identifier.strip():raise ValueError('Tool call identifier required')
        event={'event_version':TOOL_EVENT_VERSION,'contract_version':TOOL_CONTRACT_VERSION,'tool':name,'call_id':identifier,
            'execution_id':'tool_'+uuid.uuid4().hex,
            'stage':_STAGE.get(),'actor':actor,'access':access,'result_contract':result_contract,
            'cache_hit':cache_hit,'source_call_id':source_call_id}
        try:event['arguments']=portable_copy(arguments)
        except (TypeError,ValueError):event['arguments_unavailable']=True
        def emit(**fields):
            record=dict(event,**fields)
            if self.observer:self.observer(portable_copy(record))
            if _OBSERVER.get():_OBSERVER.get()(portable_copy(record))
        started=time.perf_counter();phase='permission'
        emit(status='running')
        try:
            if name not in self.capabilities:raise PermissionError('Tool is outside this capability set')
            phase='arguments';self.argument_validator(arguments,schema)
            self.budget_check('工具 '+name)
            phase='execution';result=function()
            self.budget_check('工具 '+name+' 返回')
            phase='result'
            try:
                payload=portable_copy(result)
                if not isinstance(payload,dict):raise ValueError('工具结果须为JSON对象')
                result_validator(payload)
            except TimeoutError:raise
            except Exception as error:raise ToolResultError(str(error)) from error
        except TimeoutError as error:
            emit(status='canceled_or_timed_out',error_code='canceled_or_timed_out',error=str(error),seconds=time.perf_counter()-started)
            raise
        except Exception as error:
            code='invalid_result' if isinstance(error,ToolResultError) else {
                'permission':'permission_denied','arguments':'invalid_arguments','result':'invalid_result'}.get(phase,'execution_error')
            emit(status='failed',error_code=code,error=str(error),seconds=time.perf_counter()-started)
            raise
        failed=payload.get('success') is False or payload.get('available') is False
        no_match=payload.get('matched') is False or (type(payload.get('matched')) is int and payload['matched']==0)
        encoded=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        emit(status='failed' if failed else 'completed',success=not failed,
            outcome='domain_failure' if failed else 'no_match' if no_match else 'returned',
            error_code='domain_failure' if failed else None,
            error=(payload.get('error') or payload.get('message')) if failed else None,result_reason=payload.get('reason'),
            reference_qualification=payload.get('reference_qualification'),
            seconds=time.perf_counter()-started,
            result_sha256=hashlib.sha256(encoded.encode('utf-8')).hexdigest())
        return payload
