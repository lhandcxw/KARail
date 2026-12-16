"""Translate a committed timetable into request-local floors and fixed events.

Original planned clocks, running/dwell bounds and topology stay in ProblemSpec.
Current clocks determine the sequential boundary, never new physical minima.
"""
from dataclasses import replace

from harness.workspace_store import digest
from models.data_models import DelayInjection, InjectedDelay, DelayLocation
from solver.base import BaseSolver
from solver.contract import time_seconds
from solver.problem import ProblemError


def sequential_inputs(snapshot, trains, stations, spec, injection, objective):
    context = snapshot.operating_context
    if not context or not context.get('schedule'):
        return spec, injection
    schedule = context['schedule']
    if digest(schedule) != context.get('schedule_sha256'):
        raise ProblemError('已确认运行图指纹不一致', 'INVALID_INPUT')
    from scheduler_comparison.timetable_metrics import summarize_schedule
    baseline = {train.train_id: [stop.model_dump(mode='json') for stop in train.schedule.stops]
                for train in trains}
    summarize_schedule(schedule, baseline)
    now = snapshot.snapshot_time.hour * 3600 + snapshot.snapshot_time.minute * 60 + snapshot.snapshot_time.second
    if now < context['frozen_before_sec']:
        raise ProblemError('事件时间早于工作区已冻结视界', 'INVALID_INPUT')
    original = spec.event_map()
    current = {(tid, row['station_code']): (time_seconds(row['arrival_time']), time_seconds(row['departure_time']))
               for tid, rows in schedule.items() for row in rows}
    fixed = list(spec.frozen_events)
    for key, times in current.items():
        # A partly elapsed station call is retained as one boundary event.
        if times[0] < now:
            fixed.extend((*key, side, value) for side, value in enumerate(times))
    bounded = replace(spec, frozen_events=tuple(sorted(set(fixed))))
    checker = BaseSolver(trains, stations, problem_spec=spec)
    checker.set_objective(objective)
    _, _, reported = checker.build_initial_schedule(injection, allow_compression=True)
    floors = {}
    for key, delay in reported.items():
        if current[key][0] < now:
            raise ProblemError('新扰动节点已有过去到达事件，请选择尚未到达的节点', 'INVALID_INPUT')
        event = original[key]
        floors[key] = delay + max(0, current[key][0] - event.arrival, current[key][1] - event.departure)
    for tid, rows in schedule.items():
        first = next((row for row in rows if current[(tid, row['station_code'])][0] >= now), None)
        if first is None:
            continue
        key = tid, first['station_code']
        event = original[key]
        carried = max(0, current[key][0] - event.arrival, current[key][1] - event.departure)
        if carried:
            floors[key] = max(floors.get(key, 0), carried)
    enhanced = DelayInjection(scenario_type=injection.scenario_type, scenario_id=injection.scenario_id,
        scenario_params=injection.scenario_params,
        affected_trains=sorted(set(injection.affected_trains or []) | {key[0] for key in floors}),
        injected_delays=[InjectedDelay(train_id=tid,
            location=DelayLocation(location_type='station', station_code=station),
            initial_delay_seconds=value, timestamp='committed_workspace_boundary')
            for (tid, station), value in sorted(floors.items())])
    return bounded, enhanced
