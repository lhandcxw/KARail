# -*- coding: utf-8 -*-
"""
铁路调度系统 - 调度器统一接口模块
八类已注册调度器共享请求校验、结果校验和指标口径。
"""

from typing import Dict, List, Any, Optional, Type
from dataclasses import dataclass
from enum import Enum
import time
import logging
import abc


from models.data_models import Train, Station, DelayInjection
from scheduler_comparison.metrics import EvaluationMetrics, MetricsDefinition
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class SchedulerType(str, Enum):
    """调度器类型枚举 - 仅包含实际实现的调度器"""
    FCFS = "fcfs"
    MIP = "mip"
    MAX_DELAY_FIRST = "max-delay-first"
    HIERARCHICAL = "hierarchical"
    ILS = "ils"
    ALNS = "alns"
    GA = "ga"
    PSO = "pso"


class SchedulerIdentifier(str):
    """Open identifier for registered extensions; preserves the .value API."""

    def __new__(cls, value):
        import re
        if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', value):
            raise ValueError('求解器类型须为1至64位小写字母、数字、下划线或连字符标识，以字母开头')
        return super().__new__(cls, value)

    @property
    def value(self):
        return str(self)


@dataclass
class SchedulerResult:
    """调度器执行结果"""
    success: bool
    scheduler_name: str
    scheduler_type: SchedulerType | SchedulerIdentifier
    optimized_schedule: Dict[str, List[Dict]]
    metrics: EvaluationMetrics
    message: str = ""
    metadata: Dict[str, Any] = None
    
    def __post_init__(self):
        if not isinstance(self.scheduler_type, SchedulerType):
            self.scheduler_type = SchedulerIdentifier(self.scheduler_type)
        if self.metadata is None:
            self.metadata = {}


