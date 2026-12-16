# -*- coding: utf-8 -*-
"""
ILS调度器 — 项目时刻表上的迭代局部搜索。
小扰动+深度LS+SA接受准则。
"""

from typing import List, Dict, Tuple, Set
import time
import random
import math
import logging

from solver.base import BaseSolver, SolveResult
from models.data_models import Train, Station, DelayInjection
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class ILSSolver(BaseSolver):
    """迭代局部搜索 — 深度LS + 小幅扰动 + SA"""

    MAX_ILS_ITERATIONS = DispatchEnvConfig.get("solver.ils.max_ils_iterations")
    INITIAL_TEMP_FACTOR = DispatchEnvConfig.get("solver.ils.initial_temp_factor")
    COOLING_RATE = DispatchEnvConfig.get("solver.ils.cooling_rate")
    MIN_TEMPERATURE = DispatchEnvConfig.get("solver.ils.min_temperature")
    RESTART_LIMIT = DispatchEnvConfig.get("solver.ils.restart_limit")
    PERTURB_TRAINS = DispatchEnvConfig.get("solver.ils.perturb_trains")
    MAX_PERTURB_TRAINS = DispatchEnvConfig.get("solver.ils.max_perturb_trains")
    REORDER_MAX_STATIONS = DispatchEnvConfig.get("solver.ils.reorder_max_stations")
    REORDER_MAX_PAIRS = DispatchEnvConfig.get("solver.ils.reorder_max_pairs")

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_ils_iterations: int = None,
        stop_time_redundancy_ratio: float = None,
        running_time_redundancy_ratio: float = None,
        seed: int = None,
        **kwargs
    ):
        profile = dict(kwargs.get('constraint_profile') or {})
        for key, val in (('stop_time_redundancy_ratio', stop_time_redundancy_ratio),
                         ('running_time_redundancy_ratio', running_time_redundancy_ratio)):
            if val is not None:
                if key in profile and profile[key] != val:
                    raise ValueError('算法比例与ConstraintProfile冲突')
                profile[key] = val
        super().__init__(trains, stations, headway_time, min_stop_time,
                         problem_spec=kwargs.get('problem_spec'), constraint_profile=profile)
        self.configure_native_options(kwargs)

        self.max_ils_iterations = self.MAX_ILS_ITERATIONS if max_ils_iterations is None else max_ils_iterations
        self.max_ls_iterations = DispatchEnvConfig.get("solver.ils.max_ls_iterations")
        self.stop_time_redundancy_ratio = (
            stop_time_redundancy_ratio
            if stop_time_redundancy_ratio is not None
            else DispatchEnvConfig.stop_time_redundancy_ratio()
        )
        self.running_time_redundancy_ratio = (
            running_time_redundancy_ratio
            if running_time_redundancy_ratio is not None
            else DispatchEnvConfig.running_time_redundancy_ratio()
        )
        if isinstance(self.max_ils_iterations, bool) or not isinstance(self.max_ils_iterations, int) or self.max_ils_iterations <= 0:
            raise ValueError('max_ils_iterations必须为正整数')
        if isinstance(self.max_ls_iterations, bool) or not isinstance(self.max_ls_iterations, int) or self.max_ls_iterations <= 0:
            raise ValueError('max_ls_iterations必须为正整数')
        self.seed = seed if seed is not None else DispatchEnvConfig.get("solver.ils.seed")
        self._rng = random.Random(self.seed)
        from solver.search_parameters import validate_settings
        validate_settings(self, 'ils')

    # ══════════════════════════════════════════════════════════════════════
    # 主求解入口
    # ══════════════════════════════════════════════════════════════════════

    def solve(
        self, delay_injection: DelayInjection, objective: str = "min_total_delay"
    ) -> SolveResult:
        t_start = time.time()
        self.set_objective(objective)
        self._rng = random.Random(self.seed)

        # 初始解（BaseSolver共享）
        schedule, affected_trains, initial_delays = self.build_initial_schedule(delay_injection)

        # 零延误早期退出
        total_initial = sum(initial_delays.values())
        if total_initial == 0:
            elapsed = time.time() - t_start
            return self.build_result(schedule, elapsed, affected_trains,
                                     message="ILS: 无初始延误，跳过优化")

        # ISC压缩初始解（与其他求解器一致，已验证改善: 465min < 517min FCFS）
        self.apply_isc_compression(schedule, affected_trains, initial_delays,
                                   stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
                                   running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(schedule)

        # 扩展affected_trains：包含传播后所有实际有延误的列车
        for train in self.trains:
            if not train.schedule or not train.schedule.stops:
                continue
            for stop in train.schedule.stops:
                sc = stop.station_code
                dep = schedule.get((train.train_id, sc), [0, 0])[1]
                if dep > self.time_to_seconds(stop.departure_time):
                    affected_trains.add(train.train_id)
                    break

        # 初始LS（内部已调用propagate_delays，不重复调用以避免二重传播BUG）
        schedule = self._local_search(schedule, affected_trains, initial_delays)
        S_star = self.copy_schedule(schedule)
        f_star = self.compute_objective(S_star)
        S_best = self.copy_schedule(S_star)
        f_best = f_star

        # SA初始化（HSR适配：温度校准使~5分钟劣化解有~50%接受概率）
        T0 = max(f_star * self.INITIAL_TEMP_FACTOR, 30.0)
        T = T0
        no_improve = 0
        perturb_strength = self.PERTURB_TRAINS
        local_search_count = 0

        # ILS主循环
        for iteration in range(self.max_ils_iterations):
            # Perturb: bottleneck站随机交换尝试（内部已propagate）
            S_prime = self._perturb(S_star, affected_trains, initial_delays, perturb_strength)

            # LocalSearch: 瓶颈站重排序（内部已propagate）
            S_double_prime = self._local_search(S_prime, affected_trains, initial_delays)
            f_double_prime = self.compute_objective(S_double_prime)
            local_search_count += 1

            # AcceptanceCriterion (Metropolis)
            delta = f_double_prime - f_star
            if delta < 0:
                S_star = S_double_prime
                f_star = f_double_prime
                no_improve = 0
                perturb_strength = self.PERTURB_TRAINS
            elif T > 0 and self._rng.random() < math.exp(-delta / T):
                S_star = S_double_prime
                f_star = f_double_prime
                no_improve += 1
            else:
                no_improve += 1

            if f_star < f_best:
                S_best = self.copy_schedule(S_star)
                f_best = f_star

            # 降温
            T = max(T * self.COOLING_RATE, self.MIN_TEMPERATURE)

            # 停滞检测 → 强扰动重启
            if no_improve >= self.RESTART_LIMIT:
                perturb_strength = min(perturb_strength + 1, self.MAX_PERTURB_TRAINS)
                S_star = self._strong_perturb(S_star, affected_trains, initial_delays, perturb_strength)
                f_star = self.compute_objective(S_star)
                if f_star < f_best:
                    S_best = self.copy_schedule(S_star)
                    f_best = f_star
                T = T0
                no_improve = 0

        elapsed = time.time() - t_start
        return self.build_result(
            S_best, elapsed, affected_trains,
            message=(
                f"ILS: {iteration + 1}轮ILS, "
                f"{local_search_count}次LS, 目标={self.optimization_objective}, 最佳值={f_best}s"
            ),
        )

    def _local_search(
        self, schedule: Dict, affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int],
    ) -> Dict:
        """在配置迭代范围内尝试瓶颈站相邻列车重排序。"""
        S = schedule
        for _ in range(self.max_ls_iterations):
            improved = self._train_reorder(S, affected_trains, initial_delays)
            if not improved:
                break
        return S

    def _train_reorder(
        self, schedule: Dict, affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int]
    ) -> bool:
        station_delays = []
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            cnt = 0
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    dep = schedule.get((train.train_id, sc), [0, 0])[1]
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                            cnt += 1
                            break
            if cnt > 1:
                station_delays.append((sc, total_d))
        station_delays = [row for row in station_delays if row[0] in self.problem_spec.permitted_stations] if self.problem_spec.profile == 'P_ORDER' else []
        station_delays.sort(key=lambda x: x[1], reverse=True)

        improved = False
        for sc, _ in station_delays[:self.REORDER_MAX_STATIONS]:
            trains_at_station = []
            for train in self.trains:
                stns = self._get_stations_for_train(train)
                if sc not in stns:
                    continue
                for stop in train.schedule.stops:
                    if stop.station_code == sc:
                        current_dep = schedule.get((train.train_id, sc), [0, 0])[1]
                        trains_at_station.append({
                            'tid': train.train_id,
                            'orig_dep': self.time_to_seconds(stop.departure_time),
                            'cur_dep': current_dep,
                        })
                        break
            trains_at_station.sort(key=lambda x: x['cur_dep'])

            pairs_tried = 0
            for i in range(len(trains_at_station) - 1):
                if pairs_tried >= self.REORDER_MAX_PAIRS:
                    break
                ta = trains_at_station[i]
                tb = trains_at_station[i + 1]

                # 仅当至少一列延误≥headway(180s)时交换才有净收益
                a_delay = max(0, ta['cur_dep'] - ta['orig_dep'])
                b_delay = max(0, tb['cur_dep'] - tb['orig_dep'])
                if sc not in self.problem_spec.permitted_stations and max(a_delay, b_delay) < self.headway_time:
                    continue
                pairs_tried += 1

                before_total = self.compute_objective(schedule)
                backup = self.copy_schedule(schedule)
                self._swap_departure_order(schedule, ta, tb, sc, initial_delays)
                self.propagate_delays(schedule)
                after_total = self.compute_objective(schedule)
                if after_total < before_total:
                    improved = True
                    affected_trains.update([ta['tid'], tb['tid']])
                else:
                    schedule.clear()
                    schedule.update(backup)
        return improved

    def _swap_departure_order(self, schedule, t_a, t_b, station_code, initial_delays):
        """Reorder only an explicitly licensed shared outgoing resource."""
        return self.try_reorder(schedule, t_a["tid"], t_b["tid"], station_code)
        # 下游传播由调用者 propagate_delays 统一处理

    def _perturb(
        self, schedule: Dict, affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int], strength: int
    ) -> Dict:
        """瓶颈站随机交换扰动：尝试k对邻位交换，保留可行扰动，劣化由主循环Metropolis处理。"""
        S_prime = self.copy_schedule(schedule)

        # 找瓶颈车站
        station_delays = []
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            cnt = 0
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    dep = S_prime.get((train.train_id, sc), [0, 0])[1]
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                            cnt += 1
                            break
            if cnt > 1:
                station_delays.append((sc, total_d))
        station_delays = [row for row in station_delays if row[0] in self.problem_spec.permitted_stations] if self.problem_spec.profile == 'P_ORDER' else []
        station_delays.sort(key=lambda x: x[1], reverse=True)

        # 在top瓶颈站随机尝试交换
        k = strength  # 尝试k对
        tried = 0
        for sc, _ in station_delays[:self.REORDER_MAX_STATIONS]:
            if tried >= k:
                break
            # 收集该站列车（按当前发车时间排序）
            trains_at = []
            for train in self.trains:
                if sc not in self._get_stations_for_train(train):
                    continue
                for stop in train.schedule.stops:
                    if stop.station_code == sc:
                        trains_at.append({
                            'tid': train.train_id,
                            'orig_dep': self.time_to_seconds(stop.departure_time),
                        })
                        break
            trains_at.sort(key=lambda x: S_prime.get((x['tid'], sc), [0, 0])[1])

            if len(trains_at) < 2:
                continue

            # 随机选择相邻对尝试交换
            candidates = list(range(len(trains_at) - 1))
            self._rng.shuffle(candidates)
            for idx in candidates[:k]:
                if tried >= k:
                    break
                ta = trains_at[idx]
                tb = trains_at[idx + 1]
                a_dep = S_prime.get((ta['tid'], sc), [0, 0])[1]
                b_dep = S_prime.get((tb['tid'], sc), [0, 0])[1]
                if sc not in self.problem_spec.permitted_stations and a_dep <= ta['orig_dep'] and b_dep <= tb['orig_dep']:
                    continue
                # 同 _train_reorder: 仅当至少一列延误≥headway时交换才有净收益
                a_delay = max(0, a_dep - ta['orig_dep'])
                b_delay = max(0, b_dep - tb['orig_dep'])
                if sc not in self.problem_spec.permitted_stations and max(a_delay, b_delay) < self.headway_time:
                    continue
                tried += 1

                before = self.compute_objective(S_prime)
                backup = self.copy_schedule(S_prime)
                self._swap_departure_order(S_prime, ta, tb, sc, initial_delays)
                self.propagate_delays(S_prime)

        return S_prime

    def _strong_perturb(
        self, schedule: Dict, affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int], strength: int
    ) -> Dict:
        """强扰动: 2×strength次交换尝试，停滞时扩大搜索范围。"""
        S_prime = self.copy_schedule(schedule)

        station_delays = []
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            cnt = 0
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    dep = S_prime.get((train.train_id, sc), [0, 0])[1]
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                            cnt += 1
                            break
            if cnt > 1:
                station_delays.append((sc, total_d))
        station_delays = [row for row in station_delays if row[0] in self.problem_spec.permitted_stations] if self.problem_spec.profile == 'P_ORDER' else []
        station_delays.sort(key=lambda x: x[1], reverse=True)

        k = strength * 2
        tried = 0
        for sc, _ in station_delays[:self.REORDER_MAX_STATIONS]:
            if tried >= k:
                break
            trains_at = []
            for train in self.trains:
                if sc not in self._get_stations_for_train(train):
                    continue
                for stop in train.schedule.stops:
                    if stop.station_code == sc:
                        trains_at.append({
                            'tid': train.train_id,
                            'orig_dep': self.time_to_seconds(stop.departure_time),
                        })
                        break
            trains_at.sort(key=lambda x: S_prime.get((x['tid'], sc), [0, 0])[1])

            if len(trains_at) < 2:
                continue

            candidates = list(range(len(trains_at) - 1))
            self._rng.shuffle(candidates)
            for idx in candidates[:k]:
                if tried >= k:
                    break
                ta = trains_at[idx]
                tb = trains_at[idx + 1]
                a_dep = S_prime.get((ta['tid'], sc), [0, 0])[1]
                b_dep = S_prime.get((tb['tid'], sc), [0, 0])[1]
                if sc not in self.problem_spec.permitted_stations and a_dep <= ta['orig_dep'] and b_dep <= tb['orig_dep']:
                    continue
                a_delay = max(0, a_dep - ta['orig_dep'])
                b_delay = max(0, b_dep - tb['orig_dep'])
                if sc not in self.problem_spec.permitted_stations and max(a_delay, b_delay) < self.headway_time:
                    continue
                tried += 1

                before = self.compute_objective(S_prime)
                backup = self.copy_schedule(S_prime)
                self._swap_departure_order(S_prime, ta, tb, sc, initial_delays)
                self.propagate_delays(S_prime)

        return S_prime
