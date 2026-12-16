"""Plan/profile compatibility diagnostics. Counterfactuals are never operating plans.

No public solver default or original timetable is changed. Station permissions in
the counterfactuals are hypothetical, and cannot establish real route legality.
"""
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from itertools import product

from rules.ttr_validator import validate_ttr
from solver.contract import parse_injection_floors
from solver.order_graph import earliest_times, FixedOrderInfeasible
from solver.problem import Schedule, _stable_order


def plan_times(spec):
    return {event.key: [event.arrival, event.departure] for event in spec.events}


def _planned_orders(spec):
    groups = defaultdict(list)
    events = spec.event_map()
    for run in spec.runs:
        groups[run.resource].append(run)
    return tuple((resource, tuple(r.train for r in sorted(rows,
        key=lambda r: (events[(r.train, r.origin)].departure, r.train))))
        for resource, rows in sorted(groups.items()))


def _boundary_insertion_orders(spec):
    """Diagnostic: insert route entrants by departure priority, keep transit order."""
    incoming=defaultdict(set);outgoing=defaultdict(list)
    events=spec.event_map();orders={}
    for run in spec.runs:
        incoming[run.destination].add(run.resource)
        outgoing[run.origin].append(run)
    for station in spec.topology:
        groups=defaultdict(list)
        for run in outgoing[station]:groups[run.resource].append(run.train)
        predecessors=[orders[r] for r in sorted(incoming[station])]
        for resource,ids in sorted(groups.items()):
            orders[resource]=_stable_order(ids,predecessors,{tid:events[(tid,station)].departure for tid in ids})
    return tuple((resource,tuple(ids)) for resource,ids in sorted(orders.items()))


def _station_changes(spec):
    groups = defaultdict(list)
    before = {(r.train, r.destination): r for r in spec.runs}
    after = {(r.train, r.origin): r for r in spec.runs}
    for event in spec.events:
        groups[event.station].append(event)
    changes = []
    for station, rows in groups.items():
        for i, first in enumerate(rows):
            for second in rows[i + 1:]:
                if (first.arrival - second.arrival) * (first.departure - second.departure) >= 0:
                    continue
                keys = (first.key, second.key)
                shared_before = all(k in before for k in keys) and before[keys[0]].resource == before[keys[1]].resource
                shared_after = all(k in after for k in keys) and after[keys[0]].resource == after[keys[1]].resource
                changes.append({'station': station, 'trains': [first.train, second.train],
                    'times_seconds': [[first.arrival, first.departure], [second.arrival, second.departure]],
                    'shared_incoming': shared_before, 'shared_outgoing': shared_after,
                    'same_constructed_macro_platform': first.platform is not None and first.platform == second.platform,
                    'actual_legality': 'UNKNOWN_NO_ROUTE_PERMISSION_DATA'})
    return changes


def _counterfactual(spec, station_order, headway, platforms):
    if station_order == 'boundary_insertions_preserve_transit_order':
        spec=replace(spec,fixed_orders=_boundary_insertion_orders(spec))
    if station_order == 'planned_segment_queues':
        groups = defaultdict(list)
        for e in spec.events:
            groups[e.station].append(e)
        spec = replace(spec, profile='P_ORDER', fixed_orders=_planned_orders(spec),
            permitted_stations=spec.topology,
            station_arrival_orders=tuple((s, tuple(e.train for e in sorted(groups[s], key=lambda e: (e.arrival, e.train)))) for s in spec.topology),
            station_departure_orders=tuple((s, tuple(e.train for e in sorted(groups[s], key=lambda e: (e.departure, e.train)))) for s in spec.topology))
    if headway == 0:
        spec = replace(spec, departure_headway=0, arrival_headway=0, pair_headways=())
    if not platforms:
        # Removing a fixed assignment must not imply two trains share None as a
        # platform during the licensed-order validation check. Use unbounded,
        # distinct synthetic platforms solely for this diagnostic relaxation.
        by_station = Counter(e.station for e in spec.events)
        spec = replace(spec,
            events=tuple(replace(e, platform=f'DIAGNOSTIC_ONLY:{e.station}:{e.train}')
                         if e.platform is not None else e for e in spec.events),
            stations=tuple(replace(s, macro_platform_capacity=max(s.macro_platform_capacity, by_station[s.code]))
                           if s.node_type == 'station' and s.macro_platform_capacity > 0 else s for s in spec.stations),
            platform_orders=())
    return replace(spec, assumptions=spec.assumptions + ('DIAGNOSTIC_COUNTERFACTUAL_NOT_OPERATING_MODEL',),
        provenance='DIAGNOSTIC_ONLY_HYPOTHETICAL_STATION_PERMISSION_AND_RESOURCE_RELAXATION')


