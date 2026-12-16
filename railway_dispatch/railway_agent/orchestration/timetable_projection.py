"""Project committed clocks onto detached query models or original-format rows."""
from copy import deepcopy
from dataclasses import dataclass

from harness.workspace_store import digest
from models.data_models import Station, Train
from solver.contract import snapshot_dwell_seconds


@dataclass(frozen=True)
class TimetableReadView:
    trains: list
    stations: list
    provenance: dict


def timetable_from_workspace(view):
    return _read_view(view, incident_rows=None)


def stage_timetable(view):
    """Bind L1 and L2 to the same clocks without sharing mutable stop objects."""
    rows = deepcopy(view['baseline']['trains'])
    return _read_view(view, incident_rows=rows), rows


def _read_view(view, *, incident_rows):
    """Materialize current clocks for reading/planning; preserve original bounds elsewhere."""
    trains = [Train.model_validate(row) for row in view['baseline']['trains']]
    stations = [Station.model_validate(row) for row in view['baseline']['stations']]
    schedule = view['payload'].get('last_optimized_schedule')
    _apply_committed_clocks(view, trains=trains, rows=incident_rows)
    return TimetableReadView(trains, stations, {
        'reference_basis': 'committed_workspace', 'workspace_id': view['workspace_id'],
        'workspace_version': view['version'], 'revision_kind': view['kind'],
        'baseline_sha256': view['baseline_sha256'],
        'effective_schedule_sha256': digest(schedule), 'state_sha256': view['content_sha256'],
        'position_basis': 'timetable_estimate', 'live_telemetry': False})


def effective_train_rows(view):
    """Keep all original fields, including planned dwell, for L1 and snapshot selection."""
    rows = deepcopy(view['baseline']['trains'])
    _apply_committed_clocks(view, rows=rows)
    return rows


def _apply_committed_clocks(view, *, trains=None, rows=None):
    """Validate one schedule and populate only the detached representations requested."""
    payload = view['payload']
    schedule = payload.get('last_optimized_schedule')
    if not schedule:
        if payload.get('_has_optimized_schedule'):
            raise ValueError('存档声明存在优化运行图，但缺少完整快照')
        return
    baseline = view['baseline']['trains']
    routes = {train['train_id']: [stop['station_code'] for stop in train['schedule']['stops']]
              for train in baseline}
    durations = snapshot_dwell_seconds(schedule, routes)
    for i, train in enumerate(baseline):
        tid = train['train_id']
        for j, current in enumerate(schedule[tid]):
            arrival, departure = current['arrival_time'], current['departure_time']
            if rows is not None:
                rows[i]['schedule']['stops'][j].update(arrival_time=arrival, departure_time=departure)
            if trains is not None:
                stop = trains[i].schedule.stops[j]
                stop.arrival_time, stop.departure_time, stop.stop_duration = arrival, departure, durations[tid][j]
