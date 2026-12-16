"""Integer optimization of the project timetable with fixed planned order.

No binary train reordering, route choice or physical track assignment is modeled.
"""
import math
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from pulp import LpProblem, LpVariable, LpMinimize, lpSum, LpStatus, value, PULP_CBC_CMD
from pulp.constants import LpSolutionOptimal, LpSolutionIntegerFeasible
from config import DispatchEnvConfig
from solver.base import BaseSolver, SolveResult
from solver.problem import Schedule, ProblemError
from solver.order_graph import constraint_edges
from solver.runtime import RuntimeStop

class MIPScheduler(BaseSolver):
    def __init__(self, trains, stations, headway_time=None, min_stop_time=None,
                 min_headway_time=None, min_departure_interval=None, problem_spec=None, constraint_profile=None):
        if min_headway_time is not None:
            if headway_time is not None and headway_time != min_headway_time:
                raise ValueError('headway_time与兼容别名min_headway_time不一致')
            headway_time = min_headway_time
        super().__init__(trains, stations, headway_time, min_stop_time, min_departure_interval, problem_spec, constraint_profile)

    def solve(self, delay_injection, objective='min_total_delay', solver_config=None):
        started = time.perf_counter(); cfg = dict(solver_config or {})
        unknown = set(cfg)-{'optimization_objective','time_limit','optimality_gap','backend','warm_start_schedule'}
        if unknown:
            raise ProblemError(f'MIP不支持配置: {sorted(unknown)}','INVALID_INPUT')
        if self.problem_spec.profile != 'P_FIXED':
            raise ProblemError('MIP仅实现固定资源顺序整数模型', 'UNSUPPORTED')
        self.time_limit = cfg.get('time_limit', self.time_limit or DispatchEnvConfig.solver_time_limit())
        self.set_objective(cfg.get('optimization_objective', objective))
        _, affected, floors = self.build_initial_schedule(delay_injection, allow_compression=True)
        keys = [(t.train_id, st.station_code) for t in self.trains for st in t.schedule.stops]
        if not keys:
            return SolveResult(False, {}, {}, time.perf_counter()-started, '没有可求解的列车节点')
        prob = LpProblem('RailwayDispatchFixedOrder', LpMinimize)
        arrival = LpVariable.dicts('arrival', keys, lowBound=0, cat='Integer')
        departure = LpVariable.dicts('departure', keys, lowBound=0, cat='Integer')
        # An equality-defined delay avoids backend omission of the objective
        # constant (-sum of planned departures), including in relative gaps.
        departure_delay = LpVariable.dicts('departure_delay', keys, lowBound=0, cat='Integer')
        train_max = LpVariable.dicts('train_max', self.train_ids, lowBound=0, cat='Integer')
        maximum = LpVariable('maximum_departure_delay', lowBound=0, cat='Integer')
        dep_delays = []
        for train in self.trains:
            for i, stop in enumerate(train.schedule.stops):
                key = (train.train_id, stop.station_code)
                orig_arr = self.time_to_seconds(stop.arrival_time); orig_dep = self.time_to_seconds(stop.departure_time)
                prob += arrival[key] >= orig_arr + floors.get(key, 0)
                prob += departure[key] >= orig_dep + floors.get(key, 0)
                self.check_runtime()
                delta = departure_delay[key]
                prob += delta == departure[key] - orig_dep
                dep_delays.append(delta)
                prob += train_max[train.train_id] >= delta
                prob += maximum >= delta
        variables = {(*key, side): (arrival[key] if side == 0 else departure[key])
                     for key in keys for side in (0, 1)}
        for first, second, weight in constraint_edges(self.problem_spec, self.problem_spec.orders()):
            prob += variables[second] >= variables[first] + weight
        for tid, station, side, fixed_time in self.problem_spec.frozen_events:
            prob += variables[(tid, station, side)] == fixed_time
        if self.problem_spec.horizon_end is not None:
            for variable in variables.values():
                prob += variable <= self.problem_spec.horizon_end
        if self.optimization_objective == 'min_total_delay':
            prob += lpSum(dep_delays)
        elif self.optimization_objective == 'min_max_delay':
            prob += maximum
        else:
            # The fixed denominator does not depend on the computed delays.
            prob += lpSum(train_max.values()) / len(self.trains)
        raw_limit = cfg.get('time_limit', DispatchEnvConfig.solver_time_limit())
        raw_gap = cfg.get('optimality_gap', DispatchEnvConfig.solver_optimality_gap())
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in (raw_limit, raw_gap)):
            raise ValueError('MIP时间限制和optimality_gap须为数值，不能是布尔值或字符串')
        limit = float(raw_limit)
        gap = float(raw_gap)
        if not math.isfinite(limit) or limit <= 0 or not math.isfinite(gap) or not 0 <= gap <= 1:
            raise ValueError('MIP时间限制须为有限正数，optimality_gap须在[0,1]内')
        self.check_runtime()
        limit = min(limit, self.remaining_time() or limit)
        backend = cfg.get('backend', DispatchEnvConfig.mip_backend())
        if backend not in ('highs', 'cbc'):
            raise ValueError(f'未知MIP后端: {backend}')
        warm = cfg.get('warm_start_schedule'); warm_applied = False
        if backend == 'highs':
            from pulp.apis import HiGHS
            if HiGHS().available():
                solver = HiGHS(msg=False, timeLimit=limit, gapRel=gap,
                               threads=max(1, DispatchEnvConfig.mip_highs_threads()))
            else:
                backend = 'cbc'
        if backend == 'cbc':
            if warm:
                for t in self.trains:
                    by_station = {st['station_code']: st for st in warm.get(t.train_id, [])}; deltas = []
                    for st in t.schedule.stops:
                        row = by_station.get(st.station_code)
                        if row is None:
                            raise ValueError('CBC热启动缺少列车节点')
                        key = (t.train_id, st.station_code)
                        arrival[key].setInitialValue(self.time_to_seconds(row['arrival_time']))
                        departure[key].setInitialValue(self.time_to_seconds(row['departure_time']))
                        departure_delay[key].setInitialValue(self.time_to_seconds(row['departure_time'])-self.time_to_seconds(st.departure_time))
                        deltas.append(self.time_to_seconds(row['departure_time'])-self.time_to_seconds(st.departure_time))
                    train_max[t.train_id].setInitialValue(max(deltas, default=0))
                maximum.setInitialValue(max(v.varValue for v in train_max.values()))
                warm_applied = True
            solver = PULP_CBC_CMD(msg=False, timeLimit=limit, gapRel=gap,
                                  warmStart=warm_applied, keepFiles=warm_applied)
        if backend == 'cbc' and warm_applied:
            # CBC on Windows prefixes '.\\' to a mipstart filename. A relative
            # owned temporary path works; an absolute drive path is not read.
            # keepFiles=True is scoped to this directory and cleaned afterwards.
            with TemporaryDirectory(prefix='.railway-cbc-', dir='.') as scratch:
                prob.name = (Path(scratch) / 'model').as_posix()
                prob.solve(solver)
        else:
            prob.solve(solver)
        metadata = {'backend': backend, 'pulp_status': LpStatus[prob.status],
                    'solution_status': prob.sol_status, 'requested_gap': gap,
                    'warm_start_applied': warm_applied, 'order_scope': 'fixed_resource_order',
                    'optimality_proven': False}
        metadata['native_time_limit_seconds'] = limit
        if backend == 'highs' and getattr(prob, 'solverModel', None) is not None:
            model = prob.solverModel; info = model.getInfo()
            bound = float(info.mip_dual_bound); actual_gap = float(info.mip_gap)
            metadata.update(native_status=model.modelStatusToString(model.getModelStatus()),
                            best_bound=bound if math.isfinite(bound) else None,
                            actual_gap=actual_gap if math.isfinite(actual_gap) else None)
        feasible_status = prob.sol_status in (LpSolutionOptimal, LpSolutionIntegerFeasible)
        values = {key: [value(arrival[key]), value(departure[key])] for key in keys}
        finite_integer = all(x is not None and math.isfinite(x) and abs(x-round(x)) <= 1e-5 for row in values.values() for x in row)
        if not feasible_status or not finite_integer or not prob.valid(1e-5):
            if 'Time limit' in str(metadata.get('native_status', '')):
                fallback = self.recover_runtime_result(RuntimeStop('TIMEOUT'))
                fallback.metadata.update(metadata, status='FEASIBLE_TIMEOUT' if fallback.success else 'NO_SOLUTION_FOUND',
                                         optimality_proven=False, incumbent_source='INDEPENDENTLY_VALIDATED_INITIALIZER')
                return fallback
            metadata['status'] = 'NO_SOLUTION_FOUND'
            return SolveResult(False, {}, {}, time.perf_counter()-started,
                               f'MIP未返回完整可行整数解: {metadata["pulp_status"]}', metadata)
        schedule = Schedule({key: [round(x) for x in row] for key, row in values.items()}, self.problem_spec.orders())
        result = self.build_result(schedule, time.perf_counter()-started, affected, '固定图定顺序整数模型返回经检查的可行解')
        actual = self.compute_objective(schedule); model_objective = value(prob.objective)
        if model_objective is None or abs(model_objective-actual) > 1e-5:
            metadata['model_objective_value'] = model_objective
        proven = prob.sol_status == LpSolutionOptimal
        if backend == 'highs':
            integer_scale = len(self.trains) if self.optimization_objective == 'min_avg_delay' else 1
            proven = proven and metadata.get('best_bound') is not None and abs(metadata['best_bound'] - actual) * integer_scale <= 1e-5
        else:
            # CBC/PuLP does not expose the bound here; a positive requested gap
            # cannot be presented as an exact global optimality proof.
            proven = proven and gap == 0
        result.metadata = {**(result.metadata or {}), **metadata,
                           'optimality_proven': bool(proven and result.success),
                           'status': ('OPTIMAL_FIXED_ORDER' if proven else ('FEASIBLE_TIMEOUT' if 'Time limit' in str(metadata.get('native_status', '')) else 'FEASIBLE')) if result.success else 'INVALID'}
        if self.cancel_event is not None:
            # Cancellation is checked after native solve too; no unchecked solution escapes.
            try:
                self.check_runtime()
            except RuntimeStop as stopped:
                if stopped.reason == 'CANCELLED':
                    return self.recover_runtime_result(stopped)
        return result

    def solve_with_adjustment(self, delay_injection, adjustment_minutes=None, objective='min_max_delay'):
        """Compatibility entry; an adjustment-window constraint is not modeled."""
        if adjustment_minutes is not None:
            raise ValueError('当前模型没有adjustment_minutes窗口约束；请调用统一solve接口')
        return self.solve(delay_injection, objective)

def create_mip_scheduler(trains, stations):
    return MIPScheduler(trains, stations)