def validated_closure(spec, floors, *, preserve_durations, runtime_check=None):
    """Compute and independently validate the canonical-order schedule."""
    orders = spec.orders()
    times = earliest_times(spec, floors, orders, preserve_durations=preserve_durations,
                           runtime_check=runtime_check)
    return times, validate_ttr(spec, Schedule(times, orders), floors, orders)


def total_delay_breakdown(spec, injection_floors, candidate_seconds, *, runtime_check=None):
    """Compare like-for-like fixed-order propagation with and without explicit floors.

    Both runs retain the same frozen clocks. A negative improvement means the
    candidate incurs more departure delay than the injected propagation baseline.
    """
    if spec.profile != "P_FIXED" or not isinstance(injection_floors, list):
        return {"status": "unavailable", "reason": "requires_fixed_profile_and_injection_record"}
    try:
        floors = parse_injection_floors(spec, injection_floors)

        def total(bounds):
            _, checked = validated_closure(spec, bounds, preserve_durations=True, runtime_check=runtime_check)
            if not checked.valid:
                raise ValueError("invalid_propagation_baseline")
            return checked.objectives["min_total_delay"]

        base = total({})
        propagated = total(floors) if floors else base
        return breakdown_values(base, propagated, candidate_seconds)
    except (ValueError, TypeError, KeyError) as error:
        return {"status": "unavailable", "reason": type(error).__name__}


def breakdown_values(base, propagated, candidate_seconds):
    return {"status": "checked", "base_seconds": base, "propagated_seconds": propagated,
            "injection_increment_seconds": propagated - base,
            "improvement_seconds": propagated - candidate_seconds, "candidate_seconds": candidate_seconds}


def _closure_record(spec, preserve_durations):
    try:
        times, checked = validated_closure(spec, {}, preserve_durations=preserve_durations)
    except FixedOrderInfeasible as exc:
        return {'status': 'PROVEN_INFEASIBLE_SPECIFIED_ORDER_ONLY', 'certificate': exc.certificate}
    delays = {event.key: times[event.key][1] - event.departure for event in spec.events}
    ordered = sorted(delays, key=lambda key: (-delays[key], key))
    return {'status': checked.status, 'independent_validation': asdict(checked),
        'objectives': checked.objectives, 'affected_trains': len({key[0] for key, value in delays.items() if value > 0}),
        'delayed_departure_events': sum(value > 0 for value in delays.values()),
        'largest_delays': [{'train': key[0], 'station': key[1], 'delay_seconds': delays[key]}
                           for key in ordered[:20] if delays[key] > 0],
        'schedule_seconds': [{'train': key[0], 'station': key[1], 'arrival': values[0], 'departure': values[1]}
                             for key, values in sorted(times.items())]}


