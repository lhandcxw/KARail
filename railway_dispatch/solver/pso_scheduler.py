# -*- coding: utf-8 -*-

from typing import List, Dict, Tuple, Set
import time
import random
import logging

from solver.base import BaseSolver, SolveResult
from models.data_models import Train, Station, DelayInjection
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


def _copy_schedule(schedule: Dict) -> Dict:
    return BaseSolver.copy_schedule(schedule)


class PSOSolver(BaseSolver):

    SWARM_SIZE = 30
    MAX_ITERATIONS = 100
    W_MAX = 0.9
    W_MIN = 0.4
    C1 = 2.0
    C2 = 2.0
    V_MAX = 0.2
    STAGNATION_LIMIT = 20

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        swarm_size: int = None,
        max_iterations: int = None,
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

        self.swarm_size = DispatchEnvConfig.get(
            "solver.pso.swarm_size", PSOSolver.SWARM_SIZE
        )
        if swarm_size is not None:
            self.swarm_size = swarm_size
        self.max_iterations = DispatchEnvConfig.get(
            "solver.pso.max_iterations", PSOSolver.MAX_ITERATIONS
        )
        if max_iterations is not None:
            self.max_iterations = max_iterations
        # 算法超参接入 DispatchEnvConfig（solver.pso 段为真相源）。
        # 以同名实例属性遮蔽类常量，方法内 self.XXX 引用无需改动；
        # 现类常量与 YAML 同值，行为不变（防 YAML 漂移锁见 itest_config_alignment）。
        self.W_MAX = DispatchEnvConfig.get("solver.pso.w_max", PSOSolver.W_MAX)
        self.W_MIN = DispatchEnvConfig.get("solver.pso.w_min", PSOSolver.W_MIN)
        self.C1 = DispatchEnvConfig.get("solver.pso.c1", PSOSolver.C1)
        self.C2 = DispatchEnvConfig.get("solver.pso.c2", PSOSolver.C2)
        self.V_MAX = DispatchEnvConfig.get("solver.pso.v_max", PSOSolver.V_MAX)
        self.STAGNATION_LIMIT = DispatchEnvConfig.get("solver.pso.stagnation_limit", PSOSolver.STAGNATION_LIMIT)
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
        self.original_running_times = self._load_original_running_times()
        if isinstance(self.swarm_size, bool) or not isinstance(self.swarm_size, int) or self.swarm_size <= 0:
            raise ValueError('swarm_size必须为正整数')
        if isinstance(self.max_iterations, bool) or not isinstance(self.max_iterations, int) or self.max_iterations <= 0:
            raise ValueError('max_iterations必须为正整数')
        self.seed = seed if seed is not None else 42
        self._rng = random.Random(self.seed)
        from solver.search_parameters import validate_settings
        validate_settings(self, 'pso')

    # ══════════════════════════════════════════════════════════════════════
    # 求解入口
    # ══════════════════════════════════════════════════════════════════════

    def solve(
        self, delay_injection: DelayInjection, objective: str = "min_total_delay"
    ) -> SolveResult:
        t_start = time.time()
        self.set_objective(objective)
        self._rng = random.Random(self.seed)

        base_schedule, affected_trains, initial_delays = self.build_initial_schedule(
            delay_injection
        )

        total_initial = sum(initial_delays.values())
        if total_initial == 0:
            elapsed = time.time() - t_start
            return self.build_result(base_schedule, elapsed, affected_trains,
                                     message="PSO: 无初始延误，跳过优化")

        self.apply_isc_compression(base_schedule, affected_trains, initial_delays,
                                   stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
                                   running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(base_schedule)

        encoding_trains = self._collect_bottleneck_trains(base_schedule, affected_trains)
        n_dims = len(encoding_trains)

        if n_dims <= 1:
            elapsed = time.time() - t_start
            return self.build_result(base_schedule, elapsed, affected_trains,
                                     message="PSO: 瓶颈站仅1列车，无优化空间")

        self._encoding_trains = encoding_trains

        positions, velocities, pbest_pos, pbest_fit, gbest_pos, gbest_fit = \
            self._init_swarm(n_dims, base_schedule, affected_trains, initial_delays)

        no_improve = 0

        for t in range(self.max_iterations):
            w = self.W_MAX - (self.W_MAX - self.W_MIN) * t / self.max_iterations

            improved_this_iter = False

            for i in range(self.swarm_size):
                for d in range(n_dims):
                    r1 = self._rng.random()
                    r2 = self._rng.random()
                    cognitive = self.C1 * r1 * (pbest_pos[i][d] - positions[i][d])
                    social = self.C2 * r2 * (gbest_pos[d] - positions[i][d])
                    velocities[i][d] = w * velocities[i][d] + cognitive + social
                    velocities[i][d] = max(-self.V_MAX, min(self.V_MAX, velocities[i][d]))

                for d in range(n_dims):
                    positions[i][d] += velocities[i][d]
                    positions[i][d] = max(0.0, min(1.0, positions[i][d]))

                fit = self._evaluate(positions[i], base_schedule,
                                     affected_trains, initial_delays)

                if fit < pbest_fit[i]:
                    pbest_pos[i] = positions[i][:]
                    pbest_fit[i] = fit

                if fit < gbest_fit:
                    gbest_pos = positions[i][:]
                    gbest_fit = fit
                    improved_this_iter = True
                    no_improve = 0

            if not improved_this_iter:
                no_improve += 1

            if no_improve >= self.STAGNATION_LIMIT:
                break

        best_schedule = self._decode(gbest_pos, base_schedule,
                                      affected_trains, initial_delays)
        if self.compute_objective(base_schedule) < self.compute_objective(best_schedule):
            best_schedule = self.copy_schedule(base_schedule)
        elapsed = time.time() - t_start

        return self.build_result(
            best_schedule, elapsed, affected_trains,
            message=(
                f"PSO: iter={t + 1}/{self.max_iterations}, "
                f"swarm={self.swarm_size}, dims={n_dims}, "
                f"gbest_fit={self.compute_objective(best_schedule)}s"
            )
        )

    # ── 瓶颈站列车收集 ──

    def _collect_bottleneck_trains(self, schedule: Dict, affected_trains: Set[str]) -> List[str]:
        station_total_delay = {}
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            dep = schedule.get((train.train_id, sc), [0, 0])[1]
                            total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                            break
            if total_d > 0 or sc in self.problem_spec.permitted_stations:
                station_total_delay[sc] = total_d
        if not station_total_delay:
            return sorted(affected_trains)
        sorted_stations = sorted(station_total_delay, key=station_total_delay.get, reverse=True)
        bottleneck_stations = sorted_stations[:5]
        encoding_set = set(affected_trains)
        for sc in bottleneck_stations:
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    encoding_set.add(train.train_id)
        train_first_dep = []
        for tid in encoding_set:
            train = next((t for t in self.trains if t.train_id == tid), None)
            if train and train.schedule and train.schedule.stops:
                first_dep = self.time_to_seconds(train.schedule.stops[0].departure_time)
                train_first_dep.append((0 if tid in affected_trains else 1, first_dep, tid))
        train_first_dep.sort(key=lambda x: (x[0], x[1], x[2]))
        result = [tid for _, _, tid in train_first_dep]
        MAX_ENCODING = 30
        if len(result) > MAX_ENCODING:
            return result[:MAX_ENCODING]
        return result

    # ── 粒子群初始化 ──

    def _init_swarm(
        self, n_dims: int, base_schedule: Dict,
        affected_trains: Set[str], initial_delays: Dict
    ):
        positions = []
        velocities = []
        pbest_pos = []
        pbest_fit = []

        gbest_pos = None
        gbest_fit = float('inf')

        for _ in range(self.swarm_size):
            pos = [self._rng.random() for _ in range(n_dims)]
            vel = [self._rng.uniform(-self.V_MAX, self.V_MAX) for _ in range(n_dims)]
            fit = self._evaluate(pos, base_schedule, affected_trains, initial_delays)

            positions.append(pos)
            velocities.append(vel)
            pbest_pos.append(pos[:])
            pbest_fit.append(fit)

            if fit < gbest_fit:
                gbest_pos = pos[:]
                gbest_fit = fit

        return positions, velocities, pbest_pos, pbest_fit, gbest_pos, gbest_fit

    # ── 解码: 优先级 → 调度方案 (单轮原始顺序，与GA多轮当前顺序版差异化) ──

    def _decode(
        self, individual: List[float], base_schedule: Dict,
        affected_trains: Set[str], initial_delays: Dict
    ) -> Dict:
        from solver.search_parameters import validate_priorities
        validate_priorities(individual,len(self._encoding_trains))
        schedule = self.copy_schedule(base_schedule)

        train_to_priority = {
            self._encoding_trains[i]: individual[i]
            for i in range(len(individual))
        }

        self.propagate_delays(schedule)

        station_delays = []
        for station in self.stations:
            sc = station.station_code
            total_d = 0
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            dep = schedule.get((train.train_id, sc), [0, 0])[1]
                            total_d += max(0, dep - self.time_to_seconds(stop.departure_time))
                            break
            if total_d > 0 or sc in self.problem_spec.permitted_stations:
                station_delays.append((sc, total_d))

        if station_delays:
            station_delays.sort(key=lambda x: x[1], reverse=True)
            max_delay = station_delays[0][1]
            bottleneck_stations = [
                sc for sc, d in station_delays
                if d >= max_delay * 0.20 or sc in self.problem_spec.permitted_stations
            ][:5]

            for sc in bottleneck_stations:
                trains_at = []
                for train in self.trains:
                    if sc in self._get_stations_for_train(train):
                        for stop in train.schedule.stops:
                            if stop.station_code == sc:
                                priority = train_to_priority.get(train.train_id, None)
                                trains_at.append({
                                    'tid': train.train_id,
                                    'priority': priority,
                                    'orig_dep': self.time_to_seconds(stop.departure_time),
                                })
                                break
                trains_at.sort(key=lambda x: x['orig_dep'])
                for i in range(len(trains_at) - 1):
                    ta, tb = trains_at[i], trains_at[i + 1]
                    if ta['priority'] is None or tb['priority'] is None:
                        continue
                    if ta['priority'] >= tb['priority']:
                        continue
                    before = self.compute_objective(schedule)
                    backup = _copy_schedule(schedule)
                    self._swap_order(schedule, ta, tb, sc)
                    self.propagate_delays(schedule)
                    if self.compute_objective(schedule) >= before:
                        schedule.clear()
                        schedule.update(backup)
                self.propagate_delays(schedule)

        self.apply_isc_compression(schedule, affected_trains, initial_delays,
            stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
            running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(schedule)
        return schedule

    def _evaluate(
        self, individual: List[float], base_schedule: Dict,
        affected_trains: Set[str], initial_delays: Dict
    ) -> int:
        schedule = self._decode(individual, base_schedule, affected_trains, initial_delays)
        return self.compute_objective(schedule)

    # ── 交换 ──

    def _swap_order(self, schedule, t_a, t_b, station_code):
        """Reorder only an explicitly licensed shared outgoing resource."""
        return self.try_reorder(schedule, t_a["tid"], t_b["tid"], station_code)
