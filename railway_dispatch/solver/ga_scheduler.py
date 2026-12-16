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


class GASolver(BaseSolver):

    POP_SIZE = 50
    MAX_GENERATIONS = 100
    ELITE_COUNT = 3
    TOURNAMENT_SIZE = 3
    CROSSOVER_PROB = 0.85
    MUTATION_PROB = 0.15
    MUTATION_SIGMA = 0.10
    BLX_ALPHA = 0.30
    STAGNATION_LIMIT = 20

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        pop_size: int = None,
        max_generations: int = None,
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

        self.pop_size = DispatchEnvConfig.get(
            "solver.ga.pop_size", GASolver.POP_SIZE
        )
        if pop_size is not None:
            self.pop_size = pop_size
        self.max_generations = DispatchEnvConfig.get(
            "solver.ga.max_generations", GASolver.MAX_GENERATIONS
        )
        if max_generations is not None:
            self.max_generations = max_generations
        # 算法超参接入 DispatchEnvConfig（solver.ga 段为真相源）。
        # 以同名实例属性遮蔽类常量，方法内 self.XXX 引用无需改动；
        # 现类常量与 YAML 同值，行为不变（防 YAML 漂移锁见 itest_config_alignment）。
        self.ELITE_COUNT = DispatchEnvConfig.get("solver.ga.elite_count", GASolver.ELITE_COUNT)
        self.TOURNAMENT_SIZE = DispatchEnvConfig.get("solver.ga.tournament_size", GASolver.TOURNAMENT_SIZE)
        self.CROSSOVER_PROB = DispatchEnvConfig.get("solver.ga.crossover_prob", GASolver.CROSSOVER_PROB)
        self.MUTATION_PROB = DispatchEnvConfig.get("solver.ga.mutation_prob", GASolver.MUTATION_PROB)
        self.MUTATION_SIGMA = DispatchEnvConfig.get("solver.ga.mutation_sigma", GASolver.MUTATION_SIGMA)
        self.BLX_ALPHA = DispatchEnvConfig.get("solver.ga.blx_alpha", GASolver.BLX_ALPHA)
        self.STAGNATION_LIMIT = DispatchEnvConfig.get("solver.ga.stagnation_limit", GASolver.STAGNATION_LIMIT)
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
        if isinstance(self.pop_size, bool) or not isinstance(self.pop_size, int) or self.pop_size <= 0:
            raise ValueError('pop_size必须为正整数')
        if isinstance(self.max_generations, bool) or not isinstance(self.max_generations, int) or self.max_generations <= 0:
            raise ValueError('max_generations必须为正整数')
        self.seed = seed if seed is not None else 42
        self._rng = random.Random(self.seed)
        from solver.search_parameters import validate_settings
        validate_settings(self, 'ga')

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
                                     message="GA: 无初始延误，跳过优化")

        self.apply_isc_compression(base_schedule, affected_trains, initial_delays,
                                   stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
                                   running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(base_schedule)

        encoding_trains = self._collect_bottleneck_trains(base_schedule, affected_trains)
        n_genes = len(encoding_trains)
        train_to_idx = {tid: i for i, tid in enumerate(encoding_trains)}

        if n_genes <= 1:
            elapsed = time.time() - t_start
            return self.build_result(base_schedule, elapsed, affected_trains,
                                     message="GA: 瓶颈站仅1列车，无优化空间")

        self._encoding_trains = encoding_trains
        self._train_to_idx = train_to_idx

        population = self._init_population(n_genes)
        fitness = [self._evaluate(ind, base_schedule, affected_trains, initial_delays)
                   for ind in population]

        best_idx = min(range(len(fitness)), key=lambda i: fitness[i])
        best_ind = population[best_idx][:]
        best_fitness = fitness[best_idx]
        no_improve = 0

        for gen in range(self.max_generations):
            elite_indices = sorted(range(len(fitness)), key=lambda i: fitness[i])[:self.ELITE_COUNT]
            new_pop = [population[i][:] for i in elite_indices]
            new_fitness = [fitness[i] for i in elite_indices]

            while len(new_pop) < self.pop_size:
                p1 = self._tournament_select(population, fitness)
                p2 = self._tournament_select(population, fitness)

                if self._rng.random() < self.CROSSOVER_PROB:
                    child = self._crossover_blx(p1, p2)
                else:
                    child = p1[:] if self._rng.random() < 0.5 else p2[:]

                child = self._mutate(child)
                new_pop.append(child)

            population = new_pop
            # Elites are unchanged deterministic candidates in the same solve context.
            fitness = new_fitness + [self._evaluate(ind, base_schedule, affected_trains, initial_delays)
                       for ind in population[len(new_fitness):]]

            gen_best_idx = min(range(len(fitness)), key=lambda i: fitness[i])
            if fitness[gen_best_idx] < best_fitness:
                best_ind = population[gen_best_idx][:]
                best_fitness = fitness[gen_best_idx]
                no_improve = 0
            else:
                no_improve += 1

            if no_improve >= self.STAGNATION_LIMIT:
                break

        best_schedule = self._decode(
            best_ind, base_schedule, affected_trains, initial_delays
        )
        if self.compute_objective(base_schedule) < self.compute_objective(best_schedule):
            best_schedule = self.copy_schedule(base_schedule)
        elapsed = time.time() - t_start

        return self.build_result(
            best_schedule, elapsed, affected_trains,
            message=(
                f"GA: gen={gen + 1}/{self.max_generations}, "
                f"pop={self.pop_size}, n_genes={n_genes}, "
                f"best_fitness={self.compute_objective(best_schedule)}s"
            )
        )

    # ── 编码: 瓶颈站列车收集 ──

    def _collect_bottleneck_trains(self, schedule: Dict, affected_trains: Set[str]) -> List[str]:
        """收集瓶颈站所有列车用于编码 (Nitisiri et al. 2019)。"""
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
                priority = 0 if tid in affected_trains else 1
                train_first_dep.append((priority, first_dep, tid))
        train_first_dep.sort(key=lambda x: (x[0], x[1], x[2]))
        result = [tid for _, _, tid in train_first_dep]
        MAX_ENCODING = 30
        if len(result) > MAX_ENCODING:
            return result[:MAX_ENCODING]
        return result

    # ── 编码: 种群初始化 ──

    def _init_population(self, n_genes: int) -> List[List[float]]:
        population = []
        for _ in range(self.pop_size):
            ind = [self._rng.random() for _ in range(n_genes)]
            population.append(ind)
        return population

    # ── 解码: 优先级 → 调度方案 ──

    def _decode(
        self,
        individual: List[float],
        base_schedule: Dict,
        affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int],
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

        if not station_delays:
            return schedule

        station_delays.sort(key=lambda x: x[1], reverse=True)
        max_delay = station_delays[0][1]
        bottleneck_stations = [
            sc for sc, d in station_delays
            if d >= max_delay * 0.20 or sc in self.problem_spec.permitted_stations
        ][:5]

        for sc in bottleneck_stations:
            self._reorder_by_priority(schedule, sc, train_to_priority)
            self.propagate_delays(schedule)

        self.apply_isc_compression(schedule, affected_trains, initial_delays,
            stop_time_redundancy_ratio=self.stop_time_redundancy_ratio,
            running_time_redundancy_ratio=self.running_time_redundancy_ratio)
        self.propagate_delays(schedule)

        return schedule

    def _reorder_by_priority(
        self, schedule: Dict, sc: str,
        train_to_priority: Dict[str, float]
    ):
        """多轮邻位交换：按当前发车时间排序，迭代至收敛。PSO使用单轮原始顺序版。"""
        MAX_PASSES = 10

        for _ in range(MAX_PASSES):
            improved = False

            trains_at = []
            for train in self.trains:
                if sc in self._get_stations_for_train(train):
                    for stop in train.schedule.stops:
                        if stop.station_code == sc:
                            arr_t = self.time_to_seconds(stop.arrival_time)
                            dep_t = self.time_to_seconds(stop.departure_time)
                            priority = train_to_priority.get(train.train_id, None)
                            trains_at.append({
                                'tid': train.train_id,
                                'priority': priority,
                                'orig_dep': dep_t,
                                'cur_dep': schedule[(train.train_id, sc)][1],
                            })
                            break
            if len(trains_at) < 2:
                return
            trains_at.sort(key=lambda x: x['cur_dep'])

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
                if self.compute_objective(schedule) < before:
                    improved = True
                else:
                    schedule.clear()
                    schedule.update(backup)

            if not improved:
                break

    # ── 评估 ──

    def _evaluate(
        self,
        individual: List[float],
        base_schedule: Dict,
        affected_trains: Set[str],
        initial_delays: Dict[Tuple[str, str], int],
    ) -> int:
        schedule = self._decode(individual, base_schedule, affected_trains, initial_delays)
        return self.compute_objective(schedule)

    # ── 选择: 锦标赛 ──

    def _tournament_select(
        self, population: List[List[float]], fitness: List[int]
    ) -> List[float]:
        k = min(self.TOURNAMENT_SIZE, len(population))
        candidates = self._rng.sample(range(len(population)), k)
        best = min(candidates, key=lambda i: fitness[i])
        return population[best][:]

    # ── 交叉: BLX-α ──

    def _crossover_blx(
        self, p1: List[float], p2: List[float]
    ) -> List[float]:
        child = []
        for g1, g2 in zip(p1, p2):
            lo, hi = min(g1, g2), max(g1, g2)
            I = hi - lo
            child_g = self._rng.uniform(
                max(0.0, lo - self.BLX_ALPHA * I),
                min(1.0, hi + self.BLX_ALPHA * I),
            )
            child.append(child_g)
        return child

    # ── 变异: 高斯扰动 ──

    def _mutate(self, individual: List[float]) -> List[float]:
        mutated = []
        for g in individual:
            if self._rng.random() < self.MUTATION_PROB:
                g_new = g + self._rng.gauss(0, self.MUTATION_SIGMA)
                g_new = max(0.0, min(1.0, g_new))
                mutated.append(g_new)
            else:
                mutated.append(g)
        return mutated

    # ── 交换 ──

    def _swap_order(self, schedule, t_a, t_b, station_code):
        """Reorder only an explicitly licensed shared outgoing resource."""
        return self.try_reorder(schedule, t_a["tid"], t_b["tid"], station_code)