def diagnose_plan(spec):
    """Return evidence about compatibility, not a permission/parameter decision.

    Factorial rows change fixed queue policies as well as constraints. Differences
    are conditional sensitivity measurements, not additive causal attribution.
    """
    original = validate_ttr(spec, plan_times(spec), {}, spec.orders())
    station_changes = _station_changes(spec)
    output = {'model_fidelity': 'MACROSCOPIC_RESEARCH_MODEL_ONLY',
        'operational_safety_certified': False, 'constraint_fingerprint': spec.fingerprint,
        'problem_spec': asdict(spec), 'original_plan_validation': asdict(original),
        'original_violation_counts': dict(Counter(v['violation_type'] for v in original.violations)),
        'planned_station_relative_order_changes': station_changes,
        'baseline_compatible_for_direct_disruption_only_TD': original.valid,
        'formal_performance_claims_allowed': False,
        'baseline_interpretation': 'RAW_PLAN_TD_ZERO_IS_NOT_FEASIBILITY; MODEL_REPAIR_AND_DISRUPTION_MUST_BE_SEPARATED',
        'current_profile_closures': {}, 'counterfactuals': []}
    for preserve in (False, True):
        name = 'shared_minima' if not preserve else 'preserve_planned_duration_subspace'
        output['current_profile_closures'][name] = _closure_record(spec, preserve)
    for order_policy, headway, platforms, preserve in product(
            ('conservative_canonical_queues', 'boundary_insertions_preserve_transit_order', 'planned_segment_queues'),
            (spec.departure_headway, 0), (True, False), (False, True)):
        case = _counterfactual(spec, order_policy, headway, platforms)
        record = _closure_record(case, preserve)
        output['counterfactuals'].append({'station_order_policy': order_policy,
            'departure_arrival_headway_seconds': headway, 'fixed_macro_platforms': platforms,
            'platform_relaxation': 'NONE' if platforms else 'UNBOUNDED_SYNTHETIC_DISTINCT_PLATFORMS_DIAGNOSTIC_ONLY',
            'preserve_planned_durations': preserve, 'diagnostic_only': True,
            'actual_station_permission_verified': False, 'constraint_fingerprint': case.fingerprint,
            **record})
    output['interpretation_limits'] = [
        'Counterfactuals are not admitted solver comparison profiles or real station permissions.',
        'Queue changes and fixed platform conflicts interact; marginal TD differences are not additive.',
        'No physical minimum running time or headway is inferred from a zero-TD counterfactual.',
        'A fixed-order positive-cycle certificate does not prove all flexible orders infeasible.']
    return output


def baseline_compatibility(spec):
    """Compact compatibility record for a separately identified parameter profile."""
    checked=validate_ttr(spec,plan_times(spec),{},spec.orders())
    return {'constraint_fingerprint':spec.fingerprint,'problem_spec':asdict(spec),
            'original_plan_validation':asdict(checked),
            'original_violation_counts':dict(Counter(v['violation_type'] for v in checked.violations)),
            'shared_minima':_closure_record(spec,False),
            'preserve_planned_duration_subspace':_closure_record(spec,True)}


def compare_running_parameters(spec, positional_minutes):
    """Compare numeric sources; do not certify positional CSV applicability."""
    if len(positional_minutes) != len(spec.topology)-1 or any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in positional_minutes):
        raise ValueError('运行数组必须与当前拓扑相邻索引对应且为正整数分钟')
    rows=[]
    for index,(origin,destination) in enumerate(zip(spec.topology,spec.topology[1:])):
        runs=[r for r in spec.runs if (r.origin,r.destination)==(origin,destination)]
        csv_seconds=positional_minutes[index]*60
        rows.append({'origin':origin,'destination':destination,'csv_seconds':csv_seconds,
            'csv_mapping_status':'POSITIONAL_RESEARCH_COMPARISON_ONLY_NO_SEGMENT_IDS_OR_VEHICLE_PROVENANCE',
            'train_runs':len(runs),'planned_seconds_range':[min(r.planned for r in runs),max(r.planned for r in runs)] if runs else None,
            'common_minimum_seconds_range':[min(r.minimum for r in runs),max(r.minimum for r in runs)] if runs else None,
            'planned_runs_shorter_than_csv':sum(r.planned<csv_seconds for r in runs),
            'common_minima_shorter_than_csv':sum(r.minimum<csv_seconds for r in runs)})
    return {'unit':'seconds_after_explicit_minute_conversion','actual_physical_applicability_verified':False,
            'csv_used_as_runtime_hard_bound':False,'rows':rows}
