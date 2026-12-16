"""Resolve a local snapshot into a common model retaining all boundary resources.

All algorithms receive the same frozen-event ProblemSpec. The boundary witness
is a validated FCFS candidate, not an assertion that the original plan is valid.
"""
import copy
from dataclasses import dataclass, replace
from datetime import datetime, time
import hashlib
import json

from models.data_models import Train, Station
from models.workflow_models import SnapshotBoundaryContext
from railway_agent.request_budget import check_budget
from solver.contract import time_seconds
from solver.fcfs_scheduler import FCFSScheduler
from solver.problem import compile_problem, ProblemError, ProblemSpec
from rules.ttr_validator import validate_ttr


def context_digest(trains, stations):
    encoded = json.dumps({'trains': trains, 'stations': stations}, ensure_ascii=False,
                         sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def build_boundary_context(trains, stations):
    """Detach cached source dictionaries before attaching them to one snapshot."""
    trains, stations = copy.deepcopy(trains), copy.deepcopy(stations)
    return SnapshotBoundaryContext(trains=trains, stations=stations,
                                   content_sha256=context_digest(trains, stations))


def _window_bounds(snapshot):
    window = snapshot.solving_window.get('planning_time_window')
    if not window:
        return None
    try:
        values = []
        for key in ('start', 'end'):
            value = window[key]
            if 'T' in value or ' ' in value:
                instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
                origin = datetime.combine(snapshot.snapshot_time.date(), time(), tzinfo=instant.tzinfo)
                values.append(int((instant - origin).total_seconds()))
            else:
                values.append(time_seconds(value))
        if values[1] <= values[0]:
            raise ValueError('时间窗口结束须晚于开始')
        return values
    except (KeyError, TypeError, ValueError) as error:
        raise ProblemError('快照规划时间窗口无效: ' + str(error), 'INVALID_INPUT') from error


@dataclass(frozen=True)
class SnapshotScope:
    trains: list[Train]
    stations: list[Station]
    problem_spec: ProblemSpec
    active_stations: tuple[str, ...]
    evidence: dict
    injection: object = None

    def solver_config(self, name):
        from scheduler_comparison.scheduler_interface import SchedulerRegistry
        config = {'problem_spec': self.problem_spec}
        adapter = SchedulerRegistry.get(name)
        if adapter is not None and 'active_station_codes' in adapter.solver_options:
            config['active_station_codes'] = list(self.active_stations)
        return config


def prepare_snapshot_scope(snapshot, injection, objective):
    """Compile a bounded adjustment problem without discarding outside edges."""
    context = snapshot.boundary_context
    if context is None:
        raise ProblemError('快照缺少完整边界上下文', 'NEED_MORE_DATA')
    if context.version != 'snapshot_boundary_v1':
        raise ProblemError('未知网络快照边界契约版本', 'NEED_MORE_DATA')
    if context.content_sha256 != context_digest(context.trains, context.stations):
        raise ProblemError('网络快照边界上下文指纹不一致', 'INVALID_INPUT')
    trains = [Train.model_validate(train) for train in context.trains]
    stations = [Station.model_validate(station) for station in context.stations]
    requested_trains = set(injection.affected_trains or [])
    if not snapshot.candidate_train_ids:
        raise ProblemError('快照调整列车集合为空', 'NEED_MORE_DATA')
    if requested_trains - set(snapshot.candidate_train_ids):
        raise ProblemError('受影响列车不在快照调整集合内', 'NEED_MORE_DATA')
    if snapshot.operating_context and snapshot.operating_context.get('baseline_sha256') != context.content_sha256:
        raise ProblemError('工作区基准版本与快照边界不一致', 'INVALID_INPUT')
    spec = compile_problem(trains, stations)
    from railway_agent.operating_scope import sequential_inputs
    spec, injection = sequential_inputs(snapshot, trains, stations, spec, injection, objective)
    candidates = set(snapshot.candidate_train_ids)
    active_stations = tuple(station['station_code'] for station in snapshot.stations)
    if not candidates or not candidates <= {train.train_id for train in trains}:
        raise ProblemError('快照调整列车集合为空或超出边界模型', 'NEED_MORE_DATA')
    if not active_stations or not set(active_stations) <= set(spec.topology):
        raise ProblemError('快照调整车站集合为空或超出边界模型', 'NEED_MORE_DATA')
    if set(injection.affected_trains or []) - candidates and not snapshot.operating_context:
        raise ProblemError('受影响列车不在快照调整集合内', 'NEED_MORE_DATA')
    check_budget('快照边界基线开始')
    baseline = FCFSScheduler(trains, stations, problem_spec=spec)
    result = baseline.solve(injection, objective)
    check_budget('快照边界基线完成')
    if not result.success:
        raise ProblemError('无法生成经过验证的快照边界基线: ' + result.message, 'NO_SOLUTION_FOUND')
    witness = {(tid, row['station_code']): (time_seconds(row['arrival_time']), time_seconds(row['departure_time']))
               for tid, rows in result.optimized_schedule.items() for row in rows}
    validation = validate_ttr(spec, witness, baseline._initial_delays, spec.orders())
    if not validation.valid:
        raise ProblemError('快照边界基线未通过独立宏观检查', 'INVALID')
    bounds = _window_bounds(snapshot)
    current = {(tid, row['station_code']): (time_seconds(row['arrival_time']), time_seconds(row['departure_time']))
               for tid, rows in ((snapshot.operating_context or {}).get('schedule') or {}).items() for row in rows}
    active_keys = {event.key for event in spec.events
                   if event.train in candidates and event.station in active_stations
                   and (bounds is None or current.get(event.key, (event.arrival,event.departure))[1] >= bounds[0]
                        and current.get(event.key, (event.arrival,event.departure))[0] <= bounds[1])}
    if not active_keys:
        raise ProblemError('快照时空窗口内没有可调整事件', 'NEED_MORE_DATA')
    fixed = list(spec.frozen_events)
    for event in spec.events:
        if event.key not in active_keys:
            fixed.extend((event.train, event.station, side, witness[event.key][side]) for side in (0, 1))
    bounded = replace(spec, frozen_events=tuple(sorted(set(fixed))))
    return SnapshotScope(trains, stations, bounded, active_stations,
                         {'version': 'snapshot_boundary_v1', 'context_sha256': context.content_sha256,
                          'source_train_count': len(trains), 'candidate_train_count': len(candidates),
                          'active_station_codes': list(active_stations), 'active_event_count': len(active_keys),
                          'frozen_event_count': len(spec.events) - len(active_keys),
                          'boundary_reference': 'validated_fcfs_candidate',
                          'boundary_validation_passed': validation.valid,
                          'planning_seconds_from_snapshot_day': bounds,
                          'constraint_profile_fingerprint': bounded.fingerprint,
                          'workspace_version': (snapshot.operating_context or {}).get('workspace_version')}, injection)
