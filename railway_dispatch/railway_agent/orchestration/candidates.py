"""Resolve checkpoint candidates and retain the original public imports."""
from harness.contracts import TaskConflict
from .candidate_records import candidate_digest, public_candidate, selected_candidate, staged_candidate
from .execution_checkpoints import inspect_execution, locate_execution

__all__ = [
    'candidate_digest', 'checkpoint_candidate', 'public_candidate', 'selected_candidate', 'staged_candidate',
]


def checkpoint_candidate(root, task):
    checkpoint = locate_execution(root, task)
    state = inspect_execution(checkpoint).state
    if not state:
        raise TaskConflict('候选没有可核对的执行检查点')
    return selected_candidate(state) if checkpoint.kind == 'dispatch' else staged_candidate(state)
