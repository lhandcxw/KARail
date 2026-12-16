# -*- coding: utf-8 -*-
"""
ALNS调度器 — 自适应大邻域搜索 (Ropke & Pisinger, 2006)。
4 Destroy + 3 Repair + 自适应算子选择 + SA接受准则。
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


class ALNSSolver(BaseSolver):
    """自适应大邻域搜索 — 自适应算子选择 + SA"""

    # ALNS参数
    MAX_ITERATIONS = DispatchEnvConfig.get("solver.alns.max_iterations")
    SEGMENT_SIZE = DispatchEnvConfig.get("solver.alns.segment_size")
    REACTION_FACTOR = DispatchEnvConfig.get("solver.alns.reaction_factor")
    INITIAL_TEMP_FACTOR = DispatchEnvConfig.get("solver.alns.initial_temp_factor")
    COOLING_RATE = DispatchEnvConfig.get("solver.alns.cooling_rate")
    MIN_TEMPERATURE = DispatchEnvConfig.get("solver.alns.min_temperature")
    MIN_DESTROY_FRAC = DispatchEnvConfig.get("solver.alns.min_destroy_frac")
    MAX_DESTROY_FRAC = DispatchEnvConfig.get("solver.alns.max_destroy_frac")

    # 得分增量 (Ropke & Pisinger 2006 §4)
    SCORE_NEW_BEST = DispatchEnvConfig.get("solver.alns.score_new_best")
    SCORE_BETTER = DispatchEnvConfig.get("solver.alns.score_better")
    SCORE_ACCEPTED = DispatchEnvConfig.get("solver.alns.score_accepted")
    SCORE_REJECTED = DispatchEnvConfig.get("solver.alns.score_rejected")

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_alns_iterations: int = None,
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

        self.max_iterations = self.MAX_ITERATIONS if max_alns_iterations is None else max_alns_iterations
        self.segment_size = self.SEGMENT_SIZE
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
        if isinstance(self.max_iterations, bool) or not isinstance(self.max_iterations, int) or self.max_iterations <= 0:
            raise ValueError('max_iterations必须为正整数')
        if isinstance(self.segment_size, bool) or not isinstance(self.segment_size, int) or self.segment_size <= 0:
            raise ValueError('segment_size必须为正整数')
        self.seed = seed if seed is not None else DispatchEnvConfig.get("solver.alns.seed")
        self._rng = random.Random(self.seed)
        from solver.search_parameters import validate_settings
        validate_settings(self, 'alns')

        # 算子注册
        self._destroy_ops = {
            "random": self._destroy_random,
            "worst_delay": self._destroy_worst_delay,
            "station": self._destroy_station,
            "related": self._destroy_related,
        }
        self._repair_ops = {
            "sequential": self._repair_sequential,
            "sorted": self._repair_sorted,
            "greedy": self._repair_greedy,
        }

        # 自适应权重
        self._weights = {}
        self._scores = {}
        self._usages = {}
        self._init_weights()

    def _init_weights(self):
        for dn in self._destroy_ops:
            for rn in self._repair_ops:
                self._weights[(dn, rn)] = 1.0
                self._scores[(dn, rn)] = 0.0
                self._usages[(dn, rn)] = 0

    def _select_operators(self) -> Tuple[str, str]:
        """轮盘赌选择算子对"""
        pairs = list(self._weights.keys())
        w = [self._weights[p] for p in pairs]
        total = sum(w)
        if total <= 0:
            return pairs[self._rng.randint(0, len(pairs) - 1)]
        r = self._rng.random() * total
        cum = 0.0
        for pair, weight in zip(pairs, w):
            cum += weight
            if r <= cum:
                return pair
        return pairs[-1]

    def _update_scores(self, d_name: str, r_name: str, outcome: str):
        key = (d_name, r_name)
        self._usages[key] += 1
        if outcome == "new_best":
            self._scores[key] += self.SCORE_NEW_BEST
        elif outcome == "better":
            self._scores[key] += self.SCORE_BETTER
        elif outcome == "accepted":
            self._scores[key] += self.SCORE_ACCEPTED
        else:
            self._scores[key] += self.SCORE_REJECTED

    def _update_weights(self):
        """分段得分 → 权重更新"""
        r = self.REACTION_FACTOR
        for key in self._weights:
            if self._usages[key] > 0:
                self._weights[key] = (
                    (1 - r) * self._weights[key]
                    + r * self._scores[key] / self._usages[key]
                )
            self._scores[key] = 0.0
            self._usages[key] = 0

    # ══════════════════════════════════════════════════════════════════════
    # 主求解入口
    # ══════════════════════════════════════════════════════════════════════

    def solve(
        self, delay_injection: DelayInjection, objective: str = "min_total_delay"
    ) -> SolveResult:
        t_start = time.time()
        self.set_objective(objective)
        self._rng = random.Random(self.seed)
        self._init_weights()

        # 初始解（BaseSolver共享）
        schedule, affected_trains, initial_delays = self.build_initial_schedule(delay_injection)

        # 零延误早期退出
        total_initial = sum(initial_delays.values())
        if total_initial == 0:
            elapsed = time.time() - t_start
            return self.build_result(schedule, elapsed, affected_trains,
                                     message="ALNS: 无初始延误，跳过优化")

        # ISC压缩初始解
        self.apply_isc_compression(schedule, affected_trains, initial_delays,
                                   stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
                                   running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(schedule)

        S_current = self.copy_schedule(schedule)
        S_best = self.copy_schedule(schedule)
        f_current = self.compute_objective(S_current)
        f_best = f_current

        # SA初始化
        T = max(f_best * self.INITIAL_TEMP_FACTOR, 60.0)
        T0 = T

        d_used: Dict[str, int] = {dn: 0 for dn in self._destroy_ops}
        r_used: Dict[str, int] = {rn: 0 for rn in self._repair_ops}
        accepted_count = 0
        rejected_count = 0

        # ALNS主循环
        for iteration in range(self.max_iterations):
            # 1. 自适应选择算子对（ALNS核心差异化特征）
            d_name, r_name = self._select_operators()
            d_used[d_name] += 1
            r_used[r_name] += 1

            # 2. 计算破坏程度 q（10-40%列车）
            n_affected = len(affected_trains)
            q_min = max(1, int(n_affected * self.MIN_DESTROY_FRAC))
            q_max = max(q_min + 1, int(n_affected * self.MAX_DESTROY_FRAC))
            q = self._rng.randint(q_min, q_max)

            # 3. Destroy: 大规模破坏（区别于ILS的小扰动）
            S_prime = self.copy_schedule(S_current)
            reset_trains = self._destroy_ops[d_name](S_prime, affected_trains, q)

            # 4. Repair: 贪心重建
            self._repair_ops[r_name](S_prime, reset_trains, affected_trains, initial_delays)
            self.propagate_delays(S_prime)
            f_prime = self.compute_objective(S_prime)

            # 5. SA接受准则
            delta = f_prime - f_current
            outcome = "rejected"
            if delta < 0:
                S_current = S_prime
                f_current = f_prime
                accepted_count += 1
                if f_prime < f_best:
                    S_best = self.copy_schedule(S_prime)
                    f_best = f_prime
                    outcome = "new_best"
                else:
                    outcome = "better"
            elif T > 0 and self._rng.random() < math.exp(-delta / T):
                S_current = S_prime
                f_current = f_prime
                accepted_count += 1
                outcome = "accepted"
            else:
                rejected_count += 1

            # 6. 更新算子得分
            self._update_scores(d_name, r_name, outcome)

            # 7. 降温
            T = max(T * self.COOLING_RATE, self.MIN_TEMPERATURE)

            # 8. 周期性更新权重
            if (iteration + 1) % self.segment_size == 0:
                self._update_weights()

            # 9. 搜索停滞时重启温度
            if rejected_count > self.segment_size * 3 and T < T0 * 0.01:
                T = T0 * 0.1
                rejected_count = 0

        elapsed = time.time() - t_start
        return self.build_result(
            S_best, elapsed, affected_trains,
            message=(
                f"ALNS (Ropke & Pisinger 2006): {iteration + 1}轮, "
                f"best={f_best}s, acc={accepted_count}, rej={rejected_count}, "
                f"top_destroy={max(d_used, key=d_used.get)}, "
                f"top_repair={max(r_used, key=r_used.get)}"
            ),
        )

    # ══════════════════════════════════════════════════════════════════════
    # 列车重置辅助（Destroy/Repair 使用）
    # ══════════════════════════════════════════════════════════════════════

    def _reset_train_to_original(self, schedule: Dict, train_id: str):
        """重置列车为原始图定时刻（不含延误，destroy阶段使用）"""
        train = next((t for t in self.trains if t.train_id == train_id), None)
        if train is None:
            return
        for stop in train.schedule.stops:
            sc = stop.station_code
            schedule[(train_id, sc)] = [
                self.time_to_seconds(stop.arrival_time),
                self.time_to_seconds(stop.departure_time),
            ]

    def _reinsert_train(
        self, schedule: Dict, train_id: str,
        initial_delays: Dict[Tuple[str, str], int],
        affected_trains: Set[str]
    ):
        """单列车重插入+贪心排序优化 (Ropke & Pisinger 2006 §3.2)。"""
        train = next((t for t in self.trains if t.train_id == train_id), None)
        if train is None:
            return

        offset = 0
        for stop in train.schedule.stops:
            key = (train_id, stop.station_code)
            offset = max(offset, initial_delays.get(key, 0))
            schedule[key] = [self.time_to_seconds(stop.arrival_time)+offset,
                             self.time_to_seconds(stop.departure_time)+offset]

        self.compress_stop_redundancy(schedule, train_id, initial_delays, self.stop_time_redundancy_ratio)
        self.compress_section_redundancy(schedule, train_id, initial_delays, self.running_time_redundancy_ratio)
        train_stations = self._get_stations_for_train(train)
        MAX_SWAP_ATTEMPTS = 10
        swap_attempts = 0
        for sc in train_stations:
            if swap_attempts >= MAX_SWAP_ATTEMPTS:
                break
            trains_at = []
            for t in self.trains:
                if sc not in self._get_stations_for_train(t):
                    continue
                for stop in t.schedule.stops:
                    if stop.station_code == sc:
                        trains_at.append({
                            'tid': t.train_id,
                            'orig_dep': self.time_to_seconds(stop.departure_time),
                        })
                        break
            trains_at.sort(key=lambda x: schedule.get((x['tid'], sc), [0, 0])[1])

            my_idx = next((i for i, x in enumerate(trains_at) if x['tid'] == train_id), None)
            if my_idx is None:
                continue

            for neighbor_idx in [my_idx - 1, my_idx + 1]:
                if swap_attempts >= MAX_SWAP_ATTEMPTS:
                    break
                if 0 <= neighbor_idx < len(trains_at):
                    neighbor = trains_at[neighbor_idx]
                    before = self.compute_objective(schedule)
                    backup = self.copy_schedule(schedule)
                    self._swap_order_quick(schedule, trains_at[min(my_idx, neighbor_idx)],
                                           trains_at[max(my_idx, neighbor_idx)], sc)
                    self.propagate_delays(schedule)
                    if self.compute_objective(schedule) >= before:
                        schedule.clear()
                        schedule.update(backup)
                    else:
                        swap_attempts += 1

        affected_trains.add(train_id)

    def _swap_order_quick(self, schedule, t_a, t_b, station_code):
        """Reorder only an explicitly licensed shared outgoing resource."""
        return self.try_reorder(schedule, t_a["tid"], t_b["tid"], station_code)

    # ══════════════════════════════════════════════════════════════════════
    # Destroy 算子（4个）
    # ══════════════════════════════════════════════════════════════════════

    def _destroy_random(self, schedule: Dict, affected_trains: Set[str], q: int) -> List[str]:
        """D1: 随机移除q列车的优化决策"""
        candidates = sorted(affected_trains)
        if not candidates:
            return []
        q = min(q, len(candidates))
        targets = self._rng.sample(candidates, q)
        for tid in targets:
            self._reset_train_to_original(schedule, tid)
        return targets

    def _destroy_worst_delay(self, schedule: Dict, affected_trains: Set[str], q: int) -> List[str]:
        """D2: 移除延误最大的q列车"""
        train_delays = []
        for tid in sorted(affected_trains):
            total_d = self.compute_delay_for_trains(schedule, {tid})
            train_delays.append((total_d, tid))
        train_delays.sort(key=lambda x: x[0], reverse=True)
        targets = [tid for _, tid in train_delays[:q]]
        for tid in targets:
            self._reset_train_to_original(schedule, tid)
        return targets

    def _destroy_station(self, schedule: Dict, affected_trains: Set[str], q: int) -> List[str]:
        """D3: 移除某延误最严重车站的所有列车决策"""
        station_delays = []
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            cnt = 0
            for tid in sorted(affected_trains):
                if (tid, sc) in schedule:
                    for train in self.trains:
                        if train.train_id == tid:
                            for stop in train.schedule.stops:
                                if stop.station_code == sc:
                                    dep = schedule[(tid, sc)][1]
                                    total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                                    cnt += 1
                                    break
                            break
            if cnt > 0:
                station_delays.append((sc, total_d))
        if not station_delays:
            return self._destroy_random(schedule, affected_trains, q)
        station_delays.sort(key=lambda x: x[1], reverse=True)
        worst_sc = station_delays[0][0]

        targets = []
        targets = [tid for tid in sorted(affected_trains) if (tid, worst_sc) in schedule][:q]
        if len(targets) < max(1, q // 2):
            extras = [t for t in sorted(affected_trains) if t not in targets]
            if extras:
                targets.extend(self._rng.sample(extras, min(q - len(targets), len(extras))))
        for tid in targets:
            self._reset_train_to_original(schedule, tid)
        return targets

    def _destroy_related(self, schedule: Dict, affected_trains: Set[str], q: int) -> List[str]:
        """D4: Shaw Removal — 移除与种子列车共享车站的相关列车"""
        candidates = sorted(affected_trains)
        if not candidates:
            return []
        seed = self._rng.choice(candidates)

        seed_stations = set()
        seed_train = next((t for t in self.trains if t.train_id == seed), None)
        if seed_train:
            seed_stations = set(self._get_stations_for_train(seed_train))

        related = []
        for tid in candidates:
            if tid == seed:
                continue
            train = next((t for t in self.trains if t.train_id == tid), None)
            if train is None:
                continue
            tid_stations = set(self._get_stations_for_train(train))
            overlap = len(seed_stations & tid_stations)
            if overlap > 0:
                delay = self.compute_delay_for_trains(schedule, {tid})
                related.append((overlap, delay, tid))

        related.sort(key=lambda x: (x[0], x[1]), reverse=True)
        targets = [seed] + [tid for _, _, tid in related[:q - 1]]
        for tid in targets:
            self._reset_train_to_original(schedule, tid)
        return targets[:q]

    # ══════════════════════════════════════════════════════════════════════
    # Repair 算子（3个）
    # ══════════════════════════════════════════════════════════════════════

    def _repair_sequential(self, schedule: Dict, reset_trains: List[str],
                           affected_trains: Set[str], initial_delays: Dict):
        """R1: 随机顺序逐个重插入"""
        order = list(reset_trains)
        self._rng.shuffle(order)
        for tid in order:
            self._reinsert_train(schedule, tid, initial_delays, affected_trains)
            self.propagate_delays(schedule)

    def _repair_sorted(self, schedule: Dict, reset_trains: List[str],
                       affected_trains: Set[str], initial_delays: Dict):
        """R2: 按原始发车时间排序重插入"""
        train_first_dep = []
        for tid in reset_trains:
            train = next((t for t in self.trains if t.train_id == tid), None)
            if train and train.schedule and train.schedule.stops:
                first_dep = self.time_to_seconds(train.schedule.stops[0].departure_time)
                train_first_dep.append((first_dep, tid))
        train_first_dep.sort(key=lambda x: x[0])
        for _, tid in train_first_dep:
            self._reinsert_train(schedule, tid, initial_delays, affected_trains)
            self.propagate_delays(schedule)

    def _repair_greedy(self, schedule: Dict, reset_trains: List[str],
                       affected_trains: Set[str], initial_delays: Dict):
        """R3: 多随机顺序尝试，选最优"""
        if len(reset_trains) <= 1:
            self._repair_sequential(schedule, reset_trains, affected_trains, initial_delays)
            return

        base = self.copy_schedule(schedule)
        best_schedule = None
        best_cost = float('inf')
        n_trials = min(5, max(3, len(reset_trains)))

        for _ in range(n_trials):
            trial = self.copy_schedule(base)
            order = list(reset_trains)
            self._rng.shuffle(order)
            for tid in order:
                self._reinsert_train(trial, tid, initial_delays, affected_trains)
                self.propagate_delays(trial)
            cost = self.compute_objective(trial)
            if cost < best_cost:
                best_cost = cost
                best_schedule = trial

        if best_schedule is not None:
            schedule.clear()
            schedule.update(best_schedule)
