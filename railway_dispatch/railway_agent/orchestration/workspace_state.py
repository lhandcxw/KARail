"""Operating-day identity, baseline initialization and version-checked reads."""
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness.ownership import WorkspaceBusy, WorkspaceLock
from harness.contracts import TaskConflict
from harness.workspace_store import WorkspaceStore, digest


def current_service_date():
    return datetime.now(timezone(timedelta(hours=8))).date()


def operating_workspace_id(day):
    return 'operating:' + day.isoformat()


class WorkspaceState:
    def __init__(self, tasks, runtime_directory, trains, stations, *, workspace_id=None, service_date=None):
        self.service_date = service_date or current_service_date()
        self.tasks, self.root = tasks, Path(runtime_directory)
        self.id = workspace_id or operating_workspace_id(self.service_date)
        self.versions = WorkspaceStore(tasks)
        self.baseline = {'trains': [t.model_dump(mode='json') if hasattr(t, 'model_dump') else copy.deepcopy(t) for t in trains],
                         'stations': [s.model_dump(mode='json') if hasattr(s, 'model_dump') else copy.deepcopy(s) for s in stations]}

    def guard(self):
        return WorkspaceLock(self.root / 'locks', self.id).hold()

    def initialize(self):
        try:
            existing = self.read()
        except KeyError:
            pass
        else:
            try:
                with self.guard() as guard:
                    self.tasks.recover_abandoned(guard)
            except WorkspaceBusy:
                return existing
            return self.read()
        with self.guard() as guard:
            from solver.rolling_horizon.state import ScheduleState

            return self.versions.initialize(guard, self.baseline, ScheduleState().to_dict(), actor='configured_baseline')

    def read(self, version=None):
        view = self.versions.read(self.id, version)
        if view['baseline_sha256'] != digest(self.baseline):
            raise TaskConflict('运行数据与持久基准图不一致，须核对工作区迁移')
        return view
