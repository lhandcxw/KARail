"""Independent direct inequalities; never calls the solver graph or propagation."""
from collections import defaultdict
import math
from dataclasses import dataclass, field


@dataclass
class TTRValidation:
    valid: bool
    status: str
    violations: list = field(default_factory=list)
    objectives: dict = field(default_factory=dict)


def validate_ttr(spec, schedule, injection_floors=None, declared_orders=None):
    floors = injection_floors or {}
    violations = []
    def reject(kind, **detail):
        violations.append({'violation_type': kind, **detail})
    expected = {e.key for e in spec.events}
    if set(schedule) != expected:
        return TTRValidation(False, 'INVALID', [{'violation_type': 'EVENT_COVERAGE',
                                                'missing': sorted(expected-set(schedule)),
                                                'extra': sorted(set(schedule)-expected)}])
    for key, values in schedule.items():
        if not isinstance(values, (list, tuple)) or len(values) != 2 or any(
                isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
                or x != int(x) or x < 0 for x in values):
            reject('INVALID_TIME', node=key)
    if violations:
        return TTRValidation(False, 'INVALID', violations)
    delays = defaultdict(list)
    events = {e.key: e for e in spec.events}
    station_facts = {s.code: s for s in spec.stations}
    for event in spec.events:
        arrival, departure = schedule[event.key]
        floor = floors.get(event.key, 0)
        if arrival < event.arrival+floor or departure < event.departure+floor:
            reject('EVENT_LOWER_BOUND', node=event.key, observed=[arrival, departure], floor=floor)
        if departure-arrival < event.dwell:
            reject('DWELL_TIME', node=event.key, actual=departure-arrival, minimum=event.dwell)
        if event.through and arrival != departure:
            reject('THROUGH_EVENT_SPLIT', node=event.key, observed=[arrival, departure])
        station = station_facts[event.station]
        if (station.node_type == 'line_post' or station.macro_platform_capacity == 0) and arrival != departure:
            reject('LINE_POST_STOP_NOT_MODELED', node=event.key)
        if spec.horizon_end is not None and max(arrival, departure) > spec.horizon_end:
            reject('HORIZON', node=event.key)
        delays[event.train].append(max(0, departure-event.departure))
    for tid, station, side, frozen in spec.frozen_events:
        if schedule[(tid, station)][side] != frozen:
            reject('FROZEN_EVENT', node=(tid, station, side), expected=frozen,
                   actual=schedule[(tid, station)][side])
    grouped = defaultdict(list)
    for run in spec.runs:
        actual = schedule[(run.train, run.destination)][0]-schedule[(run.train, run.origin)][1]
        if actual < run.minimum:
            reject('RUNNING_TIME', train=run.train, section=[run.origin, run.destination],
                   actual=actual, minimum=run.minimum)
        grouped[run.resource].append(run)
    baseline_orders = spec.orders()
    realized_rank = {}
    orders = declared_orders if declared_orders is not None else getattr(schedule, 'orders', None)
    for resource, runs in grouped.items():
        reference = (orders or baseline_orders).get(resource, [])
        rank = {tid: index for index, tid in enumerate(reference)}
        ordered = sorted(runs, key=lambda run: (schedule[(run.train, run.origin)][1], rank.get(run.train, len(rank)), run.train))
        realized_rank[resource] = {run.train: i for i, run in enumerate(ordered)}
        for index, first in enumerate(ordered):
            for second in ordered[index+1:]:
                dep_gap = schedule[(second.train, second.origin)][1]-schedule[(first.train, first.origin)][1]
                arr_gap = schedule[(second.train, second.destination)][0]-schedule[(first.train, first.destination)][0]
                dep_min, arr_min = spec.headway(first.train, second.train, resource)
                detail = {'resource': resource, 'trains': [first.train, second.train],
                          'departure_gap': dep_gap, 'arrival_gap': arr_gap}
                if arr_gap < 0:
                    reject('SECTION_ORDER_VIOLATION', **detail)
                if dep_gap < dep_min:
                    reject('DEPARTURE_HEADWAY', minimum=dep_min, **detail)
                if arr_gap < arr_min:
                    reject('ARRIVAL_HEADWAY', minimum=arr_min, **detail)
    if orders is not None:
        if set(orders) != set(grouped):
            reject('ORDER_RESOURCE_COVERAGE')
        else:
            for resource, runs in grouped.items():
                ids = orders[resource]
                if len(ids) != len(set(ids)) or set(ids) != {r.train for r in runs}:
                    reject('ORDER_TRAIN_COVERAGE', resource=resource)
                    continue
                by_id = {r.train: r for r in runs}
                if spec.profile == 'P_FIXED' and list(ids) != baseline_orders[resource]:
                    reject('FIXED_ORDER_CHANGED', resource=resource)
                for first, second in zip(ids, ids[1:]):
                    a, b = by_id[first], by_id[second]
                    if schedule[(first, a.origin)][1] > schedule[(second, b.origin)][1]:
                        reject('DECLARED_ORDER_MISMATCH', resource=resource, trains=[first, second])
    if spec.profile == 'P_FIXED':
        for resource, ids in spec.fixed_orders:
            by_id = {r.train: r for r in grouped[resource]}
            for first, second in zip(ids, ids[1:]):
                if schedule[(first, by_id[first].origin)][1] > schedule[(second, by_id[second].origin)][1]:
                    reject('FIXED_ORDER_CHANGED', resource=resource, trains=[first, second])
    # Compare the two incident sections, never a corridor-wide train permutation.
    incoming = defaultdict(list)
    outgoing = defaultdict(list)
    m0a = spec.model_policy == 'M0_A'
    # Each resource has its own queue. Build positions once for all station pairs.
    planned_rank = {resource: {tid: i for i, tid in enumerate(ids)}
                    for resource, ids in baseline_orders.items()} if m0a else {}
    for run in spec.runs:
        incoming[run.destination].append(run)
        outgoing[run.origin].append(run)
    for station in spec.topology:
        before = {r.train: r for r in incoming[station]}
        after = {r.train: r for r in outgoing[station]}
        if spec.profile == 'P_ORDER':
            # A station-overtaking permission does not license origin ordering.
            # Without a common incoming resource, retain the compiled boundary
            # contract rather than inventing an upstream order or physical path.
            for resource in {r.resource for r in outgoing[station]}:
                baseline = baseline_orders[resource]
                actual = realized_rank[resource]
                for index, first in enumerate(baseline):
                    for second in baseline[index+1:]:
                        if first not in after or second not in after:
                            continue
                        shared_before = (first in before and second in before
                                         and before[first].resource == before[second].resource)
                        if not shared_before and actual[first] > actual[second]:
                            reject('UNLICENSED_BOUNDARY_ORDER_CHANGE', station=station,
                                   resource=resource, trains=[first, second],
                                   reason='No common incoming resource; station overtaking permission does not authorize boundary ordering')
        ids = sorted(set(before) & set(after))
        for index, first in enumerate(ids):
            for second in ids[index+1:]:
                if before[first].resource != before[second].resource or after[first].resource != after[second].resource:
                    continue
                entry = realized_rank[before[first].resource]
                exit_order = realized_rank[after[first].resource]
                changed = (entry[first]-entry[second])*(exit_order[first]-exit_order[second]) < 0
                if m0a:
                    # Compare to the fixed baseline on both incident resources.
                    # An existing transition does not grant a new reorder license.
                    baseline_entry = planned_rank[before[first].resource]
                    baseline_exit = planned_rank[after[first].resource]
                    planned = ((baseline_entry[first]-baseline_entry[second]) *
                               (baseline_exit[first]-baseline_exit[second]) < 0)
                    arr = schedule[(first, station)][0]-schedule[(second, station)][0]
                    dep = schedule[(first, station)][1]-schedule[(second, station)][1]
                    if changed != planned or (arr*dep < 0 and not planned):
                        reject('UNPLANNED_STATION_TRANSITION', station=station, trains=[first, second])
                    continue
                if changed:
                    if station not in spec.permitted_stations:
                        reject('STATION_ORDER_TRANSITION_NOT_PERMITTED', station=station, trains=[first, second])
                    elif events[(first, station)].platform == events[(second, station)].platform:
                        reject('STATION_OVERTAKE_SAME_PLATFORM', station=station, trains=[first, second])
                arr = schedule[(first, station)][0]-schedule[(second, station)][0]
                dep = schedule[(first, station)][1]-schedule[(second, station)][1]
                if arr*dep < 0:
                    if station not in spec.permitted_stations:
                        reject('STATION_OVERTAKE_NOT_PERMITTED', station=station, trains=[first, second])
                    elif events[(first, station)].platform == events[(second, station)].platform:
                        reject('STATION_OVERTAKE_SAME_PLATFORM', station=station, trains=[first, second])
    platforms = defaultdict(list)
    for event in spec.events:
        if not m0a and event.platform is not None:
            platforms[(event.station, event.platform)].append(event)
    for station, facts in station_facts.items():
        used = {platform for (code, platform) in platforms if code == station}
        if len(used) > facts.macro_platform_capacity:
            reject('PLATFORM_CAPACITY', station=station, used=len(used), capacity=facts.macro_platform_capacity)
    for (station, platform), rows in platforms.items():
        rows.sort(key=lambda e: (schedule[e.key][0], schedule[e.key][1], e.train))
        for first, second in zip(rows, rows[1:]):
            gap = schedule[second.key][0]-schedule[first.key][1]
            if gap < spec.platform_clearance:
                reject('PLATFORM_OCCUPANCY', station=station, platform=platform,
                       trains=[first.train, second.train], clearance=gap, minimum=spec.platform_clearance)
    all_values = [value for row in delays.values() for value in row]
    objectives = {'min_total_delay': sum(all_values), 'min_max_delay': max(all_values, default=0),
                  'min_avg_delay': sum(max(row, default=0) for row in delays.values())/len(delays) if delays else 0.0}
    return TTRValidation(not violations, 'VALID_MACRO_MODEL' if not violations else 'INVALID', violations, objectives)