class BaseScheduler(abc.ABC):
    """
    调度器基类
    所有调度器必须实现此接口
    """
    
    solver_options = frozenset()
    # Static input requirement, inspectable by planning without constructing a solver.
    requires_complete_model = False

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        name: str = "BaseScheduler",
        **kwargs
    ):
        import copy
        from threading import RLock
        self.trains = [Train.model_validate(t).model_copy(deep=True) if isinstance(t, dict) else t.model_copy(deep=True) for t in trains]
        self.stations = [Station.model_validate(st).model_copy(deep=True) if isinstance(st, dict) else st.model_copy(deep=True) for st in stations]
        self._solve_lock = RLock()
        kwargs = dict(kwargs)
        if 'constraint_profile' in kwargs:
            kwargs['constraint_profile'] = copy.deepcopy(kwargs['constraint_profile'])
        self._constructor_options = dict(kwargs)
        self.name = name
        self.config = kwargs
    
    def solve(self, delay_injection: DelayInjection, objective: str = 'min_total_delay',
              solver_config: Optional[Dict[str, Any]] = None) -> SchedulerResult:
        """Uniform request/result boundary; implementations only implement _solve.

        The adapter owns validation, metrics, exception conversion and per-instance
        serialization. Request configuration uses a fresh adapter, avoiding leakage.
        """
        from solver.base import BaseSolver
        started = time.perf_counter()
        algorithm_started = algorithm_finished = None
        try:
            with self._solve_lock:
                identifier = self.scheduler_identifier
                cfg = dict(solver_config or {})
                objective = cfg.pop('optimization_objective', objective)
                allowed = self.supported_options
                unknown = set(cfg) - allowed
                if unknown:
                    raise ValueError(f'求解器{self.scheduler_identifier.value}不支持参数: {sorted(unknown)}')
                if cfg:
                    current = {key: getattr(self, key) for key in allowed if key not in ('problem_spec', 'constraint_profile') and hasattr(self, key) and getattr(self, key) is not None}
                    configured = type(self)(self.trains, self.stations, **{**self._constructor_options, **current, **cfg})
                    configured.name = self.name
                    result = configured.solve(delay_injection, objective)
                    elapsed = time.perf_counter()-started
                    inner = result.metadata.get('pipeline_time_seconds', 0.0)
                    timings = result.metadata.get('timing_breakdown_seconds')
                    if timings is not None:
                        timings['configuration_wrapper'] += max(0.0, elapsed-inner)
                    result.metadata['pipeline_time_seconds'] = elapsed
                    return result
                request = delay_injection if isinstance(delay_injection, DelayInjection) else DelayInjection.model_validate(delay_injection)
                if not self.trains or any(not t.schedule.stops for t in self.trains):
                    raise ValueError('求解输入须包含列车及其完整非空站序')
                from solver.problem import compile_problem, ProblemError
                from solver.runtime import RuntimeStop
                profile = dict(self.config.get('constraint_profile') or {})
                for key in ('stop_time_redundancy_ratio', 'running_time_redundancy_ratio'):
                    if key in self.config:
                        if key in profile and profile[key] != self.config[key]:
                            raise ProblemError('旧比例参数与共同ConstraintProfile冲突', 'INVALID_INPUT')
                        profile[key] = self.config[key]
                if self.config.get('problem_spec') is not None and profile:
                    raise ProblemError('已编译ProblemSpec不能同时被ConstraintProfile或旧比例覆盖', 'INVALID_INPUT')
                self.problem_spec = compile_problem(self.trains, self.stations,
                    headway_time=getattr(self, 'headway_time', self.config.get('headway_time')),
                    min_stop_time=getattr(self, 'min_stop_time', self.config.get('min_stop_time')),
                    constraint_profile=profile, problem_spec=self.config.get('problem_spec'))
                if self.problem_spec.profile == 'P_ORDER' and identifier.value in ('fcfs', 'mip', 'hierarchical'):
                    raise ProblemError('该求解器声明仅支持P_FIXED，不能冒称灵活排序精确解', 'UNSUPPORTED')
                checker = BaseSolver(self.trains, self.stations,
                    getattr(self, 'headway_time', self.config.get('headway_time')),
                    getattr(self, 'min_stop_time', self.config.get('min_stop_time')),
                    problem_spec=self.problem_spec)
                checker.set_objective(objective)
                checker.build_initial_schedule(request, allow_compression=True)
                if hasattr(self, '_scheduler'):
                    self._scheduler = None
                self._active_solver = None
                algorithm_started = time.perf_counter()
                self._algorithm_started = algorithm_started
                try:
                    result = self._solve(request, objective)
                except RuntimeStop as stopped:
                    if self._active_solver is None:
                        raise
                    recovered = self._active_solver.recover_runtime_result(stopped)
                    result = self._native_result(recovered)
                algorithm_finished = time.perf_counter()
                if not isinstance(result, SchedulerResult):
                    raise TypeError('实现未返回SchedulerResult')
                result.scheduler_name = self.name
                result.scheduler_type = self.scheduler_type if isinstance(self.scheduler_type, SchedulerType) else identifier
                result.metadata['solver_capabilities'] = self.capabilities
                result.metadata['search_space_group'] = (
                    'FIXED_ORDER_PRESERVE_PLANNED_DURATIONS' if identifier.value == 'fcfs' else
                    'FIXED_ORDER_FULL_TIMING_MODEL' if identifier.value == 'mip' else
                    'FIXED_ORDER_HIERARCHICAL_WINDOW_AND_SELECTION' if identifier.value == 'hierarchical' else
                    'LICENSED_LOCAL_ORDER_HEURISTIC' if self.problem_spec.profile == 'P_ORDER' else
                    'FIXED_ORDER_HEURISTIC_TIMING')
                result.metadata['order_scope'] = {
                    'mip': 'fixed_resource_order',
                    'fcfs': 'fixed_resource_order_preserve_durations',
                    'max-delay-first': 'delay_priority_order',
                    'hierarchical': 'fcfs_with_local_fixed_order_optimization',
                    'ils': 'candidate_priority_order', 'alns': 'candidate_priority_order',
                    'ga': 'candidate_priority_order', 'pso': 'candidate_priority_order',
                }.get(identifier.value, 'implementation_defined')
                if result.success:
                    self._validate_and_measure(result, checker, objective)
                else:
                    result.metadata.setdefault('status', 'failed')
                    result.metadata['validation_passed'] = False
                    result.metadata['optimality_proven'] = False
                    result.metadata['objective'] = objective
                import json
                result.metadata['pipeline_time_seconds'] = time.perf_counter()-started
                result.metadata['solver_budget_seconds'] = self.config.get('time_limit', getattr(self, 'time_limit', None))
                result.metadata['budget_measurement_scope'] = 'public_algorithm_entry_including_native_constructor_initial_schedule_and_model_build; canonical_authority_and_final_validation_in_pipeline; cooperative_not_strict'
                result.metadata['strict_real_time_deadline_enforced'] = False
                result.metadata['timing_breakdown_seconds'] = {
                    'pre_solve_pipeline': algorithm_started-started,
                    'algorithm_and_adapter': algorithm_finished-algorithm_started,
                    'final_validation_metrics_serialization': 0.0,
                    'configuration_wrapper': 0.0,
                }
                json.dumps({'metadata': result.metadata, 'metrics': result.metrics.to_dict()}, allow_nan=False)
                completed = time.perf_counter()
                result.metadata['timing_breakdown_seconds']['final_validation_metrics_serialization'] = completed-algorithm_finished
                result.metadata['pipeline_time_seconds'] = completed-started
                return result
        except (Exception,) as exc:
            if getattr(exc, 'status', None) == 'PROVEN_INFEASIBLE' and getattr(getattr(self, 'problem_spec', None), 'profile', None) == 'P_ORDER':
                exc.status = 'NO_SOLUTION_FOUND'
                exc.certificate['proof_scope'] = 'INITIAL_FIXED_RESOURCE_ORDER_ONLY; P_ORDER_NOT_EXHAUSTED'
            try:
                failed_type = self.scheduler_type if isinstance(self.scheduler_type, SchedulerType) else self.scheduler_identifier
            except Exception:
                failed_type = SchedulerIdentifier('invalid-extension')
            return SchedulerResult(False, self.name, failed_type, {},
                EvaluationMetrics(computation_time=time.perf_counter()-started), str(exc),
                {'status': getattr(exc, 'status', 'FAILED'), 'objective': objective, 'validation_passed': False,
                 'optimality_proven': False, 'error_type': type(exc).__name__,
                 'validation_errors': getattr(exc, 'violations', []),
                 'infeasibility_certificate': getattr(exc, 'certificate', None)})

    @property
    def supported_options(self):
        return {'headway_time', 'min_stop_time', 'constraint_profile', 'problem_spec',
                'stop_time_redundancy_ratio', 'running_time_redundancy_ratio',
                'time_limit', 'cancel_event'} | self.solver_options

    @property
    def capabilities(self):
        name = self.scheduler_identifier.value
        flexible = name in ('max-delay-first', 'ils', 'alns', 'ga', 'pso')
        return {'supported_profiles': ['P_FIXED', 'P_ORDER'] if flexible else ['P_FIXED'],
                'requires_complete_model': self.requires_complete_model,
                'section_order_preservation': True, 'licensed_station_reordering': flexible,
                'complete_flexible_search': False, 'physical_route_choice': False,
                'model_platform_assignment': 'fixed_macro_assignment',
                'preserve_planned_duration_subspace': name == 'fcfs',
                'exact_method': name == 'mip', 'native_mip_scope': 'P_FIXED' if name == 'mip' else None,
                'hierarchical_external_crop_without_boundary': 'NEED_MORE_DATA' if name == 'hierarchical' else None}

    def _native_result(self, result) -> SchedulerResult:
        # 先保留求解耗时。公开指标统一在站序和硬约束校验后按实际时刻计算。
        return SchedulerResult(
            success=result.success,
            scheduler_name=self.name,
            scheduler_type=self.scheduler_type,
            optimized_schedule=result.optimized_schedule,
            metrics=EvaluationMetrics(computation_time=result.computation_time),
            message=result.message,
            metadata=dict(result.metadata or {}),
        )

    def _validate_and_measure(self, result: SchedulerResult, checker, objective: str) -> None:
        from rules.ttr_validator import validate_ttr
        from solver.problem import ProblemError, Schedule

        expected = {t.train_id: [st.station_code for st in t.schedule.stops] for t in self.trains}
        actual = {tid: [st['station_code'] for st in rows] for tid, rows in result.optimized_schedule.items()}
        if actual != expected:
            raise ValueError('输出列车/站序与输入不一致')
        internal = {(tid, st['station_code']): [checker.time_to_seconds(st['arrival_time']),
                    checker.time_to_seconds(st['departure_time'])] for tid, rows in result.optimized_schedule.items() for st in rows}
        internal = Schedule(internal, result.metadata.get('resource_orders', {}))
        verified = validate_ttr(self.problem_spec, internal, checker._initial_delays,
                               result.metadata.get('resource_orders'))
        errors = verified.violations
        if errors:
            failure = ProblemError(str(errors[:5]), 'INVALID')
            failure.violations = errors
            raise failure
        # Derive metrics from actual times, never from supplied delay counters.
        for t in self.trains:
            for original, row in zip(t.schedule.stops, result.optimized_schedule[t.train_id]):
                row['original_arrival'] = original.arrival_time
                row['original_departure'] = original.departure_time
                row['delay_seconds'] = internal[(t.train_id, original.station_code)][1] - checker.time_to_seconds(original.departure_time)
        result.metrics = MetricsDefinition.calculate_metrics(result.optimized_schedule,
            self.get_original_schedule(), result.metrics.computation_time)
        result.metadata.update(objective=objective,
            objective_value_seconds=verified.objectives[objective],
            population_train_ids=list(checker.train_ids), validation_passed=True)
        result.metadata.update(self.problem_spec.metadata())
        result.metadata['injection_floors'] = [{'train_id': tid, 'station_code': station, 'seconds': value}
            for (tid, station), value in checker._initial_delays.items()]
        result.metadata['validation_status'] = verified.status
        result.metadata.setdefault('status', 'VALID_MACRO_MODEL')
        result.metadata.setdefault('optimality_proven', False)

    def _prepare_solver(self, solver):
        from solver.base import BaseSolver
        if isinstance(solver, BaseSolver):
            solver.bind_problem(self.problem_spec)
            solver.time_limit = self.config.get('time_limit', getattr(self, 'time_limit', None))
            solver.cancel_event = self.config.get('cancel_event')
            solver._request_budget_started_at = self._algorithm_started
            self._active_solver = solver
        return solver

    @abc.abstractmethod
    def _solve(self, delay_injection, objective):
        raise NotImplementedError

    @property
    def scheduler_identifier(self):
        return SchedulerIdentifier(getattr(self.scheduler_type, 'value', self.scheduler_type))

    @property
    @abc.abstractmethod
    def scheduler_type(self) -> SchedulerType | str:
        """返回调度器类型"""
        pass
    
    @property
    def description(self) -> str:
        """调度器描述"""
        return f"{self.name} ({self.scheduler_identifier.value})"
    
    def get_original_schedule(self) -> Dict[str, List[Dict]]:
        """获取原始时刻表"""
        schedule = {}
        for train in self.trains:
            stops = []
            if train.schedule and train.schedule.stops and isinstance(train.schedule.stops, (list, tuple)):
                for stop in train.schedule.stops:
                    if hasattr(stop, 'station_code'):
                        stops.append({
                            "station_code": stop.station_code,
                            "station_name": getattr(stop, 'station_name', stop.station_code),
                            "arrival_time": getattr(stop, 'arrival_time', ''),
                            "departure_time": getattr(stop, 'departure_time', ''),
                            "delay_seconds": 0
                        })
            schedule[train.train_id] = stops
        return schedule


