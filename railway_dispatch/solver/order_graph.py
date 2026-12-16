"""Fixed resource-order constraints and exact earliest macro event times."""
from collections import defaultdict, deque
from solver.problem import ProblemError, _stable_order


class FixedOrderInfeasible(ProblemError):
    def __init__(self, message, certificate):
        super().__init__(message, 'PROVEN_INFEASIBLE')
        self.certificate = certificate
        self.certificate.setdefault('proof_scope', 'SPECIFIED_FIXED_RESOURCE_ORDER')


def constraint_edges(spec, orders, preserve_durations=False):
    if spec.model_policy == 'M0_A' and orders != spec.orders():
        raise ProblemError('M0-A不能改变图定区间队列', 'INVALID_INPUT')
    events = spec.event_map()
    edges = []
    for e in spec.events:
        dwell = max(e.dwell, e.departure-e.arrival) if preserve_durations else e.dwell
        edges.append(((*e.key, 0), (*e.key, 1), dwell))
        if e.through:
            edges.append(((*e.key, 1), (*e.key, 0), 0))
    grouped = defaultdict(dict)
    incoming = defaultdict(dict)
    for run in spec.runs:
        minimum = max(run.minimum, run.planned) if preserve_durations else run.minimum
        edges.append(((run.train, run.origin, 1), (run.train, run.destination, 0), minimum))
        grouped[run.resource][run.train] = run
        incoming[run.destination][run.resource] = orders[run.resource]
    if set(orders) != set(grouped):
        raise ProblemError('候选资源排列不完整', 'INVALID')
    for resource, runs in grouped.items():
        ids = orders[resource]
        if len(ids) != len(set(ids)) or set(ids) != set(runs):
            raise ProblemError('候选资源排列列车集合错误', 'INVALID')
        pairs = ((ids[i], ids[j]) for i in range(len(ids)) for j in range(i+1, len(ids))) if spec.pair_headways else zip(ids, ids[1:])
        for first, second in pairs:
            left, right = runs[first], runs[second]
            dep, arr = spec.headway(first, second, resource)
            edges.append(((first, left.origin, 1), (second, right.origin, 1), dep))
            edges.append(((first, left.destination, 0), (second, right.destination, 0), arr))
    # The M0-A core explicitly excludes station platform occupancy resources.
    if spec.model_policy == 'M0_A':
        return edges
    # A fixed platform may be used by successive trains; never an entire section.
    by_station = defaultdict(list)
    for event in spec.events:
        by_station[event.station].append(event)
    for station, rows in by_station.items():
        arrival_order = _stable_order([e.train for e in rows], incoming[station].values(),
                                     {e.train: e.arrival for e in rows})
        platforms = defaultdict(list)
        for tid in arrival_order:
            event = events[(tid, station)]
            if event.platform is not None:
                platforms[event.platform].append(tid)
        for ids in platforms.values():
            for first, second in zip(ids, ids[1:]):
                edges.append(((first, station, 1), (second, station, 0), spec.platform_clearance))
    return edges


def earliest_times(spec, floors, orders, preserve_durations=False, runtime_check=None, candidate=None):
    """All edge weights are nonnegative. Positive SCC edges certify infeasibility.

    Zero-weight SCCs are contracted, then a topological longest-path calculation
    yields the componentwise earliest feasible schedule for this explicit order.
    """
    nodes = [(e.train, e.station, side) for e in spec.events for side in (0, 1)]
    edges = constraint_edges(spec, orders, preserve_durations)
    forward = {n: [] for n in nodes}
    reverse = {n: [] for n in nodes}
    for first, second, weight in edges:
        forward[first].append(second)
        reverse[second].append(first)
    visited = set()
    finish = []
    for start in nodes:
        if start in visited:
            continue
        stack = [(start, False)]
        while stack:
            node, done = stack.pop()
            if done:
                finish.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((n, False) for n in forward[node] if n not in visited)
    component = {}
    component_count = 0
    for start in reversed(finish):
        if start in component:
            continue
        index = component_count
        component_count += 1
        pending = [start]
        while pending:
            node = pending.pop()
            if node in component:
                continue
            component[node] = index
            pending.extend(n for n in reverse[node] if n not in component)
    count = max(component.values(), default=-1)+1
    adjacency = [dict() for _ in range(count)]
    indegree = [0]*count
    for first, second, weight in edges:
        i, j = component[first], component[second]
        if i == j:
            if weight > 0:
                # Exhibit the positive edge plus a return path in the same SCC.
                weighted = defaultdict(list)
                for left, right, distance in edges:
                    if component[left] == i and component[right] == i:
                        weighted[left].append((right,distance))
                parents = {second: None}
                pending = deque([second])
                while pending and first not in parents:
                    current = pending.popleft()
                    for next_node, distance in weighted[current]:
                        if next_node not in parents:
                            parents[next_node] = (current,distance)
                            pending.append(next_node)
                returning = []
                node = first
                while node != second:
                    previous, distance = parents[node]
                    returning.append([previous,node,distance])
                    node = previous
                cycle = [[first,second,weight]]+list(reversed(returning))
                raise FixedOrderInfeasible('固定资源排序存在正权约束环',
                    {'type': 'POSITIVE_CYCLE', 'cycle': cycle, 'total_weight': sum(e[2] for e in cycle)})
        else:
            if j not in adjacency[i]:
                indegree[j] += 1
            adjacency[i][j] = max(adjacency[i].get(j, 0), weight)
    lower = [0]*count
    frozen = {(tid, station, side): time for tid, station, side, time in spec.frozen_events}
    for event in spec.events:
        offset = floors.get(event.key, 0)
        for side, original in ((0, event.arrival), (1, event.departure)):
            node = (*event.key, side)
            candidate_floor = candidate[event.key][side] if candidate is not None else 0
            lower[component[node]] = max(lower[component[node]], original+offset, frozen.get(node, 0), candidate_floor)
    queue = deque(i for i, degree in enumerate(indegree) if degree == 0)
    while queue:
        if runtime_check:
            runtime_check()
        i = queue.popleft()
        for j, weight in adjacency[i].items():
            lower[j] = max(lower[j], lower[i]+weight)
            indegree[j] -= 1
            if indegree[j] == 0:
                queue.append(j)
    result = {node: lower[component[node]] for node in nodes}
    for node, time in frozen.items():
        if result[node] != time:
            raise FixedOrderInfeasible('冻结事件与该资源排序的时间下限矛盾',
                                      {'type': 'FROZEN_EVENT_CONFLICT', 'node': node,
                                       'required': result[node], 'frozen': time})
    if spec.horizon_end is not None and any(t > spec.horizon_end for t in result.values()):
        raise FixedOrderInfeasible('固定资源排序超出声明时域', {'type': 'HORIZON_CONFLICT'})
    return {e.key: [result[(*e.key, 0)], result[(*e.key, 1)]] for e in spec.events}
