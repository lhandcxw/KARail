# -*- coding: utf-8 -*-
"""MaxDelayFirst调度器 — 贪心优先处理延误最大的列车。迭代压缩+传播至无改善。"""

from typing import List, Dict, Any
import time
import logging

from solver.base import BaseSolver, SolveResult
from models.data_models import Train, Station, DelayInjection
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class MaxDelayFirstScheduler(BaseSolver):
    """最大延误优先调度器 — 贪心构造式启发式"""

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_stop_compression: int = None,
        max_compression_per_step: int = None,
        stop_time_redundancy_ratio: float = None,
        running_time_redundancy_ratio: float = None,
        optimization_objective: str = "min_total_delay",
        max_iterations: int = None,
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

        if stop_time_redundancy_ratio is None:
            stop_time_redundancy_ratio = DispatchEnvConfig.stop_time_redundancy_ratio()
        if running_time_redundancy_ratio is None:
            running_time_redundancy_ratio = DispatchEnvConfig.running_time_redundancy_ratio()
        if max_stop_compression is not None or max_compression_per_step is not None:
            raise ValueError('旧绝对压缩参数未参与共享算子；请使用停站/区间冗余比例')
        self.stop_time_redundancy_ratio = stop_time_redundancy_ratio
        self.running_time_redundancy_ratio = running_time_redundancy_ratio
        # 迭代轮数（来源 solver.max_delay_first.max_iterations，默认 10）
        self.max_iterations = (DispatchEnvConfig.get("solver.max_delay_first.max_iterations", 10)
                               if max_iterations is None else max_iterations)
        if isinstance(self.max_iterations, bool) or not isinstance(self.max_iterations, int) or self.max_iterations <= 0:
            raise ValueError('max_iterations必须为正整数')
        self.set_objective(optimization_objective)
        self.line_posts = {s.station_code for s in stations if s.track_count == 0}

    def solve(
        self, delay_injection: DelayInjection, objective: str = None,
        solver_config: Dict = None
    ) -> SolveResult:
        start_time = time.time()
        if solver_config and set(solver_config)-{'optimization_objective'}:
            from solver.problem import ProblemError
            raise ProblemError('MDF迭代和模型设置须在构造时绑定，solve仅接受目标配置','INVALID_INPUT')

        # 目标设定
        if solver_config and isinstance(solver_config, dict):
            self.optimization_objective = solver_config.get("optimization_objective", self.optimization_objective if objective is None else objective)
        else:
            self.optimization_objective = objective if objective is not None else self.optimization_objective

        self.set_objective(self.optimization_objective)

        # Step 1: 构建初始解（BaseSolver共享）
        schedule, affected_trains, initial_delays = self.build_initial_schedule(delay_injection)

        # 零延误早期退出
        total_injected = sum(initial_delays.values())
        if total_injected == 0:
            elapsed = time.time() - start_time
            return self.build_result(schedule, elapsed, affected_trains,
                                     message="MDF: 无初始延误，跳过优化")

        # Step 2: 贪心迭代 — 核心差异化逻辑
        # 每轮选择延误最严重的列车，对其执行停站+区间压缩
        best = self.copy_schedule(schedule)
        best_value = self.compute_objective(best)
        iteration = -1
        for iteration in range(self.max_iterations):
            # 选择: 按优化目标找出当前延误最严重的列车
            target_train_id = self._select_worst_train(schedule, affected_trains, initial_delays)
            if target_train_id is None:
                break

            # Try the worst first, then other delayed trains before declaring convergence.
            improved = False
            candidates = [target_train_id] + [tid for tid in sorted(self.train_ids) if tid != target_train_id]
            for tid in candidates:
                self.check_runtime()
                trial = self.copy_schedule(schedule)
                self.compress_stop_redundancy(trial, tid, initial_delays, self.stop_time_redundancy_ratio)
                self.compress_section_redundancy(trial, tid, initial_delays, self.running_time_redundancy_ratio)
                self.propagate_delays(trial)
                for station in self.problem_spec.permitted_stations:
                    for resource, ids in list(trial.orders.items()):
                        if not any(r.resource == resource and r.origin == station for r in self.problem_spec.runs):
                            continue
                        for first, second in zip(list(ids), list(ids)[1:]):
                            reordered = self.copy_schedule(trial)
                            if self.try_reorder(reordered, first, second, station):
                                if self.compute_objective(reordered) < self.compute_objective(trial):
                                    trial = reordered
                score = self.compute_objective(trial)
                if score < best_value:
                    schedule = trial
                    best, best_value = self.copy_schedule(trial), score
                    improved = True
            if not improved:
                break

        # Step 3: 结果
        elapsed = time.time() - start_time
        return self.build_result(
            best, elapsed, affected_trains,
            message=f"最大延误优先调度器：贪心迭代{iteration + 1}轮"
        )

    def _select_worst_train(self, schedule: Dict, affected_trains: set, initial_delays: Dict) -> str:
        """
        核心差异化逻辑：按优化目标选择当前最需要优化的列车。

        - min_total_delay: 选总延误最大的列车（全局恢复优先）
        - min_max_delay:  选最大延误最大的列车（极端延误优先）
        - min_avg_delay:  选各车最大延误最大的列车
        """
        train_delays = {}
        for train_id in sorted(affected_trains):
            train = next((t for t in self.trains if t.train_id == train_id), None)
            if train is None:
                continue

            if self.optimization_objective == "min_total_delay":
                # 总延误最大的列车
                total_d = sum(
                    max(0, schedule[(train_id, sc)][1] - self.time_to_seconds(
                        next(s.departure_time for s in train.schedule.stops if s.station_code == sc)
                    ))
                    for sc in self._get_stations_for_train(train)
                )
                train_delays[train_id] = total_d
            else:
                # min_max_delay: 单站延误最大的列车
                max_d = max(
                    max(0, schedule[(train_id, sc)][1] - self.time_to_seconds(
                        next(s.departure_time for s in train.schedule.stops if s.station_code == sc)
                    ))
                    for sc in self._get_stations_for_train(train)
                )
                train_delays[train_id] = max_d

        if not train_delays:
            return None
        max_val = max(train_delays.values())
        if max_val == 0:
            return None
        # 有多个相同最大值时取第一个
        return max(train_delays, key=train_delays.get)
