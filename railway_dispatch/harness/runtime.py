"""Explicit start/inspect/resume over native LangGraph SQLite checkpoints.

First increment: one serialized caller per runtime instance. This is not a durable
task queue, authorization service, or cross-process execution ownership mechanism.
"""
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
import sqlite3
from threading import RLock

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .contracts import ExecutionIdentity, RunView, portable_copy
from .graph import build_stage_graph


class StageRuntime:
    def __init__(self, graph, contract: dict):
        self._graph = graph
        self._contract = portable_copy(contract)
        self._lock = RLock()

    @property
    def contract(self):
        return portable_copy(self._contract)

    @staticmethod
    def _config(identity: ExecutionIdentity) -> dict:
        return {"configurable": {"thread_id": identity.run_id}}

    def _snapshot(self, identity: ExecutionIdentity):
        snapshot = self._graph.get_state(self._config(identity))
        if snapshot.values and (snapshot.values.get("identity") != asdict(identity)
                                or snapshot.values.get("workflow_contract") != self._contract):
            raise ValueError("Stored identity or workflow contract changed; inspection and migration required")
        return snapshot

    def inspect(self, identity: ExecutionIdentity) -> RunView:
        """Read state only. Opening a runtime or inspecting it never starts work."""
        with self._lock:
            snapshot = self._snapshot(identity)
            interrupts = tuple(item.value for task in snapshot.tasks for item in task.interrupts)
            errors = tuple(str(task.error) for task in snapshot.tasks if task.error)
            return RunView(portable_copy(snapshot.values), tuple(snapshot.next), interrupts, errors)

    def start(self, identity: ExecutionIdentity, request: dict) -> RunView:
        with self._lock:
            if self._snapshot(identity).values:
                raise ValueError("Execution already exists; inspect it before explicitly resuming")
            if not isinstance(request, dict):
                raise TypeError("Request must be a dictionary")
            self._graph.invoke({"identity": asdict(identity), "workflow_contract": self._contract,
                                "request": portable_copy(request), "outputs": {}, "reviews": {}},
                               self._config(identity), durability="sync")
            return self.inspect(identity)

    def resume(self, identity: ExecutionIdentity, *, review: dict | None = None) -> RunView:
        """Caller explicitly resumes an inspected run; no automatic retry loop."""
        with self._lock:
            view = self.inspect(identity)
            if not view.state or view.execution_done:
                raise ValueError("No unfinished execution to resume")
            if view.interrupts:
                if not isinstance(review, dict) or review.get("action") != "continue":
                    raise ValueError("Stage review requires an explicit continue action")
                command = Command(resume=portable_copy(review))
            else:
                if review is not None:
                    raise ValueError("Execution is not waiting for a stage review")
                command = None
            self._graph.invoke(command, self._config(identity), durability="sync")
            return self.inspect(identity)


@contextmanager
def open_graph_runtime(database, builder, *, contract: dict, runtime_type=StageRuntime, read_only=False,
                       saver_factory=None):
    """Own persistence for an injected graph; domain modules own their graph schema."""
    path = Path(database)
    saver_factory = saver_factory or SqliteSaver
    if read_only:
        uri = path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, check_same_thread=False)) as connection:
            yield runtime_type(builder(saver_factory(connection)), contract)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, check_same_thread=False)) as connection:
        yield runtime_type(builder(saver_factory(connection)), contract)


@contextmanager
def open_stage_runtime(database, stages, *, contract_version: str, review_after=(),stage_scope=None,read_only=False,
                       saver_factory=None):
    """Own the checkpointer connection; callbacks and model objects stay outside state."""
    if not isinstance(contract_version, str) or not contract_version.strip():
        raise ValueError("A workflow contract version is required")
    stages = tuple(stages)
    review_after = tuple(review_after)
    contract = {"version": contract_version, "stages": [stage.name for stage in stages],
                "review_after": list(review_after)}
    with open_graph_runtime(database, lambda saver: build_stage_graph(stages, saver, review_after,stage_scope=stage_scope),
                            contract=contract,read_only=read_only,saver_factory=saver_factory) as runtime:
        yield runtime
