# -*- coding: utf-8 -*-

from typing import List, Dict, Tuple, Set, Optional, Any
from dataclasses import dataclass

from models.data_models import Train, Station, DelayInjection
from config import DispatchEnvConfig
from solver.contract import time_seconds, dwell_lower, section_lower, departure_interval, objective_value, OBJECTIVES
from solver.problem import compile_problem, Schedule, ProblemError
from solver.runtime import RuntimeStop


@dataclass
class SolveResult:
    success: bool
    optimized_schedule: Dict[str, List[Dict]]
    delay_statistics: Dict[str, Any]
    computation_time: float
    message: str = ""
    metadata: Optional[Dict[str, Any]] = None


class BaseSolver:
    """
    原始求解器公共基类

    提供所有求解器共用的基础设施：
    - 时间转换工具（时分秒 ↔ 秒）
    - 初始解构建（FCFS+延误注入）
    - 固定当前列车顺序的差分约束闭包及正权环拒绝
    - 停站/区间冗余压缩（统一约束与MIP对齐）
    - ISC压缩循环
    - 结果构建
    """

    preserve_planned_durations = False

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: Optional[int] = None,
        min_stop_time: Optional[int] = None,
        min_departure_interval: Optional[int] = None,
        problem_spec=None,
        constraint_profile=None,
    ):
        self.trains = trains
        self.stations = stations
        self.headway_time = (
            headway_time
            if headway_time is not None
            else DispatchEnvConfig.headway_time()
        )
        self.min_stop_time = (
            min_stop_time
            if min_stop_time is not None
            else DispatchEnvConfig.min_stop_time()
        )
        self.min_departure_interval = (
            min_departure_interval
            if min_departure_interval is not None
            else DispatchEnvConfig.min_departure_interval()
        )

        # 通用索引
        self.station_names = {s.station_code: s.station_name for s in stations}
        self.station_track_count = {s.station_code: s.track_count for s in stations}
        self.train_ids = [t.train_id for t in trains]
        self.station_codes = [s.station_code for s in stations]
        self._explicit_departure_interval = min_departure_interval
        self.optimization_objective = 'min_total_delay'
        self._initial_delays = {}
        for name in ('headway_time', 'min_stop_time', 'min_departure_interval'):
            parameter = getattr(self, name)
            if isinstance(parameter, bool) or not isinstance(parameter, int) or parameter < 0:
                raise ValueError(f'{name}必须为非负整数秒')
        if len(set(self.train_ids)) != len(self.train_ids) or len(set(self.station_codes)) != len(self.station_codes):
            raise ValueError('列车或车站编码重复')
        if any(s.track_count < 0 for s in stations):
            raise ValueError('股道数量不能为负')
        for train in trains:
            seen = set(); last_dep = -1
            for stop in train.schedule.stops:
                arr, dep = time_seconds(stop.arrival_time), time_seconds(stop.departure_time)
                if stop.station_code not in self.station_codes or stop.station_code in seen or arr > dep or arr < last_dep:
                    raise ValueError(f'列车{train.train_id}站序、节点或时刻无效；跨日需使用24小时以上扩展时刻')
                seen.add(stop.station_code); last_dep = dep

        # 预加载区间运行时间
        self.min_running_times = self._load_min_running_times()
        self.original_running_times = self._load_original_running_times()
        self._prepare_timetable_index()
        self.bind_problem(compile_problem(trains, stations, headway_time=self.headway_time,
                                         min_stop_time=self.min_stop_time,
                                         constraint_profile=constraint_profile, problem_spec=problem_spec))
        self.time_limit = None
        self.cancel_event = None
        self._runtime_start = None
        self._request_budget_started_at = None
        self._best_feasible = None

    def _prepare_timetable_index(self):
        """Refresh per-solve timetable facts; no candidate-dependent edges cached."""
        self._original_times = {}
        self._station_stopping_keys = {s.station_code: [] for s in self.stations}
        for train in self.trains:
            for stop in train.schedule.stops:
                key = (train.train_id, stop.station_code)
                arr = self.time_to_seconds(stop.arrival_time)
                dep = self.time_to_seconds(stop.departure_time)
                self._original_times[key] = (arr, dep)
                if dep > arr:
                    self._station_stopping_keys[stop.station_code].append(key)
        self._train_edge_cache = {}

    # ------------------------------------------------------------------
    # 时间转换（静态方法）
    # ------------------------------------------------------------------
    @staticmethod
    def time_to_seconds(time_str: str) -> int:
        """将 HH:MM 或 HH:MM:SS 转换为秒数"""
        return time_seconds(time_str)

    @staticmethod
    def seconds_to_time(seconds: int) -> str:
        """将秒数转换为 HH:MM:SS"""
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        return f"{h:02d}:{m:02d}:{s:02d}"

    # ------------------------------------------------------------------
    # 复制节点时间列表
    # ------------------------------------------------------------------
    @staticmethod
    def copy_schedule(schedule: Dict) -> Dict:
        """schedule结构: {(train_id, station_code): [arr_sec, dep_sec]}"""
        return Schedule({k: [v[0], v[1]] for k, v in schedule.items()}, getattr(schedule, 'orders', {}))

    # ------------------------------------------------------------------
    # 列车/车站辅助查询
    # ------------------------------------------------------------------
    def _get_stations_for_train(self, train: Train) -> List[str]:
        """获取列车经过的所有车站代码"""
        if (
            train.schedule
            and train.schedule.stops
            and isinstance(train.schedule.stops, (list, tuple))
        ):
            return [
                stop.station_code
                for stop in train.schedule.stops
                if hasattr(stop, "station_code")
            ]
        return []

    def _get_original_stop_duration(self, train: Train, station_code: str) -> int:
        """获取列车在指定车站的原始停站时间（秒）"""
        if not train.schedule or not train.schedule.stops:
            return DispatchEnvConfig.get("constraints.default_stop_time", 180)
        for stop in train.schedule.stops:
            if stop.station_code == station_code:
                arr = self.time_to_seconds(stop.arrival_time)
                dep = self.time_to_seconds(stop.departure_time)
                return dep - arr
        return DispatchEnvConfig.get("constraints.default_stop_time", 180)

    # ------------------------------------------------------------------
    # 区间运行时间
    # ------------------------------------------------------------------
    def _load_min_running_times(self) -> Dict[Tuple[str, str], int]:
        """加载所有列车区间运行时间的最小值"""
        section_times: Dict[Tuple[str, str], int] = {}
        for train in self.trains:
            if (
                not train.schedule
                or not train.schedule.stops
                or not isinstance(train.schedule.stops, (list, tuple))
            ):
                continue
            stops = train.schedule.stops
            for i in range(len(stops) - 1):
                from_station = stops[i].station_code
                to_station = stops[i + 1].station_code
                from_dep = self.time_to_seconds(stops[i].departure_time)
                to_arr = self.time_to_seconds(stops[i + 1].arrival_time)
                running_time = to_arr - from_dep
                if running_time <= 0:
                    continue
                key = (from_station, to_station)
                if key not in section_times or running_time < section_times[key]:
                    section_times[key] = running_time
        return section_times

    def _get_min_section_time(self, from_station: str, to_station: str) -> int:
        """获取两站之间的最小区间运行时间（全局最小值）"""
        return self.min_running_times.get(
            (from_station, to_station),
            DispatchEnvConfig.get("constraints.default_min_section_time", 600),
        )

    def _get_train_original_section_time(self, train: Train, from_station: str, to_station: str) -> int:
        """获取特定列车在指定区间的原始运行时间（公平性关键：不取平均值）"""
        if (
            train.schedule
            and train.schedule.stops
            and isinstance(train.schedule.stops, (list, tuple))
        ):
            stops = train.schedule.stops
            for i in range(len(stops) - 1):
                if stops[i].station_code == from_station and stops[i + 1].station_code == to_station:
                    from_dep = self.time_to_seconds(stops[i].departure_time)
                    to_arr = self.time_to_seconds(stops[i + 1].arrival_time)
                    running_time = to_arr - from_dep
                    if running_time >= 0:
                        return running_time
        return self._get_original_section_time(from_station, to_station)

    def _load_original_running_times(self) -> Dict[Tuple[str, str], int]:
        """加载区间原始运行时间（所有列车的平均值）"""
        section_times: Dict[Tuple[str, str], List[int]] = {}
        for train in self.trains:
            if (
                not train.schedule
                or not train.schedule.stops
                or not isinstance(train.schedule.stops, (list, tuple))
            ):
                continue
            stops = train.schedule.stops
            for i in range(len(stops) - 1):
                from_station = stops[i].station_code
                to_station = stops[i + 1].station_code
                from_dep = self.time_to_seconds(stops[i].departure_time)
                to_arr = self.time_to_seconds(stops[i + 1].arrival_time)
                running_time = to_arr - from_dep
                if running_time <= 0:
                    continue
                key = (from_station, to_station)
                section_times.setdefault(key, []).append(running_time)
        return {
            key: sum(values) // len(values)
            for key, values in section_times.items()
        }

    def _get_original_section_time(self, from_station: str, to_station: str) -> int:
        """获取指定区间的原始平均运行时间"""
        key = (from_station, to_station)
        default_time = DispatchEnvConfig.get("constraints.default_min_section_time", 600)
        return self.original_running_times.get(key, default_time)

    def _get_delay_target_station(self, train: Train, injected) -> str:
        """获取延误实际作用的目标车站代码（处理区间延误映射到下一站）"""
        location = injected.location
        location_type = getattr(location, 'location_type', 'station')
        station_code = getattr(location, 'station_code', '')
        if location_type == 'section' and station_code:
            stations = self._get_stations_for_train(train)
            if station_code in stations:
                idx = stations.index(station_code)
                if idx + 1 < len(stations):
                    target = stations[idx + 1]
                    section_id = getattr(location, 'section_id', None)
                    if section_id and section_id != f"{station_code}-{target}":
                        raise ValueError("延误区间与列车实际相邻站序不一致")
                    return target
            raise ValueError("区间入口不在列车路径内或没有下游站")
        return station_code

    # ------------------------------------------------------------------
    # 原始时刻表
    # ------------------------------------------------------------------
    def get_original_schedule(self) -> Dict[str, List[Dict]]:
        """获取原始时刻表（所有 delay_seconds=0）"""
        schedule: Dict[str, List[Dict]] = {}
        for train in self.trains:
            stops = []
            if (
                train.schedule
                and train.schedule.stops
                and isinstance(train.schedule.stops, (list, tuple))
            ):
                for stop in train.schedule.stops:
                    if hasattr(stop, "station_code"):
                        arr = getattr(stop, "arrival_time", "")
                        dep = getattr(stop, "departure_time", "")
                        stops.append({
                            "station_code": stop.station_code,
                            "station_name": getattr(stop, "station_name", stop.station_code),
                            "arrival_time": arr,
                            "departure_time": dep,
                            "original_arrival": arr,
                            "original_departure": dep,
                            "delay_seconds": 0,
                        })
            schedule[train.train_id] = stops
        return schedule

    # ==================================================================
    # 共享算子（消除各求解器之间的~2000行重复代码）
    # ==================================================================

    # ── 停站冗余计算 ──
    def _get_stop_time_redundancy(self, train: Train, station_code: str) -> int:
        """获取指定站的停站冗余时间（与MIP/FCFS口径一致）"""
        original_duration = self._get_original_stop_duration(train, station_code)
        if original_duration <= 0:
            return 0
        min_stop_ratio = DispatchEnvConfig.get("constraints.min_stop_ratio", 0.5)
        min_duration = min(original_duration, max(self.min_stop_time, int(original_duration * min_stop_ratio)))
        return original_duration - min_duration

    def _get_effective_min_stop(self, train: Optional[Train], station_code: str) -> int:
        """
        获取有效最小停站时间（考虑冗余压缩约束，与MIP/ISC压缩对齐）

        用于swap/reorder等操作中确保压缩后停站不低于合理下限。
        避免swap函数使用裸min_stop_time导致过度压缩（如600s→120s）。
        """
        if train is None:
            return 0
        original_duration = self._get_original_stop_duration(train, station_code)
        return self._spec_events[(train.train_id, station_code)].dwell

    # ── 初始解构建（统一FCFS+延误注入） ──
    def build_initial_schedule(
        self, delay_injection: DelayInjection, allow_compression=False
    ) -> Tuple[Dict, Set[str], Dict[Tuple[str, str], int]]:
        """FCFS构造初始解：复制原始时刻表 + 注入延误"""
        import time
        # Public adapters set the request start before native construction.
        # Native direct calls retain the documented initial-schedule start.
        self._runtime_start = self._request_budget_started_at if self._request_budget_started_at is not None else time.perf_counter()
        self._best_feasible = None
        self.check_runtime()
        self._prepare_timetable_index()
        schedule = Schedule(orders=self.problem_spec.orders())
        for train in self.trains:
            if (not train.schedule or not train.schedule.stops
                    or not isinstance(train.schedule.stops, (list, tuple))):
                continue
            for stop in train.schedule.stops:
                schedule[(train.train_id, stop.station_code)] = [
                    self.time_to_seconds(stop.arrival_time),
                    self.time_to_seconds(stop.departure_time),
                ]

        affected_trains: Set[str] = set()
        initial_delays: Dict[Tuple[str, str], int] = {}

        for injected in delay_injection.injected_delays:
            train = next((t for t in self.trains if t.train_id == injected.train_id), None)
            if train is None:
                raise ValueError(f"未知注入列车: {injected.train_id}")
            if injected.location.location_type not in ('station', 'section'):
                raise ValueError('未知延误位置类型')
            station_code = self._get_delay_target_station(train, injected)
            key = (train.train_id, station_code)
            if key not in schedule:
                raise ValueError(f"注入节点不在列车路径内: {key}")
            delay_sec = injected.initial_delay_seconds
            if delay_sec < 0:
                raise ValueError('注入延误不能为负')
            # Each injection is a floor relative to the original timetable.
            # Duplicate observations at one node use the strongest floor.
            initial_delays[key] = max(initial_delays.get(key, 0), delay_sec)
            if delay_sec > 0:
                affected_trains.add(train.train_id)
        self._initial_delays = dict(initial_delays)
        for train in self.trains:
            offset = 0
            for stop in train.schedule.stops:
                key = (train.train_id, stop.station_code)
                offset = max(offset, initial_delays.get(key, 0))
                schedule[key] = [v + offset for v in schedule[key]]
        # Initialization computes a fresh closure, without retaining trial offsets.
        try:
            self.propagate_delays(schedule, allow_compression=allow_compression, rebuild=True)
        except ProblemError as exc:
            if exc.status != 'PROVEN_INFEASIBLE' or allow_compression:
                raise
            if self.preserve_planned_durations:
                exc.status = 'NO_SOLUTION_FOUND'
                exc.certificate['proof_scope'] = 'FIXED_ORDER_PLANNED_DURATION_SUBSPACE'
                raise
            # A failed conservative initializer is not a proof for relaxed timings.
            self.propagate_delays(schedule, allow_compression=True, rebuild=True)
        return schedule, affected_trains, initial_delays

    def set_objective(self, objective):
        if objective not in OBJECTIVES:
            raise ValueError(f'不支持的优化目标: {objective}')
        self.optimization_objective = objective

    def compute_objective(self, schedule):
        rows = {t.train_id: [max(0, schedule[(t.train_id, stop.station_code)][1] -
            self._original_times[(t.train_id, stop.station_code)][1]) for stop in t.schedule.stops] for t in self.trains}
        return objective_value(rows, self.optimization_objective)

    def _constraint_edges(self, schedule, allow_compression=True):
        from solver.order_graph import constraint_edges
        orders = getattr(schedule, 'orders', None) or self.problem_spec.orders()
        return constraint_edges(self.problem_spec, orders, not allow_compression)

    def propagate_delays(self, schedule: Dict, allow_compression=True, rebuild=False):
        from solver.order_graph import earliest_times
        from rules.ttr_validator import validate_ttr
        orders = getattr(schedule, 'orders', None) or self.problem_spec.orders()
        values = earliest_times(self.problem_spec, self._initial_delays, orders,
                                not allow_compression, self.check_runtime,
                                None if rebuild else schedule)
        checked = validate_ttr(self.problem_spec, values, self._initial_delays, orders)
        if not checked.valid:
            raise ProblemError(str(checked.violations[:3]), 'INVALID')
        schedule.clear()
        schedule.update(values)
        if isinstance(schedule, Schedule):
            schedule.orders = {r: list(ids) for r, ids in orders.items()}
        value = checked.objectives[self.optimization_objective]
        if self._best_feasible is None or value < self._best_feasible[0]:
            self._best_feasible = (value, Schedule(values, orders))

    # ── 停站冗余压缩（统一约束，与MIP对齐） ──
    def compress_stop_redundancy(
        self, schedule: Dict, target_train_id: str,
        initial_delays: Dict[Tuple[str, str], int],
        stop_time_redundancy_ratio: Optional[float] = None,
    ) -> bool:
        """压缩停站冗余，返回是否有改进"""
        if stop_time_redundancy_ratio is None:
            stop_time_redundancy_ratio = DispatchEnvConfig.stop_time_redundancy_ratio()

        train = next((t for t in self.trains if t.train_id == target_train_id), None)
        if train is None:
            return False
        train_stations = self._get_stations_for_train(train)
        injection_stations = [
            sc for (tid, sc) in initial_delays if tid == target_train_id
        ]
        earliest_injection_idx = 0
        if injection_stations:
            earliest = min(
                injection_stations,
                key=lambda sc: train_stations.index(sc) if sc in train_stations else 9999,
            )
            if earliest in train_stations:
                earliest_injection_idx = train_stations.index(earliest)

        improved = False
        for i, sc in enumerate(train_stations[:-1]):
            self.check_runtime()
            if i < earliest_injection_idx:
                continue
            arr, dep = schedule[(target_train_id, sc)]
            current_stop = dep - arr
            original_duration = self._get_original_stop_duration(train, sc)
            if original_duration <= 0:
                continue
            redundancy_total = self._get_stop_time_redundancy(train, sc)
            min_duration = original_duration - redundancy_total
            if current_stop <= min_duration or redundancy_total <= 0:
                continue
            # 硬约束：压缩后不得低于effective_min_stop（与MIP对齐）
            max_allowed_compress = int(redundancy_total * stop_time_redundancy_ratio)
            effective_min_stop = self._spec_events[(target_train_id, sc)].dwell
            if current_stop <= effective_min_stop:
                continue
            compress = min(int((current_stop - min_duration) * stop_time_redundancy_ratio),
                          current_stop - effective_min_stop)
            if compress <= 0:
                continue
            new_dep = dep - compress
            original_dep = self.time_to_seconds(
                next(s.departure_time for s in train.schedule.stops
                     if s.station_code == sc)
            )
            min_dep = original_dep + initial_delays.get((target_train_id, sc), 0)
            new_dep = max(new_dep, arr, min_dep)
            actual = dep - new_dep
            if actual > 0:
                schedule[(target_train_id, sc)] = [arr, new_dep]
                improved = True
                for sc_next in train_stations[i + 1:]:
                    an, dn = schedule[(target_train_id, sc_next)]
                    oan = self.time_to_seconds(
                        next(s.arrival_time for s in train.schedule.stops
                             if s.station_code == sc_next)
                    )
                    odn = self.time_to_seconds(
                        next(s.departure_time for s in train.schedule.stops
                             if s.station_code == sc_next)
                    )
                    man = oan + initial_delays.get((target_train_id, sc_next), 0)
                    mdn = odn + initial_delays.get((target_train_id, sc_next), 0)
                    schedule[(target_train_id, sc_next)] = [
                        max(an - actual, man),
                        max(dn - actual, mdn, max(an - actual, man)),
                    ]
        return improved

    # ── 区间冗余压缩（统一约束，与MIP对齐） ──
    def compress_section_redundancy(
        self, schedule: Dict, target_train_id: str,
        initial_delays: Dict[Tuple[str, str], int],
        running_time_redundancy_ratio: Optional[float] = None,
    ) -> bool:
        """压缩区间运行冗余，返回是否有改进"""
        if running_time_redundancy_ratio is None:
            running_time_redundancy_ratio = DispatchEnvConfig.running_time_redundancy_ratio()

        train = next((t for t in self.trains if t.train_id == target_train_id), None)
        if train is None:
            return False
        train_stations = self._get_stations_for_train(train)
        injection_stations = [
            sc for (tid, sc) in initial_delays if tid == target_train_id
        ]
        earliest_injection_idx = 0
        if injection_stations:
            earliest = min(
                injection_stations,
                key=lambda sc: train_stations.index(sc) if sc in train_stations else 9999,
            )
            if earliest in train_stations:
                earliest_injection_idx = train_stations.index(earliest)

        improved = False
        for i, sc in enumerate(train_stations[:-1]):
            self.check_runtime()
            if i < earliest_injection_idx:
                continue
            sc_next = train_stations[i + 1]
            dep_current = schedule[(target_train_id, sc)][1]
            arr_next, dep_next = schedule[(target_train_id, sc_next)]
            current_running = arr_next - dep_current
            original_running = self._get_train_original_section_time(train, sc, sc_next)
            min_safe = int(original_running * DispatchEnvConfig.min_section_time_ratio())
            if current_running <= min_safe:
                continue
            # 硬约束C5: 区间运行时间不得低于effective_min_section (与MIP对齐)
            max_allowed = int((original_running - min_safe) * running_time_redundancy_ratio)
            eff_min_section = self._spec_runs[(target_train_id, sc, sc_next)].minimum
            if current_running <= eff_min_section:
                continue
            compress = min(int((current_running - min_safe) * running_time_redundancy_ratio),
                          current_running - eff_min_section)
            if compress <= 0:
                continue
            new_arr_next = max(arr_next - compress, dep_current + min_safe)
            original_arr_next = self.time_to_seconds(
                next(s.arrival_time for s in train.schedule.stops
                     if s.station_code == sc_next)
            )
            min_arr_next = original_arr_next + initial_delays.get(
                (target_train_id, sc_next), 0
            )
            new_arr_next = max(new_arr_next, min_arr_next)
            actual = arr_next - new_arr_next
            if actual > 0:
                new_dep_next = dep_next - actual
                original_dep_next = self.time_to_seconds(
                    next(s.departure_time for s in train.schedule.stops
                         if s.station_code == sc_next)
                )
                min_dep_next = original_dep_next + initial_delays.get(
                    (target_train_id, sc_next), 0
                )
                new_dep_next = max(new_dep_next, min_dep_next, new_arr_next)
                schedule[(target_train_id, sc_next)] = [new_arr_next, new_dep_next]
                improved = True
                for sc_later in train_stations[train_stations.index(sc_next) + 1:]:
                    al, dl = schedule[(target_train_id, sc_later)]
                    oal = self.time_to_seconds(
                        next(s.arrival_time for s in train.schedule.stops
                             if s.station_code == sc_later)
                    )
                    odl = self.time_to_seconds(
                        next(s.departure_time for s in train.schedule.stops
                             if s.station_code == sc_later)
                    )
                    mal = oal + initial_delays.get((target_train_id, sc_later), 0)
                    mdl = odl + initial_delays.get((target_train_id, sc_later), 0)
                    schedule[(target_train_id, sc_later)] = [
                        max(al - actual, mal),
                        max(dl - actual, mdl, max(al - actual, mal)),
                    ]
        return improved

    # ── ISC压缩循环 ──
    def apply_isc_compression(
        self, schedule: Dict, affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int],
        max_rounds: int = 10,
        stop_time_redundancy_ratio: Optional[float] = None,
        running_time_redundancy_ratio: Optional[float] = None,
    ):
        """迭代停站+区间压缩直至收敛"""
        for _ in range(max_rounds):
            self.check_runtime()
            changed = False
            for tid in sorted(affected_trains):
                if self.compress_stop_redundancy(schedule, tid, initial_delays, stop_time_redundancy_ratio):
                    changed = True
            for tid in sorted(affected_trains):
                if self.compress_section_redundancy(schedule, tid, initial_delays, running_time_redundancy_ratio):
                    changed = True
            if not changed:
                break

    # ── 总延误计算 ──
    def compute_total_delay(self, schedule: Dict) -> int:
        """计算当前时刻表的总延误（秒）"""
        total = 0
        for train in self.trains:
            if not train.schedule or not train.schedule.stops:
                continue
            for stop in train.schedule.stops:
                sc = stop.station_code
                dep_sec = schedule.get((train.train_id, sc), [0, 0])[1]
                total += max(0, dep_sec - self.time_to_seconds(stop.departure_time))
        return total

    def compute_delay_for_trains(self, schedule: Dict, train_ids: Set[str]) -> int:
        """增量计算：仅计算指定列车的总延误"""
        total = 0
        for tid in train_ids:
            train = next((t for t in self.trains if t.train_id == tid), None)
            if train is None or not train.schedule or not train.schedule.stops:
                continue
            for stop in train.schedule.stops:
                sc = stop.station_code
                dep_sec = schedule.get((tid, sc), [0, 0])[1]
                total += max(0, dep_sec - self.time_to_seconds(stop.departure_time))
        return total

    # ── 结果构建 ──
    def build_result(
        self, schedule: Dict, elapsed: float, affected_trains: Set[str],
        message: str = ""
    ) -> SolveResult:
        """构建SolveResult"""
        errors = self.check_schedule(schedule)
        if errors:
            return SolveResult(False, {}, {}, elapsed, '约束检查失败: ' + '; '.join(errors[:5]),
                               {'status': 'invalid', 'validation_errors': errors})
        optimized_schedule: Dict[str, List[Dict]] = {}
        all_delays: List[int] = []
        final_affected: Set[str] = set()

        for train in self.trains:
            train_schedule: List[Dict] = []
            train_has_delay = False
            if (not train.schedule or not train.schedule.stops
                    or not isinstance(train.schedule.stops, (list, tuple))):
                continue
            for stop in train.schedule.stops:
                station_code = stop.station_code
                arr_sec, dep_sec = schedule[(train.train_id, station_code)]
                orig_dep = self.time_to_seconds(stop.departure_time)
                delay_sec = max(0, dep_sec - orig_dep)
                if delay_sec > 0:
                    train_has_delay = True
                all_delays.append(delay_sec)
                train_schedule.append({
                    "station_code": station_code,
                    "station_name": self.station_names.get(station_code, station_code),
                    "arrival_time": self.seconds_to_time(int(arr_sec)),
                    "departure_time": self.seconds_to_time(int(dep_sec)),
                    "original_arrival": stop.arrival_time,
                    "original_departure": stop.departure_time,
                    "delay_seconds": int(delay_sec),
                })
            if train_has_delay:
                final_affected.add(train.train_id)
            optimized_schedule[train.train_id] = train_schedule

        max_delay_val = max(all_delays) if all_delays else 0
        affected_max_delays = [
            max(s.get("delay_seconds", 0) for s in optimized_schedule[tid])
            for tid in final_affected
        ]
        avg_delay = (
            sum(affected_max_delays) / len(affected_max_delays)
            if affected_max_delays else 0
        )
        total_delay = int(sum(all_delays))

        return SolveResult(
            success=True,
            optimized_schedule=optimized_schedule,
            delay_statistics={
                "max_delay_seconds": int(max_delay_val),
                "avg_delay_seconds": float(avg_delay),
                "avg_delay_definition": "affected_train_mean_max_departure_delay",
                "total_delay_seconds": total_delay,
                "affected_trains_count": len(final_affected),
                "fixed_population_avg_max_delay_seconds": sum(affected_max_delays) / len(self.trains) if self.trains else 0.0,
            },
            computation_time=elapsed,
            message=message,
            metadata={'status': 'VALID_MACRO_MODEL', 'objective': self.optimization_objective,
                      'objective_value_seconds': self.compute_objective(schedule),
                       'population_train_ids': list(self.train_ids), 'optimality_proven': False,
                       'resource_orders': getattr(schedule, 'orders', self.problem_spec.orders()),
                       **self.problem_spec.metadata()},
        )

    def check_schedule(self, schedule):
        import json
        from rules.ttr_validator import validate_ttr
        checked = validate_ttr(self.problem_spec, schedule, self._initial_delays,
                               getattr(schedule, 'orders', None))
        self._last_validation = checked
        return [json.dumps(v, ensure_ascii=False) for v in checked.violations]

    def bind_problem(self, problem_spec):
        """Bind a previously compiled immutable request, never algorithm defaults."""
        self.problem_spec = problem_spec
        self._spec_events = problem_spec.event_map()
        self._spec_runs = problem_spec.run_map()

    def configure_native_options(self, options):
        """Native constructors reject ignored keywords and bind runtime controls."""
        allowed = {'problem_spec', 'constraint_profile', 'time_limit', 'cancel_event'}
        if set(options)-allowed:
            raise ProblemError(f'原始求解器不支持参数: {sorted(set(options)-allowed)}', 'INVALID_INPUT')
        self.time_limit = options.get('time_limit')
        self.cancel_event = options.get('cancel_event')

    def check_runtime(self):
        import math
        import time
        event = self.cancel_event
        if event is not None:
            cancelled = event if isinstance(event, bool) else event.is_set() if hasattr(event, 'is_set') else event() if callable(event) else None
            if cancelled is None:
                raise ProblemError('cancel_event必须为布尔值、Event或可调用对象', 'INVALID_INPUT')
            if cancelled:
                raise RuntimeStop('CANCELLED')
        if self.time_limit is not None:
            if isinstance(self.time_limit, bool) or not isinstance(self.time_limit, (int, float)) or not math.isfinite(self.time_limit) or self.time_limit <= 0:
                raise ProblemError('time_limit必须为有限正数秒', 'INVALID_INPUT')
            if self._runtime_start is not None and time.perf_counter()-self._runtime_start >= self.time_limit:
                raise RuntimeStop('TIMEOUT')

    def remaining_time(self):
        import time
        if self.time_limit is None:
            return None
        return max(1e-9, self.time_limit-(time.perf_counter()-self._runtime_start))

    def recover_runtime_result(self, stopped):
        import time
        elapsed = time.perf_counter()-self._runtime_start if self._runtime_start is not None else 0.0
        if stopped.reason == 'CANCELLED' or self._best_feasible is None:
            status = 'CANCELLED' if stopped.reason == 'CANCELLED' else 'NO_SOLUTION_FOUND'
            return SolveResult(False, {}, {}, elapsed, status,
                               {'status': status, 'optimality_proven': False, **self.problem_spec.metadata()})
        result = self.build_result(self._best_feasible[1], elapsed, set(), '预算耗尽，返回已经独立验证的最好候选')
        result.metadata.update(status='FEASIBLE_TIMEOUT', optimality_proven=False)
        return result

    def try_reorder(self, schedule, first_train, second_train, station):
        """Change a licensed outgoing resource queue; rebuild, validate, rollback."""
        from collections import defaultdict
        from solver.problem import _stable_order
        if self.problem_spec.profile != 'P_ORDER' or station not in self.problem_spec.permitted_stations:
            return False
        first = self._spec_events.get((first_train, station))
        second = self._spec_events.get((second_train, station))
        if first is None or second is None or first.platform == second.platform:
            return False
        resources = {r.resource for r in self.problem_spec.runs if r.train == first_train and r.origin == station}
        shared = [r.resource for r in self.problem_spec.runs if r.train == second_train and r.origin == station and r.resource in resources]
        if not shared or not isinstance(schedule, Schedule):
            return False
        backup = self.copy_schedule(schedule)
        changed = False
        for resource in shared:
            ids = schedule.orders[resource]
            i, j = ids.index(first_train), ids.index(second_train)
            if abs(i-j) == 1:
                ids[i], ids[j] = ids[j], ids[i]
                changed = True
        if not changed:
            return False
        incoming = defaultdict(set)
        outgoing = defaultdict(set)
        for run in self.problem_spec.runs:
            incoming[run.destination].add(run.resource)
            outgoing[run.origin].add(run.resource)
        start = self.problem_spec.topology.index(station)
        try:
            for node in self.problem_spec.topology[start+1:]:
                if node in self.problem_spec.permitted_stations:
                    continue
                for resource in outgoing[node]:
                    ids = schedule.orders[resource]
                    schedule.orders[resource] = _stable_order(ids,
                        [schedule.orders[r] for r in incoming[node]],
                        {tid: index for index, tid in enumerate(ids)})
            self.propagate_delays(schedule, rebuild=True)
        except RuntimeStop:
            schedule.clear(); schedule.update(backup)
            raise
        except ProblemError:
            schedule.clear(); schedule.update(backup)
            return False
        except Exception:
            schedule.clear(); schedule.update(backup)
            raise
        return True
