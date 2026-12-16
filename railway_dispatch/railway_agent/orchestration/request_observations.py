"""Request observation context; persistence is injected by the HTTP host."""
from contextlib import contextmanager
from .execution_scope import observation_scope


@contextmanager
def request_observation_scope(writer,request_id,entrypoint,*,stage='chat'):
    if writer is None:
        yield;return
    def record(kind,event):writer(request_id,kind,dict(event,request_id=request_id,entrypoint=entrypoint))
    with observation_scope(record,stage=stage):
        yield


def observed_request(function,*,observation_writer,observation_request_id,observation_entrypoint,**kwargs):
    with request_observation_scope(observation_writer,observation_request_id,observation_entrypoint):
        return function(**kwargs)
