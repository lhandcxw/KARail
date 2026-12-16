# -*- coding: utf-8 -*-
"""FCFS 基线、冻结窗口外事件的整数优化与完整候选检查。

窗口优化不提供完整网络最优性证明；质量门控使用完整候选指标。
耗时和改进幅度需以实际实例测量结果为准。
"""

import time
from typing import Dict, Any, Optional
from dataclasses import dataclass
from enum import Enum

from config import DispatchEnvConfig


class SolverMode(Enum):
    """求解模式枚举"""
    FCFS_ONLY = "fcfs_only"           # 仅FCFS（问题简单）
    HIERARCHICAL = "hierarchical"     # 分层求解（标准模式）
    MIP_ONLY = "mip_only"             # 仅MIP（已知规模可控）


@dataclass
class HierarchicalResult:
    """分层求解结果"""
    solver_mode: str
    success: bool
    schedule: Dict[str, Any]
    metrics: Dict[str, Any]
    solving_time: float
    message: str
    layer1_fcfs: Optional[Dict] = None
    layer2_mip: Optional[Dict] = None
    # 裁剪规模信息（用于实验2记录）
    original_train_count: int = 0
    original_station_count: int = 0
    mip_train_count: int = 0
    mip_station_count: int = 0
    window_size: int = 0
    metadata: Optional[Dict[str, Any]] = None


