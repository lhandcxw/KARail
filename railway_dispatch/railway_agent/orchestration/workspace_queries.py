"""Detached read views of the committed timetable; no model or HTTP dependencies."""
from contextlib import contextmanager
from contextvars import ContextVar

from harness.workspace_store import WorkspaceStore
from .timetable_projection import TimetableReadView as TimetableReadView, timetable_from_workspace
from .workspace_state import WorkspaceState, current_service_date, operating_workspace_id

_READ_SCOPE = ContextVar('karail_timetable_read_scope', default=None)


@contextmanager
def timetable_read_scope():
    """All query tools in one Light answer see one version per provider."""
    token = _READ_SCOPE.set({})
    try:
        yield
    finally:
        _READ_SCOPE.reset(token)


def scoped_read_view(provider):
    cache = _READ_SCOPE.get()
    if cache is None:
        return provider()
    key = id(provider)
    if key not in cache:
        cache[key] = provider()
    return cache[key]


class CommittedTimetableProvider:
    def __init__(self, store, root, baseline_factory, *, service_date=current_service_date):
        self.store, self.root = store, root
        self.baseline_factory, self.service_date = baseline_factory, service_date

    def __call__(self):
        day = self.service_date()
        workspace_id = operating_workspace_id(day)
        versions = WorkspaceStore(self.store)
        try:
            view = versions.read(workspace_id)
        except KeyError:
            trains, stations = self.baseline_factory()
            view = WorkspaceState(self.store, self.root, trains, stations,
                workspace_id=workspace_id, service_date=day).initialize()
        # A version pointer selects immutable payloads. An unconfirmed candidate
        # is never read, even if another task is holding the workspace.
        return timetable_from_workspace(view)


def product_timetable_view():
    """Resolve shared product storage lazily, including in an MCP subprocess."""
    from models.data_loader import get_stations_pydantic, get_trains_pydantic
    from .task_storage import get_task_store, runtime_directory
    return CommittedTimetableProvider(get_task_store(), runtime_directory(),
        lambda: (get_trains_pydantic(), get_stations_pydantic()))()
