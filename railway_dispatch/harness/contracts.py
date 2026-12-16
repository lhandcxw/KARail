"""Portable stage data and execution identity, separate from business task state."""
from dataclasses import asdict, dataclass
from typing import Any, Callable, TypedDict

from .serialization import portable_copy


class TaskConflict(RuntimeError):
    """A requested transition conflicts with durable task or workspace state."""


@dataclass(frozen=True)
class ExecutionIdentity:
    run_id: str
    task_id: str
    input_version: str
    workspace_version: str

    def __post_init__(self):
        if any(not isinstance(value, str) or not value.strip()
               for value in asdict(self).values()):
            raise ValueError("Execution identity fields must be non-empty strings")


class StageState(TypedDict):
    identity: dict
    workflow_contract: dict
    request: dict
    outputs: dict
    reviews: dict


@dataclass(frozen=True)
class Stage:
    name: str
    execute: Callable[[StageState], dict]


@dataclass(frozen=True)
class RunView:
    """Execution completion does not mean domain admission or timetable commit."""
    state: dict
    next_nodes: tuple[str, ...]
    interrupts: tuple[Any, ...]
    errors: tuple[str, ...]

    @property
    def execution_done(self) -> bool:
        return bool(self.state) and not self.next_nodes and not self.interrupts and not self.errors