class HierarchicalScheduler:
    """
    分层求解器 - 解决MIP规模问题的核心算法
    
    使用方式：
    solver = HierarchicalScheduler()
    result = solver.solve(trains, stations, delay_injection, config)
    """

    def solve(self, all_trains, all_stations, delay_injection, solver_config=None,
              use_snapshot=True, external_snapshot=False):
        """Optimize selected events while retaining every boundary/resource edge.

        Outside events are fixed to the validated FCFS witness. This restricted
        optimum never implies a global network optimum or an operating certificate.
        """
        from dataclasses import replace
        from models.data_models import Train, Station, DelayInjection
        from solver.problem import compile_problem, ProblemError, Schedule
        from solver.fcfs_scheduler import FCFSScheduler
        from solver.mip_scheduler import MIPScheduler
        from solver.runtime import RuntimeStop
        from rules.ttr_validator import validate_ttr
        started = getattr(self, 'budget_started_at', None)
        if started is None:
            started = time.perf_counter()
        cfg = dict(solver_config or {})
        if external_snapshot:
            raise ProblemError('外部裁剪缺少完整事件与边界资源；请提供完整模型并使用内部冻结窗口', 'NEED_MORE_DATA')
        trains = [Train.model_validate(t) if isinstance(t, dict) else t for t in all_trains]
        stations = [Station.model_validate(s) if isinstance(s, dict) else s for s in all_stations]
        request = DelayInjection.model_validate(delay_injection) if isinstance(delay_injection, dict) else delay_injection
        objective = cfg.get('optimization_objective', 'min_total_delay')
        spec = compile_problem(trains, stations, headway_time=cfg.get('headway_time'),
                               min_stop_time=cfg.get('min_stop_time'),
                               constraint_profile=cfg.get('constraint_profile'), problem_spec=cfg.get('problem_spec'))
        if spec.profile != 'P_FIXED':
            raise ProblemError('Hierarchical仅支持P_FIXED', 'UNSUPPORTED')
        baseline = FCFSScheduler(trains, stations, problem_spec=spec)
        baseline.time_limit = cfg.get('time_limit')
        baseline.cancel_event = cfg.get('cancel_event')
        baseline._request_budget_started_at = started
        self.active_solver = baseline
        baseline_kind = 'FCFS_PLANNED_DURATION_SUBSPACE'
        try:
            fcfs = baseline.solve(request, objective)
        except RuntimeStop as stopped:
            fcfs = baseline.recover_runtime_result(stopped)
        except ProblemError as exc:
            if exc.status != 'NO_SOLUTION_FOUND':
                raise
            from solver.base import BaseSolver
            baseline = BaseSolver(trains, stations, problem_spec=spec)
            baseline.set_objective(objective)
            baseline.cancel_event = cfg.get('cancel_event')
            baseline.time_limit = cfg.get('time_limit')
            baseline._request_budget_started_at = started
            self.active_solver = baseline
            try:
                candidate, affected, _ = baseline.build_initial_schedule(request, allow_compression=True)
                fcfs = baseline.build_result(candidate,time.perf_counter()-started,affected,
                    '保留计划时长的基线不可用，采用共同下限的已验证初始化候选')
            except RuntimeStop as stopped:
                fcfs = baseline.recover_runtime_result(stopped)
            baseline_kind = 'RELAXED_TIMING_FALLBACK'
        if not fcfs.success:
            return HierarchicalResult('fcfs_only', False, {}, {}, time.perf_counter()-started,
                                      fcfs.message, metadata=fcfs.metadata)
        max_minutes = fcfs.delay_statistics.get('max_delay_seconds', 0)/60
        selected = set(spec.topology)
        if cfg.get('active_station_codes') is not None:
            codes = cfg['active_station_codes']
            if not isinstance(codes, list) or not codes or any(not isinstance(code, str) for code in codes) or not set(codes) <= set(spec.topology):
                raise ProblemError('快照调整车站须为完整模型内的非空站码列表', 'INVALID_INPUT')
            selected = set(codes)
        elif use_snapshot and not external_snapshot:
            location = request.injected_delays[0].location.station_code if request.injected_delays else spec.topology[0]
            center = spec.topology.index(location)
            prefix = 'hierarchical_window.window_size_by_delay.'
            radius = DispatchEnvConfig.get(prefix+'critical_window_size', 10)
            for label in ('low', 'medium', 'high'):
                if max_minutes < DispatchEnvConfig.get(prefix+label+'_delay_threshold'):
                    radius = DispatchEnvConfig.get(prefix+label+'_window_size')
                    break
            selected = set(spec.topology[max(0, center-radius):center+radius+1])
        witness = {(tid, row['station_code']): [baseline.time_to_seconds(row['arrival_time']),
                   baseline.time_to_seconds(row['departure_time'])]
                   for tid, rows in fcfs.optimized_schedule.items() for row in rows}
        fixed = list(spec.frozen_events)
        for event in spec.events:
            if event.station not in selected:
                fixed.extend((event.train, event.station, side, witness[event.key][side]) for side in (0, 1))
        local_spec = replace(spec, frozen_events=tuple(sorted(set(fixed))))
        mip = None
        chosen = fcfs
        mode = 'fcfs_only'
        threshold = cfg.get('improvement_threshold_minutes', DispatchEnvConfig.hierarchical_max_mip_improvement_minutes())
        if max_minutes >= DispatchEnvConfig.hierarchical_max_delay_for_fcfs_minutes() or cfg.get('skip_quality_gate'):
            remaining = cfg.get('time_limit')
            if remaining is not None:
                remaining -= time.perf_counter()-started
            if remaining is None or remaining > 0:
                child_started = time.perf_counter()
                optimizer = MIPScheduler(trains, stations, problem_spec=local_spec)
                optimizer.cancel_event = cfg.get('cancel_event')
                optimizer._request_budget_started_at = child_started
                self.active_solver = optimizer
                mip_cfg = {k: cfg[k] for k in ('backend', 'optimality_gap') if k in cfg}
                if remaining is not None:
                    mip_cfg['time_limit'] = remaining
                try:
                    mip = optimizer.solve(request, objective, mip_cfg)
                except RuntimeStop as stopped:
                    mip = optimizer.recover_runtime_result(stopped)
                if mip.metadata.get('status') == 'CANCELLED':
                    return HierarchicalResult('hierarchical', False, {}, {}, time.perf_counter()-started,
                                              mip.message, metadata=mip.metadata)
                if mip.success:
                    candidate = Schedule({(tid, row['station_code']): [baseline.time_to_seconds(row['arrival_time']),
                        baseline.time_to_seconds(row['departure_time'])] for tid, rows in mip.optimized_schedule.items()
                        for row in rows}, spec.orders())
                    checked = validate_ttr(spec, candidate, baseline._initial_delays, candidate.orders)
                    improvement = baseline.compute_objective(witness)-checked.objectives[objective] if checked.valid else -1
                    if checked.valid and improvement >= 0 and (cfg.get('skip_quality_gate') or improvement >= threshold*60):
                        chosen = mip
                        mode = 'hierarchical' if len(selected) < len(spec.topology) else 'mip_only'
        metadata = dict(chosen.metadata or {})
        metadata.update(spec.metadata())
        metadata.update(optimality_proven=False, restricted_optimality_proven=bool(
            chosen is mip and mip.success and mip.metadata.get('optimality_proven')),
            restricted_profile_fingerprint=local_spec.fingerprint,
            selected_stations=sorted(selected), frozen_outside_event_count=sum(e.station not in selected for e in spec.events),
            order_scope='fixed_resource_order', quality_gate_objective=objective)
        metadata['layer1_baseline_kind'] = baseline_kind
        if chosen is mip and metadata.get('status') == 'OPTIMAL_FIXED_ORDER':
            metadata['status'] = 'OPTIMAL_RESTRICTED_FIXED_ORDER'
        return HierarchicalResult(mode, chosen.success, chosen.optimized_schedule, chosen.delay_statistics,
            time.perf_counter()-started, '完整模型保留边界约束，窗口外到发事件冻结于FCFS候选',
            original_train_count=len(trains), original_station_count=len(stations),
            mip_train_count=len(trains) if mip else 0, mip_station_count=len(selected) if mip else 0,
            window_size=len(selected), metadata=metadata)


def create_hierarchical_solver() -> HierarchicalScheduler:
    """创建分层求解器实例"""
    return HierarchicalScheduler()