class _NativeSchedulerAdapter(BaseScheduler):
    """共享原生求解器的时间参数与调用协议。MIP 单独组装热启动参数。"""

    def _configure_timing(self, headway_time, min_stop_time):
        self.headway_time = headway_time if headway_time is not None else DispatchEnvConfig.headway_time()
        self.min_stop_time = min_stop_time if min_stop_time is not None else DispatchEnvConfig.min_stop_time()
        self._constructor_options.update(headway_time=self.headway_time, min_stop_time=self.min_stop_time)

    @abc.abstractmethod
    def _get_scheduler(self):
        raise NotImplementedError

    def _solve(self, delay_injection: DelayInjection, objective: str = "min_total_delay") -> SchedulerResult:
        scheduler = self._prepare_solver(self._get_scheduler())
        return self._native_result(scheduler.solve(delay_injection, objective))


class FCFSSchedulerAdapter(_NativeSchedulerAdapter):
    """
    FCFS调度器适配器
    封装现有的FCFS调度器实现
    """
    
    solver_options = frozenset(())

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="FCFS调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        
        # 延迟导入FCFS调度器
        self._scheduler = None
    
    def _get_scheduler(self):
        """延迟加载FCFS调度器"""
        if self._scheduler is None:
            from solver.fcfs_scheduler import FCFSScheduler
            self._scheduler = FCFSScheduler(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.FCFS


class MIPSchedulerAdapter(_NativeSchedulerAdapter):
    """
    MIP调度器适配器
    封装现有的MIP调度器实现
    """

    solver_options = frozenset(('time_limit', 'optimality_gap', 'backend', 'warm_start_schedule'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="MIP调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        # 接收并保存 MIP 求解参数（由 layer2_planner 传入）
        self.time_limit = kwargs.get("time_limit")
        self.optimality_gap = kwargs.get("optimality_gap")

        self._scheduler = None

    def _get_scheduler(self):
        """延迟加载MIP调度器"""
        if self._scheduler is None:
            from solver.mip_scheduler import MIPScheduler
            self._scheduler = MIPScheduler(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.MIP

    def set_warm_start(self, fcfs_schedule: dict):
        """P1优化：注入FCFS结果作为MIP热启动初始解"""
        self._warm_start_schedule = fcfs_schedule

    def _solve(
        self,
        delay_injection: DelayInjection,
        objective: str = "min_total_delay"
    ) -> SchedulerResult:
        scheduler = self._prepare_solver(self._get_scheduler())

        # 组装 solver_config，将 layer2_planner 传入的 MIP 参数转发给原始求解器
        solver_config = {}
        if self.time_limit is not None:
            solver_config["time_limit"] = self.time_limit
        if self.optimality_gap is not None:
            solver_config["optimality_gap"] = self.optimality_gap
        # P1优化：FCFS热启动初始解
        if hasattr(self, '_warm_start_schedule') and self._warm_start_schedule:
            solver_config["warm_start_schedule"] = self._warm_start_schedule
            self._warm_start_schedule = None  # 用后即弃，避免跨轮污染

        solver_config.update({k: self.config[k] for k in ('backend', 'warm_start_schedule') if k in self.config})
        result = scheduler.solve(delay_injection, objective, solver_config)
        return self._native_result(result)


class MaxDelayFirstSchedulerAdapter(_NativeSchedulerAdapter):
    """
    最大延误优先调度器（Max-Delay First）适配器
    封装 solver/max_delay_first_scheduler.py 的实现
    """

    solver_options = frozenset(('max_iterations', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="最大延误优先调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)

        self._scheduler = None

    def _get_scheduler(self):
        """延迟加载MaxDelayFirst调度器"""
        if self._scheduler is None:
            from solver.max_delay_first_scheduler import MaxDelayFirstScheduler
            self._scheduler = MaxDelayFirstScheduler(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time,
                **{k: self.config[k] for k in ('max_iterations', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio') if k in self.config}
            )
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.MAX_DELAY_FIRST


class HierarchicalSchedulerAdapter(BaseScheduler):
    """FCFS baseline + cropped fixed-order integer model + full-network gate.

    A cropped optimum is not a global-network optimum. An infeasible merge
    falls back to the validated FCFS candidate.
    """

    requires_complete_model = True
    solver_options = frozenset(('time_limit', 'optimality_gap', 'backend', 'external_snapshot', 'use_snapshot', 'skip_quality_gate', 'improvement_threshold_minutes', 'active_station_codes'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        **kwargs
    ):
        super().__init__(trains, stations, name="分层求解器", **kwargs)
        self._solver = None
        # 保存外部Snapshot标志（由SnapshotBuilder提供裁剪后的子网络时设为True）
        self.external_snapshot = kwargs.get("external_snapshot", False)
        # 保存solver_config相关参数（供消融实验使用）
        self.solver_config_override = {k: v for k, v in kwargs.items()
                                       if k in ("skip_quality_gate", "improvement_threshold_minutes", "use_snapshot", "time_limit", "optimality_gap", "backend", "headway_time", "min_stop_time", "active_station_codes")}

    def _get_scheduler(self):
        """创建新的分层求解器实例（避免数据污染）"""
        from solver.hierarchical_scheduler import HierarchicalScheduler
        return HierarchicalScheduler()

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.HIERARCHICAL

    def _solve(
        self,
        delay_injection: DelayInjection,
        objective: str = "min_total_delay"
    ) -> SchedulerResult:

        try:
            solver = self._get_scheduler()
            solver.budget_started_at = self._algorithm_started

            # 转换 trains 和 stations 为列表格式（HierarchicalScheduler需要）
            trains_list = []
            for train in self.trains:
                trains_list.append({
                    'train_id': train.train_id,
                    'train_type': getattr(train, 'train_type', 'G'),
                    'schedule': {
                        'stops': [
                            {
                                'station_code': s.station_code,
                                'station_name': getattr(s, 'station_name', ''),
                                'departure_time': s.departure_time,
                                'arrival_time': s.arrival_time,
                                'stop_duration': getattr(s, 'stop_duration', 0)
                            }
                            for s in (train.schedule.stops if train.schedule else [])
                        ]
                    }
                })

            stations_list = []
            for station in self.stations:
                stations_list.append({
                    'station_code': station.station_code,
                    'station_name': station.station_name,
                    'track_count': station.track_count,
                    'node_type': station.node_type
                })

            # 分层求解保留完整模型，缺少边界的外部裁剪由求解器拒绝。
            solver_config = {'optimization_objective': objective, 'problem_spec': self.problem_spec,
                             'cancel_event': self.config.get('cancel_event')}
            # 合并消融实验参数（skip_quality_gate, improvement_threshold_minutes, use_snapshot）
            solver_config.update(self.solver_config_override)
            result = solver.solve(
                all_trains=trains_list,
                all_stations=stations_list,
                delay_injection=delay_injection,
                solver_config=solver_config,
                external_snapshot=self.external_snapshot,
                use_snapshot=self.solver_config_override.get("use_snapshot", True)
            )

            # 转换结果格式
            if not result.success:
                return SchedulerResult(
                    success=False,
                    scheduler_name=self.name,
                    scheduler_type=self.scheduler_type,
                    optimized_schedule={},
                    metrics=EvaluationMetrics(),
                    message=f"分层求解失败: {result.message}", metadata=dict(result.metadata or {})
                )

            return SchedulerResult(
                success=True,
                scheduler_name=self.name,
                scheduler_type=self.scheduler_type,
                optimized_schedule=result.schedule or {},
                metrics=EvaluationMetrics(computation_time=result.solving_time),
                message=f"分层求解: {result.message} (模式: {result.solver_mode})",
                metadata=dict(result.metadata or {})
            )

        except Exception as e:
            from solver.problem import ProblemError
            from solver.runtime import RuntimeStop
            if isinstance(e, (ProblemError, RuntimeStop)):
                raise
            logger.error(f"[HierarchicalSchedulerAdapter] 求解失败: {e}")
            return SchedulerResult(
                success=False,
                scheduler_name=self.name,
                scheduler_type=self.scheduler_type,
                optimized_schedule={},
                metrics=EvaluationMetrics(),
                message=f"分层求解异常: {str(e)}"
            )


class SchedulerRegistry:
    """
    调度器注册表
    管理和创建各种调度器实例
    """
    
    _registry: Dict[str, Type[BaseScheduler]] = {}
    
    @classmethod
    def register(cls, name: str, scheduler_class: Type[BaseScheduler], *, replace: bool = False):
        """注册调度器类"""
        if not isinstance(name, str) or not name.strip() or not isinstance(scheduler_class, type) or not issubclass(scheduler_class, BaseScheduler):
            raise TypeError('注册项必须为具名BaseScheduler子类')
        if scheduler_class.solve is not BaseScheduler.solve:
            raise TypeError('扩展应实现_solve，不得覆盖统一solve校验边界')
        key = name.strip().lower()
        if key in cls._registry and not replace:
            raise ValueError(f'求解器{key}已经注册；替换需显式replace=True')
        cls._registry[key] = scheduler_class
    
    @classmethod
    def get(cls, name: str) -> Optional[Type[BaseScheduler]]:
        """获取调度器类"""
        return cls._registry.get(name.lower())
    
    @classmethod
    def list_available(cls) -> List[str]:
        """列出所有已注册的调度器"""
        return list(cls._registry.keys())
    
    @classmethod
    def create(
        cls,
        name: str,
        trains: List[Train],
        stations: List[Station],
        **kwargs
    ) -> Optional[BaseScheduler]:
        """
        创建调度器实例
        
        Args:
            name: 调度器名称
            trains: 列车列表
            stations: 车站列表
            **kwargs: 其他参数
        
        Returns:
            调度器实例，如果名称不存在则返回None
        """
        scheduler_class = cls.get(name)
        if scheduler_class is None:
            logger.warning(f"未找到调度器: {name}")
            return None
        instance = scheduler_class(trains, stations, **kwargs)
        if instance.name == 'BaseScheduler':
            instance.name = name.lower()
        return instance
    
    @classmethod
    def create_all(
        cls,
        trains: List[Train],
        stations: List[Station],
        **kwargs
    ) -> Dict[str, BaseScheduler]:
        """
        创建所有已注册的调度器实例
        
        Args:
            trains: 列车列表
            stations: 车站列表
            **kwargs: 其他参数
        
        Returns:
            调度器实例字典 {名称: 实例}
        """
        schedulers = {}
        for name, scheduler_class in cls._registry.items():
            try:
                instance = scheduler_class(trains, stations, **kwargs)
                schedulers[name] = instance
            except Exception as e:
                logger.error(f"创建调度器 {name} 失败: {e}")
        
        return schedulers


class ILSSchedulerAdapter(_NativeSchedulerAdapter):
    """
    迭代局部搜索调度器（Iterated Local Search, ILS）适配器
    封装 solver/ils_scheduler.py 的完整 ILS 实现

    算法框架（Lourenço, Martin & Stützle, 2019）：
    1. GenerateInitialSolution: FCFS + 延误传播
    2. LocalSearch: 多算子局部搜索（停站压缩 + 区间压缩 + 列车重排序 + 发车微调）
    3. Perturbation: 面向铁路的扰动（发车顺序扰动 + 延误注入扰动 + 自适应强度）
    4. AcceptanceCriterion: 模拟退火 Metropolis 准则 + 搜索停滞强扰动重启

    参考文献：
    - Lourenço, H.R., Martin, O.C. and Stützle, T. (2019)
      "Iterated Local Search: Framework and Applications."
      In: Handbook of Metaheuristics, 3rd ed. Springer.
    - Tornquist, J. and Persson, J.A. (2007)
      "N-tracked railway traffic re-scheduling during disturbances."
      Transportation Research Part B, 41(3), 342-362.
    - Sama, M., et al. (2017)
      "Metaheuristics for efficient train dispatching."
      Journal of Rail Transport Planning & Management, 7(1-2), 33-49.
    """

    solver_options = frozenset(('seed', 'max_iterations', 'max_ils_iterations', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_iterations: int = None,
        max_ils_iterations: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="ILS迭代局部搜索调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        self.max_ils_iterations = max_ils_iterations if max_ils_iterations is not None else max_iterations
        self._scheduler = None

    def _get_scheduler(self):
        if self._scheduler is None:
            from solver.ils_scheduler import ILSSolver
            skwargs = dict(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
            if self.max_ils_iterations is not None:
                skwargs["max_ils_iterations"] = self.max_ils_iterations
            skwargs.update({k: self.config[k] for k in ('seed', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio') if k in self.config})
            self._scheduler = ILSSolver(**skwargs)
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.ILS


class ALNSSchedulerAdapter(_NativeSchedulerAdapter):
    """
    自适应大邻域搜索调度器 (Adaptive Large Neighborhood Search, ALNS) 适配器
    封装 solver/alns_scheduler.py 的完整 ALNS 实现

    算法框架 (Ropke & Pisinger 2006):
    1. 初始解: FCFS + ISC 压缩
    2. Destroy 算子 (4个): Random / WorstDelay / Station / Related (Shaw)
    3. Repair 算子 (3个): Sequential FCFS / Sorted Reinsertion / Greedy Reinsertion
    4. 自适应权重: 轮盘赌选择 + 分段得分更新
    5. 接受准则: Simulated Annealing (Metropolis)

    参考文献:
    - Ropke, S. and Pisinger, D. (2006) Transportation Science, 40(4), 455-472.
    - Sama, M., et al. (2017) Journal of Rail Transport Planning & Management, 7(1-2), 33-49.
    """

    solver_options = frozenset(('seed', 'max_iterations', 'max_alns_iterations', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_iterations: int = None,
        max_alns_iterations: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="ALNS自适应大邻域搜索调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        self.max_alns_iterations = max_alns_iterations if max_alns_iterations is not None else max_iterations
        self._scheduler = None

    def _get_scheduler(self):
        if self._scheduler is None:
            from solver.alns_scheduler import ALNSSolver
            skwargs = dict(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
            if self.max_alns_iterations is not None:
                skwargs["max_alns_iterations"] = self.max_alns_iterations
            skwargs.update({k: self.config[k] for k in ('seed', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio') if k in self.config})
            self._scheduler = ALNSSolver(**skwargs)
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.ALNS


class GASchedulerAdapter(_NativeSchedulerAdapter):
    """
    遗传算法调度器 (Genetic Algorithm, GA) 适配器
    封装 solver/ga_scheduler.py 的完整 GA 实现

    算法框架 (Goldberg 1989; Nitisiri et al. 2019):
    1. Encoding: 优先级实数编码（每列车 [0,1] 优先级值）
    2. Decoding: 优先级驱动贪心调度 + ISC 压缩
    3. Selection: 锦标赛选择 (k=3) + 精英保留
    4. Crossover: BLX-α 混合交叉
    5. Mutation: 高斯扰动变异
    6. Termination: 最大代数 / 停滞检测

    参考文献:
    - Holland, J.H. (1975/1992) MIT Press.
    - Goldberg, D.E. (1989) Addison-Wesley.
    - Nitisiri, K., et al. (2019) Proc. ICAI.
    """

    solver_options = frozenset(('seed', 'max_iterations', 'max_generations', 'pop_size', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_iterations: int = None,
        max_generations: int = None,
        pop_size: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="GA遗传算法调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        self.max_generations = max_generations if max_generations is not None else max_iterations
        self.pop_size = pop_size
        self._scheduler = None

    def _get_scheduler(self):
        if self._scheduler is None:
            from solver.ga_scheduler import GASolver
            skwargs = dict(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
            if self.max_generations is not None:
                skwargs["max_generations"] = self.max_generations
            if self.pop_size is not None:
                skwargs["pop_size"] = self.pop_size
            skwargs.update({k: self.config[k] for k in ('seed', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio') if k in self.config})
            self._scheduler = GASolver(**skwargs)
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.GA


class PSOSchedulerAdapter(_NativeSchedulerAdapter):
    """
    粒子群优化调度器 (Particle Swarm Optimization, PSO) 适配器
    封装 solver/pso_scheduler.py 的完整 PSO 实现

    算法框架 (Kennedy & Eberhart 1995; Shi & Eberhart 1998):
    1. 初始化: 随机位置/速度
    2. 速度更新: v←ω·v+c₁r₁(pbest-x)+c₂r₂(gbest-x)
    3. 位置更新: x←x+v
    4. 时变惯性权重: ω=0.9→0.4
    5. 边界处理: clamp x∈[0,1], v∈[-vmax,vmax]

    参考文献:
    - Kennedy, J. and Eberhart, R. (1995) Proc. IEEE ICNN.
    - Shi, Y. and Eberhart, R. (1998) Proc. IEEE CEC.
    """

    solver_options = frozenset(('seed', 'max_iterations', 'swarm_size', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio'))

    def __init__(
        self,
        trains: List[Train],
        stations: List[Station],
        headway_time: int = None,
        min_stop_time: int = None,
        max_iterations: int = None,
        swarm_size: int = None,
        **kwargs
    ):
        super().__init__(trains, stations, name="PSO粒子群优化调度器", **kwargs)
        self._configure_timing(headway_time, min_stop_time)
        self.max_iterations = max_iterations
        self.swarm_size = swarm_size
        self._scheduler = None

    def _get_scheduler(self):
        if self._scheduler is None:
            from solver.pso_scheduler import PSOSolver
            skwargs = dict(
                trains=self.trains,
                stations=self.stations,
                problem_spec=self.problem_spec,
                headway_time=self.headway_time,
                min_stop_time=self.min_stop_time
            )
            if self.max_iterations is not None:
                skwargs["max_iterations"] = self.max_iterations
            if self.swarm_size is not None:
                skwargs["swarm_size"] = self.swarm_size
            skwargs.update({k: self.config[k] for k in ('seed', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio') if k in self.config})
            self._scheduler = PSOSolver(**skwargs)
        return self._scheduler

    @property
    def scheduler_type(self) -> SchedulerType:
        return SchedulerType.PSO


# 注册内置调度器（只注册实际可用的，避免别名重复出现在列表中）
SchedulerRegistry.register("fcfs", FCFSSchedulerAdapter)
SchedulerRegistry.register("mip", MIPSchedulerAdapter)
SchedulerRegistry.register("max-delay-first", MaxDelayFirstSchedulerAdapter)
SchedulerRegistry.register("hierarchical", HierarchicalSchedulerAdapter)
SchedulerRegistry.register("ils", ILSSchedulerAdapter)
SchedulerRegistry.register("alns", ALNSSchedulerAdapter)
SchedulerRegistry.register("ga", GASchedulerAdapter)
SchedulerRegistry.register("pso", PSOSchedulerAdapter)


# 测试代码
if __name__ == "__main__":
    from models.data_loader import get_trains_pydantic, get_stations_pydantic
    trains = get_trains_pydantic()[:10]
    stations = get_stations_pydantic()
    
    print("已注册的调度器:", SchedulerRegistry.list_available())
    
    # 测试创建调度器
    fcfs = SchedulerRegistry.create("fcfs", trains, stations)
    print(f"FCFS调度器: {fcfs.description}")
    
    mip = SchedulerRegistry.create("mip", trains, stations)
    print(f"MIP调度器: {mip.description}")
