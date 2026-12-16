"""Immutable, request-scoped macroscopic TTR data; no operational certification."""
from dataclasses import dataclass
from hashlib import sha256
import json
from collections import defaultdict
from solver.contract import time_seconds, dwell_lower, section_lower, SOLVER_CONTRACT_VERSION
from config import DispatchEnvConfig

M0A_POLICY_TAG = 'M0_A_FIXED_PLANNED_SECTION_ORDERS_CORE'


class ProblemError(ValueError):
    def __init__(self, message, status='NEED_MORE_DATA'):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class EventSpec:
    train: str
    station: str
    arrival: int
    departure: int
    dwell: int
    through: bool
    platform: str | None

    @property
    def key(self):
        return self.train, self.station


@dataclass(frozen=True)
class RunSpec:
    train: str
    origin: str
    destination: str
    resource: str
    direction: str
    minimum: int
    planned: int


@dataclass(frozen=True)
class StationSpec:
    code: str
    node_type: str
    macro_platform_capacity: int


@dataclass(frozen=True)
class ProblemSpec:
    events: tuple
    runs: tuple
    topology: tuple
    stations: tuple
    fixed_orders: tuple
    station_arrival_orders: tuple
    station_departure_orders: tuple
    permitted_stations: tuple
    platform_orders: tuple
    departure_headway: int
    arrival_headway: int
    pair_headways: tuple
    platform_clearance: int
    frozen_events: tuple
    horizon_end: int | None
    profile: str
    assumptions: tuple
    provenance: str
    version: str = SOLVER_CONTRACT_VERSION

    @property
    def model_policy(self):
        # Persist the opt-in contract in the existing snapshot field. Legacy
        # snapshots and their serialized field set remain unchanged.
        return 'M0_A' if M0A_POLICY_TAG in self.assumptions else 'LEGACY'

    def planned_transitions(self):
        """Recorded queue transitions, never new station-reordering permissions."""
        before, after = defaultdict(dict), defaultdict(dict)
        ranks = {r: {tid: n for n, tid in enumerate(ids)} for r, ids in self.fixed_orders}
        for run in self.runs:
            before[run.destination][run.train] = run.resource
            after[run.origin][run.train] = run.resource
        result = []
        for station in self.topology:
            ids = sorted(set(before[station]) & set(after[station]))
            for n, first in enumerate(ids):
                for second in ids[n+1:]:
                    entry, exit_ = before[station][first], after[station][first]
                    if entry != before[station][second] or exit_ != after[station][second]:
                        continue
                    if ((ranks[entry][first]-ranks[entry][second]) *
                            (ranks[exit_][first]-ranks[exit_][second]) < 0):
                        result.append((station, first, second, entry, exit_))
        return tuple(result)

    @property
    def fingerprint(self):
        from dataclasses import asdict
        return sha256(json.dumps(asdict(self), sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def orders(self):
        return {resource: list(ids) for resource, ids in self.fixed_orders}

    def event_map(self):
        return {event.key: event for event in self.events}

    def run_map(self):
        return {(r.train, r.origin, r.destination): r for r in self.runs}

    def headway(self, first, second, resource):
        for rid, i, j, dep, arr in self.pair_headways:
            if (rid, i, j) == (resource, first, second):
                return dep, arr
        return self.departure_headway, self.arrival_headway

    def metadata(self):
        from dataclasses import asdict
        result = {'solver_contract_version': self.version,
                'constraint_profile_fingerprint': self.fingerprint,
                'profile': self.profile, 'model_fidelity': 'MACROSCOPIC_RESEARCH_MODEL',
                'safety_assumptions': list(self.assumptions), 'constraint_provenance': self.provenance,
                'operational_safety_certified': False, 'problem_spec_snapshot': asdict(self)}
        if self.model_policy == 'M0_A':
            result.update(model_policy='M0_A', platform_resource_policy='NONE',
                          planned_station_transitions=self.planned_transitions())
        return result

    @classmethod
    def from_dict(cls, payload):
        """Reconstruct the immutable snapshot carried to downstream evaluation."""
        from dataclasses import fields
        if not isinstance(payload, dict) or set(payload) != {f.name for f in fields(cls)}:
            raise ProblemError('不完整或未知字段的ProblemSpec快照', 'INVALID_INPUT')
        def freeze(value):
            return tuple(freeze(v) for v in value) if isinstance(value, (list, tuple)) else value
        values = {k: freeze(v) for k, v in payload.items()}
        values['events'] = tuple(EventSpec(**row) for row in payload['events'])
        values['runs'] = tuple(RunSpec(**row) for row in payload['runs'])
        values['stations'] = tuple(StationSpec(**row) for row in payload['stations'])
        return cls(**values)


class Schedule(dict):
    """Times and explicit resource order are copied together."""
    def __init__(self, values=(), orders=None):
        super().__init__(values)
        source = orders if orders is not None else getattr(values, 'orders', {})
        self.orders = {key: list(row) for key, row in source.items()}

    def copy(self):
        return Schedule({k: list(v) for k, v in self.items()}, self.orders)

    def update(self, values=(), **kwargs):
        super().update(values, **kwargs)
        if isinstance(values, Schedule):
            self.orders = {r: list(ids) for r, ids in values.orders.items()}


def _integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProblemError(f'{name}必须是非负整数秒', 'INVALID_INPUT')
    return value


def _stable_order(ids, precedence, priority):
    """Topological stable merge; no all-trains corridor permutation is imposed."""
    pending = set(ids)
    before = {tid: set() for tid in ids}
    for row in precedence:
        relevant = [tid for tid in row if tid in pending]
        for first, second in zip(relevant, relevant[1:]):
            before[second].add(first)
    result = []
    while pending:
        ready = [tid for tid in pending if not (before[tid] & pending)]
        if not ready:
            raise ProblemError('资源队列存在不一致的顺序环', 'INVALID_INPUT')
        selected = min(ready, key=lambda tid: (priority[tid], tid))
        result.append(selected)
        pending.remove(selected)
    return result


def _reuse_problem(trains, stations, problem_spec):
    if not isinstance(problem_spec, ProblemSpec):
        raise ProblemError('problem_spec必须是ProblemSpec实例', 'INVALID_INPUT')
    actual = {(t.train_id, s.station_code): (time_seconds(s.arrival_time), time_seconds(s.departure_time))
              for t in trains for s in t.schedule.stops}
    expected = {e.key: (e.arrival, e.departure) for e in problem_spec.events}
    station_facts = {s.station_code: (s.node_type, s.track_count) for s in stations}
    expected_stations = {s.code: (s.node_type, s.macro_platform_capacity) for s in problem_spec.stations}
    node_count = sum(len(t.schedule.stops) for t in trains)
    if actual != expected or node_count != len(actual) or len({t.train_id for t in trains}) != len(trains) or station_facts != expected_stations or len(station_facts) != len(stations):
        raise ProblemError('ProblemSpec与输入事件不一致', 'INVALID_INPUT')
    return problem_spec


def _profile_policy(cfg):
    allowed = {'profile', 'topology', 'train_routes', 'train_resources', 'run_minima',
               'dwell_minima', 'departure_headway', 'arrival_headway', 'pair_headways',
               'platform_assignments', 'platform_clearance', 'station_overtake_permissions',
               'frozen_events', 'horizon_end', 'stop_time_redundancy_ratio',
               'running_time_redundancy_ratio', 'provenance', 'model_policy'}
    unknown = set(cfg) - allowed
    if unknown:
        raise ProblemError(f'ConstraintProfile未知字段: {sorted(unknown)}', 'INVALID_INPUT')
    profile = cfg.get('profile', 'P_FIXED')
    if profile not in ('P_FIXED', 'P_ORDER'):
        raise ProblemError('不支持的模型能力Profile', 'UNSUPPORTED')
    model_policy = cfg.get('model_policy', 'LEGACY')
    if model_policy not in ('LEGACY', 'M0_A'):
        raise ProblemError('未知模型策略', 'INVALID_INPUT')
    m0a = model_policy == 'M0_A'
    if m0a and (profile != 'P_FIXED' or cfg.get('station_overtake_permissions')
                or cfg.get('platform_assignments') or cfg.get('platform_clearance', 0)):
        raise ProblemError('M0-A仅支持固定图定区间顺序，不启用调序许可或股道代理', 'INVALID_INPUT')
    return profile, m0a


def _station_topology(stations, cfg):
    topology = tuple(cfg.get('topology', [s.station_code for s in stations]))
    if len(set(topology)) != len(topology):
        raise ProblemError('拓扑节点重复', 'INVALID_INPUT')
    station_map = {s.station_code: s for s in stations}
    if set(topology) != set(station_map):
        raise ProblemError('拓扑节点与站点输入不一致', 'INVALID_INPUT')
    indices = {s: i for i, s in enumerate(topology)}
    for station in stations:
        _integer(station.track_count, 'track_count')
        if station.node_type not in ('station', 'line_post'):
            raise ProblemError('未知节点类型', 'INVALID_INPUT')
    return topology, station_map, indices


def _overtake_permissions(cfg, station_map):
    permissions = cfg.get('station_overtake_permissions', {})
    permitted = []
    for station, permission in permissions.items():
        if station not in station_map:
            raise ProblemError('越行许可引用未知站点', 'INVALID_INPUT')
        if permission.get('allowed'):
            if not permission.get('provenance') or permission.get('non_conflicting_routes') is not True:
                raise ProblemError('合法站内越行缺少许可来源或进路声明')
            permitted.append(station)
    return permitted


def _compile_events_and_runs(trains, cfg, station_map, indices, *, minimum_stop, m0a):
    stop_ratio = cfg.get('stop_time_redundancy_ratio', DispatchEnvConfig.stop_time_redundancy_ratio())
    run_ratio = cfg.get('running_time_redundancy_ratio', DispatchEnvConfig.running_time_redundancy_ratio())
    run_overrides = {(r['train_id'], r['from_station'], r['to_station']): _integer(r['minimum_seconds'], 'run_minimum')
                     for r in cfg.get('run_minima', [])}
    dwell_overrides = {(r['train_id'], r['station_code']): _integer(r['minimum_seconds'], 'dwell_minimum')
                       for r in cfg.get('dwell_minima', [])}
    assignments = {(r['train_id'], r['station_code']): str(r['platform_id'])
                   for r in cfg.get('platform_assignments', [])}
    if len(run_overrides) != len(cfg.get('run_minima', [])) or len(dwell_overrides) != len(cfg.get('dwell_minima', [])) or len(assignments) != len(cfg.get('platform_assignments', [])):
        raise ProblemError('逐车约束或站内分配包含重复主键', 'INVALID_INPUT')
    permitted = _overtake_permissions(cfg, station_map)
    if len({t.train_id for t in trains}) != len(trains):
        raise ProblemError('列车主键重复', 'INVALID_INPUT')
    events = []
    runs = []
    assumptions = []
    routes = cfg.get('train_routes', {})
    resources = cfg.get('train_resources', {})
    for train in trains:
        stops = train.schedule.stops
        recorded = [s.station_code for s in stops]
        route = list(routes.get(train.train_id, recorded))
        if route != recorded:
            raise ProblemError(f'{train.train_id}: 物理路径与已记录事件不完整对应')
        if not recorded or len(set(recorded)) != len(recorded):
            raise ProblemError('列车路径为空或重复访问节点', 'UNSUPPORTED')
        if any(s not in indices for s in recorded):
            raise ProblemError('列车路径含未知拓扑节点', 'INVALID_INPUT')
        if any(indices[v] != indices[u] + 1 for u, v in zip(recorded, recorded[1:])):
            raise ProblemError(f'{train.train_id}: 缺中间物理节点或非单向相邻路径')
        for stop in stops:
            a, d = time_seconds(stop.arrival_time), time_seconds(stop.departure_time)
            if a > d:
                raise ProblemError('计划到发顺序无效', 'INVALID_INPUT')
            through = a == d
            if (station_map[stop.station_code].node_type == 'line_post' or station_map[stop.station_code].track_count == 0) and not through:
                raise ProblemError('线路所含未声明停车事件', 'UNSUPPORTED')
            key = train.train_id, stop.station_code
            lower = dwell_overrides.get(key, dwell_lower(d-a, minimum_stop, stop_ratio))
            if through and lower != 0:
                raise ProblemError('通过节点不能使用停车下限', 'INVALID_INPUT')
            event = EventSpec(*key, a, d, lower, through, assignments.get(key))
            events.append(event)
        for first, second in zip(stops, stops[1:]):
            duration = time_seconds(second.arrival_time) - time_seconds(first.departure_time)
            if duration <= 0:
                raise ProblemError('不同相邻节点的计划区间运行时长须为正', 'INVALID_INPUT')
            segment_key = f'{first.station_code}->{second.station_code}'
            resource = resources.get(train.train_id, {}).get(segment_key, segment_key + ':FORWARD')
            if not isinstance(resource, str) or not resource:
                raise ProblemError('区间资源ID无效', 'INVALID_INPUT')
            run = RunSpec(train.train_id, first.station_code, second.station_code, resource,
                          'FORWARD', run_overrides.get((train.train_id, first.station_code, second.station_code),
                                                       section_lower(duration, run_ratio)), duration)
            runs.append(run)
    if not routes:
        assumptions.append('RECORDED_CONTIGUOUS_SPAN_AS_RESEARCH_ROUTE')
    if not resources:
        assumptions.append('SHARED_FORWARD_SEGMENT_RESOURCE_ASSUMED')
    assumptions.append('NO_UNCONFIRMED_NEW_STATION_OVERTAKE')
    if m0a:
        assumptions.extend((M0A_POLICY_TAG, 'PLANNED_TRANSITIONS_NOT_PHYSICAL_PERMISSIONS',
                            'PLATFORM_RESOURCES_NOT_MODELED'))
    event_lookup = {e.key: e for e in events}
    run_keys = {(r.train, r.origin, r.destination) for r in runs}
    if set(run_overrides)-run_keys or (set(dwell_overrides)|set(assignments))-set(event_lookup):
        raise ProblemError('逐车约束引用输入路径以外的节点或区间', 'INVALID_INPUT')
    train_ids = {t.train_id for t in trains}
    if (set(routes)|set(resources))-train_ids:
        raise ProblemError('路径或区间资源引用未知列车', 'INVALID_INPUT')
    for tid, mapping in resources.items():
        legal = {f'{r.origin}->{r.destination}' for r in runs if r.train == tid}
        if set(mapping)-legal:
            raise ProblemError('区间资源引用路径以外的区段', 'INVALID_INPUT')
    if resources and any(f'{r.origin}->{r.destination}' not in resources.get(r.train,{}) for r in runs):
        assumptions.append('PARTIAL_RESOURCES_DEFAULT_TO_SHARED_FORWARD_RESEARCH_RESOURCE')
    return events, runs, event_lookup, permitted, assumptions


def _resource_orders(topology, events, runs, event_lookup, permitted, m0a):
    at_station = defaultdict(list)
    incoming = defaultdict(list)
    outgoing = defaultdict(list)
    for event in events:
        at_station[event.station].append(event)
    for run in runs:
        incoming[run.destination].append(run)
        outgoing[run.origin].append(run)
    orders = {}
    arr_orders = {}
    dep_orders = {}
    for station in topology:
        rows = at_station[station]
        ids = [e.train for e in rows]
        predecessors = [orders[r.resource] for r in incoming[station] if r.resource in orders]
        arrival_order = (sorted(ids, key=lambda tid: (event_lookup[(tid, station)].arrival, tid))
                         if m0a else _stable_order(ids, predecessors, {e.train: e.arrival for e in rows}))
        arr_orders[station] = arrival_order
        if m0a or station in permitted:
            departure_order = sorted(ids, key=lambda tid: (event_lookup[(tid, station)].departure, tid))
        else:
            departure_order = list(arrival_order)
        dep_orders[station] = departure_order
        grouped = defaultdict(set)
        for run in outgoing[station]:
            grouped[run.resource].add(run.train)
        for resource, train_ids in grouped.items():
            if resource in orders:
                raise ProblemError('同一物理区段资源被用于不一致的拓扑位置', 'INVALID_INPUT')
            orders[resource] = [tid for tid in departure_order if tid in train_ids]
    return orders, arr_orders, dep_orders


def _assign_platforms(events, station_map, arr_orders, dep_orders, permitted, m0a, assumptions):
    # Fixed model platforms are an explicit macro abstraction, not physical assignments.
    positions = {station: {tid: i for i, tid in enumerate(ids)} for station, ids in arr_orders.items()}
    replaced = []
    platform_orders = defaultdict(list)
    for event in events:
        station = station_map[event.station]
        platform = event.platform
        if not m0a and station.node_type != 'line_post' and station.track_count > 0:
            capacity = max(1, station.track_count)
            if platform is None:
                position = positions[event.station][event.train]
                platform = f'{event.station}:MACRO_PLATFORM:{position % capacity}'
                if event.station in permitted:
                    raise ProblemError('越行许可必须提供显式站内轨道分配')
                if 'FIXED_MACRO_PLATFORM_ASSIGNMENT' not in assumptions:
                    assumptions.append('FIXED_MACRO_PLATFORM_ASSIGNMENT')
            platform_orders[(event.station, platform)].append(event.train)
        replaced.append(EventSpec(event.train, event.station, event.arrival, event.departure,
                                  event.dwell, event.through, platform))
    for (station, platform), ids in platform_orders.items():
        ids.sort(key=positions[station].__getitem__)
    by_station = defaultdict(dict)
    for event in replaced:
        by_station[event.station][event.train] = event.platform
    for station in arr_orders:
        names = set(by_station[station].values()) - {None}
        if len(names) > max(1, station_map[station].track_count):
            raise ProblemError('显式站内轨道分配超过配置宏观容量', 'INVALID_INPUT')
    for station in permitted:
        # Within each platform, departure ranks must increase in arrival order.
        ranks = {tid: i for i, tid in enumerate(dep_orders[station])}
        last_rank = {}
        for tid in arr_orders[station]:
            platform = by_station[station][tid]
            if ranks[tid] < last_rank.get(platform, -1):
                raise ProblemError('同一站内轨道不能执行该越行', 'INVALID_INPUT')
            last_rank[platform] = ranks[tid]
    return replaced, platform_orders


def _pair_headways(cfg, orders):
    pairs = tuple((p['resource_id'], p['first_train'], p['second_train'],
                   _integer(p['departure_seconds'], 'pair_departure_headway'),
                   _integer(p['arrival_seconds'], 'pair_arrival_headway'))
                  for p in cfg.get('pair_headways', []))
    if len({row[:3] for row in pairs}) != len(pairs):
        raise ProblemError('车次对间隔重复定义', 'INVALID_INPUT')
    for resource, first, second, _, _ in pairs:
        if resource not in orders or first not in orders[resource] or second not in orders[resource] or first == second:
            raise ProblemError('车次对间隔引用未知共享资源', 'INVALID_INPUT')
    return pairs


def _frozen_events(cfg, event_lookup):
    frozen = []
    for row in cfg.get('frozen_events', []):
        key = row['train_id'], row['station_code']
        if key not in event_lookup:
            raise ProblemError('冻结事件不在输入路径内', 'INVALID_INPUT')
        for name, side in (('arrival_seconds', 0), ('departure_seconds', 1)):
            if name in row:
                frozen.append((key[0], key[1], side, _integer(row[name], name)))
    horizon = cfg.get('horizon_end')
    if len({row[:3] for row in frozen}) != len(frozen):
        raise ProblemError('同一冻结事件重复定义', 'INVALID_INPUT')
    if horizon is not None:
        _integer(horizon, 'horizon_end')
    return tuple(frozen), horizon


def compile_problem(trains, stations, *, headway_time=None, min_stop_time=None,
                    constraint_profile=None, problem_spec=None):
    """Compile canonical bounds before dispatching to an algorithm.

    Explicit fixtures may provide resources/permissions. Missing physical events
    are rejected rather than interpolated as historical observations.
    """
    if not trains or not stations:
        raise ProblemError('模型须包含非空列车集合与拓扑节点', 'INVALID_INPUT')
    if problem_spec is not None:
        return _reuse_problem(trains, stations, problem_spec)

    cfg = dict(constraint_profile or {})
    profile, m0a = _profile_policy(cfg)
    topology, station_map, indices = _station_topology(stations, cfg)
    headway = DispatchEnvConfig.headway_time() if headway_time is None else headway_time
    minimum_stop = DispatchEnvConfig.min_stop_time() if min_stop_time is None else min_stop_time
    _integer(headway, 'headway_time')
    _integer(minimum_stop, 'min_stop_time')
    dep_h = _integer(cfg.get('departure_headway', headway), 'departure_headway')
    arr_h = _integer(cfg.get('arrival_headway', headway), 'arrival_headway')
    clearance = _integer(cfg.get('platform_clearance', 0), 'platform_clearance')

    events, runs, event_lookup, permitted, assumptions = _compile_events_and_runs(
        trains, cfg, station_map, indices, minimum_stop=minimum_stop, m0a=m0a)
    orders, arr_orders, dep_orders = _resource_orders(
        topology, events, runs, event_lookup, permitted, m0a)
    replaced, platform_orders = _assign_platforms(
        events, station_map, arr_orders, dep_orders, permitted, m0a, assumptions)
    pairs = _pair_headways(cfg, orders)
    frozen, horizon = _frozen_events(cfg, event_lookup)
    return ProblemSpec(
        events=tuple(sorted(replaced, key=lambda e: (e.train, indices[e.station]))),
        runs=tuple(sorted(runs, key=lambda r: (r.train, indices[r.origin], r.resource))),
        topology=topology,
        stations=tuple(StationSpec(s, station_map[s].node_type, station_map[s].track_count) for s in topology),
        fixed_orders=tuple((r, tuple(ids)) for r, ids in sorted(orders.items())),
        station_arrival_orders=tuple((s, tuple(ids)) for s, ids in arr_orders.items()),
        station_departure_orders=tuple((s, tuple(ids)) for s, ids in dep_orders.items()),
        permitted_stations=tuple(sorted(permitted)),
        platform_orders=tuple((s, p, tuple(ids)) for (s, p), ids in sorted(platform_orders.items())),
        departure_headway=dep_h,
        arrival_headway=arr_h,
        pair_headways=pairs,
        platform_clearance=clearance,
        frozen_events=frozen,
        horizon_end=horizon,
        profile=profile,
        assumptions=tuple(assumptions),
        provenance=cfg.get('provenance', 'TIMETABLE_DERIVED_RESEARCH_BOUNDS'),
    )
