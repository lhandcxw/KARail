"""Scoped physical-generation events; no model substitution or output rewriting."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import time
import uuid

from railway_agent.request_budget import current_budget

_OBSERVER=ContextVar('karail_model_observer',default=None)
_STAGE=ContextVar('karail_model_stage',default=None)
MODEL_EVENT_VERSION='karail_model_event_v1'


@contextmanager
def observe_model_calls(callback):
    token=_OBSERVER.set(callback)
    try:yield
    finally:_OBSERVER.reset(token)


def current_model_observer():
    return _OBSERVER.get()


@contextmanager
def model_stage(name):
    token=_STAGE.set(name)
    try:yield
    finally:_STAGE.reset(token)


def run_generation(function, *, input_ids, tokenizer, route, max_new_tokens, mode,context_budget=None):
    observer=_OBSERVER.get()
    if observer is None:return function()
    length=int(input_ids.shape[-1])
    prompt=json.dumps(input_ids.detach().cpu().tolist(),separators=(',',':')).encode('utf-8')
    event={'contract_version':MODEL_EVENT_VERSION,'call_id':'model_'+uuid.uuid4().hex,
        'provider':'local','route':route,'mode':mode,'stage':_STAGE.get(),'input_tokens':length,
        'max_new_tokens':int(max_new_tokens),'input_tokens_sha256':hashlib.sha256(prompt).hexdigest(),
        'context_budget':context_budget}
    observer(dict(event,status='running'))
    started=time.perf_counter()
    try:
        outputs=function()
        elapsed=time.perf_counter()-started
        sequences=getattr(outputs,'sequences',outputs)
        generated=sequences[0][length:]
        raw=tokenizer.decode(generated,skip_special_tokens=False,clean_up_tokenization_spaces=False)
        budget=current_budget()
        completed=dict(event,status='canceled_or_timed_out' if budget and budget.stopped() else 'completed',
            generation_seconds=elapsed,output_tokens=int(len(generated)),
            output_sha256=hashlib.sha256(raw.encode('utf-8')).hexdigest(),
            raw_output=raw[:12000],trace_output_truncated=len(raw)>12000)
    except BaseException as error:
        observer(dict(event,status='failed',generation_seconds=time.perf_counter()-started,
            output_tokens=None,error=repr(error)))
        raise
    observer(completed)
    return outputs
