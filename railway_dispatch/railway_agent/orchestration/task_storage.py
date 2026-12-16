"""Product storage paths; importing this module loads no model or graph."""
from pathlib import Path
from threading import Lock

from config import DispatchEnvConfig
from harness.task_store import TaskStore

_store = None
_lock = Lock()


def runtime_directory():
    path = Path(DispatchEnvConfig.get('harness.state_dir', 'data/harness'))
    return path if path.is_absolute() else Path(__file__).resolve().parents[2] / path


def get_task_store():
    global _store
    with _lock:
        if _store is None:
            _store = TaskStore(runtime_directory() / 'tasks.sqlite3')
        return _store
