"""Locate native checkpoints from the owned task ledger and share their topology."""
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.contracts import ExecutionIdentity, RunView, Stage, TaskConflict


DISPATCH_CHECKPOINT = 'checkpoints.sqlite3'
DISPATCH_LEGACY_VERSION = 'karail_dispatch_graph_v4'
DISPATCH_VERSION = 'karail_dispatch_graph_v5'
ROLLING_CHECKPOINT = 'rolling_checkpoints.sqlite3'
MANUAL_CHECKPOINT = 'manual_checkpoints.sqlite3'
_SEQUENTIAL = {
    'rolling': (ROLLING_CHECKPOINT, 'karail_rolling_workspace_v1'),
    'manual': (MANUAL_CHECKPOINT, 'karail_manual_timetable_v1'),
}
_STAGES = ('snapshot', 'L3', 'L4')


@dataclass(frozen=True)
class ExecutionCheckpoint:
    kind: str
    identity: ExecutionIdentity
    path: Path
    version: str
    max_attempts: int = 3
    reference_run: bool = False

    @property
    def first_stage(self):
        return 'L1' if self.kind == 'dispatch' else _STAGES[0]


def locate_execution(root, task):
    if not task['run_id']:
        return None
    identity = ExecutionIdentity(task['run_id'], task['id'], task['input_version'], task['workspace_version'])
    request = task['request']
    summary = task['summary']
    contract = summary.get('workflow_contract', {})
    if not isinstance(contract, dict):
        raise ValueError('执行契约格式不受支持')
    if request.get('manual_proposal') is not None:
        kind = 'manual'
    elif 'rolling_request' in request:
        kind = 'rolling'
    else:
        kind = 'dispatch'

    attempts = 3
    if kind == 'dispatch':
        filename = DISPATCH_CHECKPOINT
        version = contract.get('version', DISPATCH_LEGACY_VERSION)
        if version not in (DISPATCH_LEGACY_VERSION, DISPATCH_VERSION):
            raise ValueError('自动调度执行版本不受支持')
        attempts = contract.get('max_attempts', 3)
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
            raise ValueError('自动调度执行轮次契约不受支持')
    else:
        filename, version = _SEQUENTIAL[kind]
        if contract.get('version', version) != version:
            raise ValueError('任务类型与执行版本不匹配')
    if summary.get('checkpoint', filename) != filename:
        raise ValueError('任务类型与检查点文件不匹配')
    return ExecutionCheckpoint(kind, identity, Path(root) / filename, version, attempts,
                               reference_run=kind == 'rolling' and summary.get('rolling_stage_references') is True)


def _unbound_stage(_state):
    raise RuntimeError('Inspection and commit acknowledgment cannot execute domain stages')


def rolling_references_enabled():
    from config import DispatchEnvConfig
    return DispatchEnvConfig.get('harness.rolling_stage_references', False) is True


def open_sequential_workflow(root, kind, *, callbacks=None, stage_scope=None, read_only=False, reference_run=False):
    """Use the same node names and review gate for execution and inspection."""
    from harness.runtime import open_stage_runtime

    filename, version = _SEQUENTIAL[kind]
    stages = [Stage(name, _unbound_stage if callbacks is None else callbacks[name]) for name in _STAGES]
    saver_factory = None
    if kind == 'rolling':
        from functools import partial
        from harness.checkpoint_references import ReferenceSaver
        from .codec import CODEC_VERSION
        saver_factory = partial(ReferenceSaver, stage_codec=CODEC_VERSION,
                                write_references=not read_only and reference_run and rolling_references_enabled())
    return open_stage_runtime(Path(root) / filename, stages, contract_version=version,
                              review_after=('L4',), stage_scope=stage_scope, read_only=read_only,
                              saver_factory=saver_factory)


def inspect_execution(checkpoint):
    if checkpoint is None or not checkpoint.path.is_file() or checkpoint.path.stat().st_size == 0:
        return RunView({}, (), (), ())
    if checkpoint.kind == 'dispatch':
        from .dispatch_graph import inspect_dispatch
        return inspect_dispatch(checkpoint.path, checkpoint.identity, max_attempts=checkpoint.max_attempts,
                                contract_version=checkpoint.version)
    with open_sequential_workflow(checkpoint.path.parent, checkpoint.kind, read_only=True) as runtime:
        return runtime.inspect(checkpoint.identity)


def read_owned_execution(store, root, owner, task_id):
    task = store.read(owner, task_id)
    checkpoint = locate_execution(root, task)
    view = inspect_execution(checkpoint)
    latest = store.read(owner, task_id)
    if (latest['revision'], latest['run_id']) != (task['revision'], task['run_id']):
        raise TaskConflict('读取执行检查点期间任务已变化，请刷新')
    return task, checkpoint, view


def recovery_position(store, checkpoint, view):
    """Choose one recovery action. Missing recorded work requires state repair."""
    if checkpoint is None or checkpoint.kind == 'manual':
        return None, None
    if not view.state:
        if store.has_stage_events(checkpoint.identity):
            return 'missing_checkpoint', None
        return 'start', checkpoint.first_stage
    if len(view.next_nodes) != 1:
        return None, None
    node = view.next_nodes[0]
    if view.interrupts:
        boundary = 'wait' if checkpoint.kind == 'dispatch' else '_review_L4'
        return ('reconcile', node) if node == boundary else (None, None)
    return 'resume', node


def acknowledge_execution_commit(checkpoint, version, candidate_sha256):
    """Record an already committed workspace receipt in its original graph."""
    if checkpoint is None or not checkpoint.path.is_file():
        raise TaskConflict('没有可登记确认回执的检查点')
    identity = checkpoint.identity
    if checkpoint.kind == 'dispatch':
        from .dispatch_graph import open_dispatch_runtime
        with open_dispatch_runtime(checkpoint.path, None, max_attempts=checkpoint.max_attempts,
                                   contract_version=checkpoint.version) as runtime:
            runtime.acknowledge_commit(identity, {'identity': asdict(identity),
                'committed_version': version, 'candidate_sha256': candidate_sha256})
        return

    with open_sequential_workflow(checkpoint.path.parent, checkpoint.kind, reference_run=checkpoint.reference_run) as runtime:
        view = runtime.inspect(identity)
        if not view.execution_done:
            if (view.next_nodes != ('_review_L4',) or not view.interrupts
                    or tuple(view.state.get('outputs', {})) != _STAGES):
                raise TaskConflict('候选未到确认等待边界，不能登记提交回执')
            view = runtime.resume(identity, review={'action': 'continue',
                'committed_version': version, 'candidate_sha256': candidate_sha256})
    receipt = view.state.get('reviews', {}).get('L4', {})
    if (receipt.get('committed_version'), receipt.get('candidate_sha256')) != (version, candidate_sha256):
        raise TaskConflict('候选提交回执版本或摘要不匹配')
