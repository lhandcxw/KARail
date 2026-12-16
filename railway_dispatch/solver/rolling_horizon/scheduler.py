# -*- coding: utf-8 -*-
"""
滚动时域调度器 · 编排器
========================
RollingHorizonScheduler：在既有求解器之上包装滚动时域序贯决策。
"""

from __future__ import annotations

import time
import json
import copy
from typing import Dict, List, Optional, Any, TYPE_CHECKING

from ._core import _time_str_to_seconds, _sec_to_time_str, logger, _DIAGRAM_ROOT, _date_directory, _write_json_atomic
from .state import ScheduleState, DispatchOrder, DispatchOrderType

if TYPE_CHECKING:
    from scheduler_comparison.scheduler_interface import SchedulerResult

# ═══════════════════════════════════════════════════════════════════════════
# 滚动时域编排器
# ═══════════════════════════════════════════════════════════════════════════

class RollingHorizonScheduler:
    """
    滚动时域调度编排器

    在现有求解器（MIP/ILS/ALNS/GA/PSO 等）之上包装一层，支持:
      1. 序贯多事故决策 — 每次事故基于上次调整后的状态
      2. 冻结视界 — 已过去的车站不可修改
      3. 稀疏延误与完整已提交运行图共同保存
      4. 基本运行图始终不变 — 延误计算始终以原始时刻表为基准

    范围：项目基础连续处置，冻结由前版时刻表推定；不声称完整实现文献中的滚动优化。

    用法:
      >>> rhs = RollingHorizonScheduler(trains, stations, inner_solver="fcfs")
      >>> # 事故 #1: 10:00 突发故障
      >>> state, result = rhs.handle_disruption(
      ...     disruption_1, current_time_sec=36000
      ... )
      >>> # 事故 #2: 14:00 临时限速（基于事故 #1 后的状态）
      >>> state, result = rhs.handle_disruption(
      ...     disruption_2, current_state=state, current_time_sec=50400
      ... )
    """

    def __init__(
        self,
        trains: List[Any],
        stations: List[Any],
        inner_solver: str = "fcfs",
        **solver_kwargs
    ):
        """
        初始化滚动时域编排器

        Args:
            trains: 列车列表（Pydantic Train 模型或 dict）
            stations: 车站列表（Pydantic Station 模型或 dict）
            inner_solver: 内层求解器名称 ("fcfs", "mip", "ils", "alns", "ga", "pso", 等)
            **solver_kwargs: 传递给内层求解器的参数
        """
        # 存储原始数据（不可变——基本运行图）
        self._original_trains = copy.deepcopy(trains)
        self._original_stations = copy.deepcopy(stations)
        self.inner_solver_name = inner_solver
        self.solver_kwargs = solver_kwargs
        from models.data_models import Train, Station
        from solver.problem import compile_problem
        self._original_trains = [Train.model_validate(t) if isinstance(t, dict) else t for t in self._original_trains]
        self._original_stations = [Station.model_validate(s) if isinstance(s, dict) else s for s in self._original_stations]
        profile = dict(solver_kwargs.get('constraint_profile') or {})
        for key in ('stop_time_redundancy_ratio', 'running_time_redundancy_ratio'):
            if key in solver_kwargs:
                profile[key] = solver_kwargs[key]
        self.problem_spec = compile_problem(self._original_trains, self._original_stations,
            headway_time=solver_kwargs.get('headway_time'), min_stop_time=solver_kwargs.get('min_stop_time'),
            constraint_profile=profile, problem_spec=solver_kwargs.get('problem_spec'))

        # compile_problem has already checked train/stop identities and clocks.
        self._planned_departures = {event.key: event.departure for event in self.problem_spec.events}

    # ── 公共接口 ──────────────────────────────────────────────────────────

    def handle_disruption(self, disruption, current_state=None, current_time_sec=0,
                          objective="min_total_delay"):
        """Basic sequential dispatch: validate a complete candidate before committing.

        Past events are inferred from the previous project timetable; this does
        not model measured train positions or advanced rolling optimization.
        """
        from models.data_models import DelayInjection
        from solver.contract import snapshot_dwell_seconds
        from solver.base import BaseSolver
        started = time.perf_counter()
        if isinstance(current_time_sec, bool) or not isinstance(current_time_sec, int) or current_time_sec < 0:
            raise ValueError('事件时间必须是非负整数秒')
        state = copy.deepcopy(current_state) if current_state is not None else ScheduleState()
        if current_time_sec < state.frozen_before_sec:
            raise ValueError('事件时间不能早于已冻结视界')
        if state.last_optimized_schedule is not None:
            routes = {t.train_id: [stop.station_code for stop in t.schedule.stops] for t in self._original_trains}
            snapshot_dwell_seconds(state.last_optimized_schedule, routes)
        disruption = DelayInjection.model_validate(disruption)
        checker = BaseSolver(self._original_trains, self._original_stations,
                             problem_spec=self.problem_spec)
        checker.set_objective(objective)
        _, _, new_floors = checker.build_initial_schedule(disruption, allow_compression=True)
        # A node injection shifts both arrival and departure. It cannot revise
        # an arrival already recorded before the current project time.
        previous = self.get_current_timetable(state)
        for tid, sc in new_floors:
            row = next(row for row in previous[tid] if row['station_code'] == sc)
            if _time_str_to_seconds(row['current_arrival']) < current_time_sec:
                raise ValueError('注入节点已有过去到达事件；请选择尚未到达的节点')
        self._mark_passed_stations(state, self._raw_timetable(previous), current_time_sec)
        order = self._create_dispatch_order(disruption, current_time_sec, state.stage + 1)
        enhanced = self._build_enhanced_disruption(disruption, state)
        from dataclasses import replace
        fixed = list(self.problem_spec.frozen_events)
        for tid, rows in previous.items():
            for row in rows:
                for event, side in (('arrival', 0), ('departure', 1)):
                    actual = _time_str_to_seconds(row['current_'+event])
                    if actual < current_time_sec:
                        fixed.append((tid, row['station_code'], side, actual))
        active_spec = replace(self.problem_spec, frozen_events=tuple(sorted(set(fixed))))
        # A complete timetable preserves section bounds and comparable totals.
        full_input = [train.model_dump() for train in self._original_trains]
        result = self._run_inner_solver(full_input, enhanced, objective, active_spec)
        if result.success:
            self._validate_candidate(result, previous, enhanced, current_time_sec, objective)
        if not result.success:
            # A failed attempt does not move the committed plan or its horizon.
            return copy.deepcopy(current_state) if current_state is not None else ScheduleState(), result
        new_state = self._update_state_from_result(state, result, order, current_time_sec, disruption)
        order.processing_duration_seconds = time.perf_counter() - started
        order.solver_used = result.scheduler_name
        order.total_delay_after_min = new_state.last_total_delay_min
        return new_state, result

    @staticmethod
    def _raw_timetable(timetable):
        return {tid: [dict(station_code=row['station_code'], arrival_time=row['current_arrival'],
                           departure_time=row['current_departure']) for row in rows]
                for tid, rows in timetable.items()}

    def _validate_candidate(self, result, previous, disruption, current_time_sec, objective):
        """Merge immutable past events and check the complete original graph."""
        from solver.base import BaseSolver
        from scheduler_comparison.metrics import MetricsDefinition
        # Inner bounds/status describe the candidate before frozen-event merge.
        # Keep them as diagnostics, not a certificate for the merged timetable.
        result.metadata['inner_solver_metadata'] = copy.deepcopy(result.metadata)
        for key in ('best_bound', 'actual_gap', 'native_status', 'pulp_status', 'solution_status'):
            result.metadata.pop(key, None)
        try:
            candidate = copy.deepcopy(result.optimized_schedule)
            if set(candidate) != set(previous): raise ValueError('候选列车集合不完整')
            for tid, rows in previous.items():
                if [r['station_code'] for r in candidate[tid]] != [r['station_code'] for r in rows]:
                    raise ValueError('候选站序不完整')
                for row, old in zip(candidate[tid], rows):
                    for event in ('arrival', 'departure'):
                        if _time_str_to_seconds(old['current_' + event]) < current_time_sec:
                            row[event + '_time'] = old['current_' + event]
            checker = BaseSolver(self._original_trains, self._original_stations, problem_spec=self.problem_spec)
            checker.set_objective(objective);checker.build_initial_schedule(disruption, allow_compression=True)
            internal = {(tid,r['station_code']): (_time_str_to_seconds(r['arrival_time']),
                         _time_str_to_seconds(r['departure_time'])) for tid,rows in candidate.items() for r in rows}
            errors = checker.check_schedule(internal)
            if errors: raise ValueError('; '.join(errors[:3]))
            baseline = checker.get_original_schedule()
            for tid, rows in candidate.items():
                for row, original in zip(rows,baseline[tid]):
                    row['original_arrival'] = original['arrival_time']
                    row['original_departure'] = original['departure_time']
                    row['delay_seconds'] = internal[(tid,row['station_code'])][1] - _time_str_to_seconds(original['departure_time'])
            result.metrics = MetricsDefinition.calculate_metrics(candidate,baseline,result.metrics.computation_time)
            result.optimized_schedule = candidate
            result.metadata.update(validation_passed=True, rolling_state_committable=True,
                optimality_proven=False, status='feasible', rolling_mode='basic_sequential_full_timetable',
                objective_value_seconds=checker.compute_objective(internal))
        except Exception as exc:
            result.success=False;result.optimized_schedule={}
            result.message='滚动候选未通过完整图检查，原状态保留：' + str(exc)
            result.metadata.update(validation_passed=False,rolling_state_committable=False,
                                   optimality_proven=False,status='invalid',objective_value_seconds=None)

    def get_recovery_info(self, state: ScheduleState) -> Dict[str, Any]:
        """
        获取恢复进度信息——对应调度员的"恢复正常运行"判断。

        返回:
          - recovery_progress: 相对于首次事故后的恢复百分比
          - remaining_delayed_trains: 仍有延误的列车数
          - 无正延误基线时恢复百分比不可用
        """
        if not state.dispatch_orders:
            return {"message": "无调度命令记录"}

        # 首次事故后的总延误
        first_result = state.dispatch_orders[0]
        initial_delay = first_result.total_delay_after_min or 0

        # 当前总延误
        current_delay = state.last_total_delay_min

        # 恢复进度（延误减少百分比）
        if initial_delay > 0:
            recovery_pct = round((initial_delay - current_delay) / initial_delay * 100, 1)
        else:
            recovery_pct = None

        # 仍有延误的列车
        delayed_count = len([
            tid for tid, ds in state.accumulated_delays.items()
            if any(d > 0 for d in ds.values())
        ])

        return {
            "stage": state.stage,
            "initial_total_delay_min": initial_delay,
            "current_total_delay_min": current_delay,
            "recovery_progress_pct": recovery_pct,
            "remaining_delayed_trains": delayed_count,
            "dispatch_orders_count": len(state.dispatch_orders),
        }

    # ── 内部方法：冻结与数据准备 ──────────────────────────────────────────

    def _build_enhanced_disruption(self, disruption, state: ScheduleState):
        """Retain each train's departure delay floor at its first unpassed stop."""
        from models.data_models import InjectedDelay, DelayLocation

        enhanced = disruption.model_copy(deep=True)
        for train in self._original_trains:
            tid = train.train_id
            passed = set(state.passed_stations.get(tid, ()))
            first = next((stop.station_code for stop in train.schedule.stops
                          if stop.station_code not in passed), None)
            if first is None:
                continue
            accumulated = state.get_accumulated_delay_at_station(tid, first)
            if accumulated > 0:
                # The shared solver contract combines duplicate floors by max.
                enhanced.injected_delays.append(InjectedDelay(
                    train_id=tid, location=DelayLocation(location_type="station", station_code=first),
                    initial_delay_seconds=accumulated, timestamp="accumulated"))

        enhanced.affected_trains = sorted(set(enhanced.affected_trains)
                                          | {delay.train_id for delay in enhanced.injected_delays})
        return enhanced

    def _run_inner_solver(self, frozen_trains_data, disruption, objective, problem_spec=None):
        """Use the public adapter without dropping original Train/Station fields."""
        from scheduler_comparison.scheduler_interface import SchedulerRegistry
        options = {k: v for k, v in self.solver_kwargs.items() if k not in
                   ('problem_spec', 'constraint_profile', 'stop_time_redundancy_ratio', 'running_time_redundancy_ratio')}
        options['problem_spec'] = problem_spec or self.problem_spec
        solver = SchedulerRegistry.create(self.inner_solver_name, frozen_trains_data,
                                          self._original_stations, **options)
        return solver.solve(disruption, objective=objective)

    def _update_state_from_result(
        self,
        old_state: ScheduleState,
        result: Any,
        order: DispatchOrder,
        current_time_sec: int,
        disruption: Any,
    ) -> ScheduleState:
        """
        从求解结果中提取新的 ScheduleState。

        关键操作:
          1. 标记已通过的车站（冻结时刻之前的）
          2. 计算累积延误
          3. 追加调度命令
        """
        if not result.success:
            return copy.deepcopy(old_state)
        new_state = ScheduleState(
            frozen_before_sec=current_time_sec,
            accumulated_delays=copy.deepcopy(old_state.accumulated_delays),
            passed_stations=copy.deepcopy(old_state.passed_stations),
            dispatch_orders=copy.deepcopy(old_state.dispatch_orders) + [order],
            stage=old_state.stage + 1,
        )

        # 从求解结果中提取延误信息
        optimized_schedule = getattr(result, 'optimized_schedule', {})
        metrics = getattr(result, 'metrics', None)

        if metrics:
            new_state.last_total_delay_min = getattr(metrics, 'total_delay_seconds', 0) / 60
            new_state.last_max_delay_min = getattr(metrics, 'max_delay_seconds', 0) / 60
            new_state.last_solver_used = result.scheduler_name

        # 存储完整的优化时刻表（用于后续重建当前运行图）
        if optimized_schedule:
            new_state.last_optimized_schedule = copy.deepcopy(optimized_schedule)

        # 计算每列车在每站的累积延误
        self._compute_accumulated_delays(new_state, optimized_schedule)

        # 标记已通过的车站（使用优化后的实际时刻）
        self._mark_passed_stations(new_state, optimized_schedule, current_time_sec)

        # 从 affected_trains 中补充未在 optimized_schedule 中出现的列车
        for tid in getattr(disruption, 'affected_trains', []):
            if tid not in new_state.passed_stations:
                # 确保受影响列车至少有状态记录
                if tid not in new_state.accumulated_delays:
                    new_state.accumulated_delays[tid] = {}

        return new_state

    def _compute_accumulated_delays(self, state, optimized_schedule):
        """Current positive departure deltas, not historical maxima."""
        for tid, stops in optimized_schedule.items():
            delays = {}
            for row in stops:
                sc = row['station_code']
                delay = _time_str_to_seconds(row['departure_time']) - self._planned_departures[(tid, sc)]
                if delay > 0: delays[sc] = delay
            state.accumulated_delays[tid] = delays

    def _mark_passed_stations(self, state, optimized_schedule, current_time_sec):
        """Infer passed nodes from the committed project timetable only."""
        for tid, rows in optimized_schedule.items():
            passed = state.passed_stations.setdefault(tid, [])
            known = set(passed)
            for row in rows:
                sc = row['station_code']
                if _time_str_to_seconds(row['departure_time']) < current_time_sec and sc not in known:
                    passed.append(sc)
                    known.add(sc)

    def _create_dispatch_order(
        self,
        disruption: Any,
        current_time_sec: int,
        stage: int,
    ) -> DispatchOrder:
        """从 DelayInjection 创建调度命令"""
        # 确定类型
        scenario_type = getattr(disruption, 'scenario_type', None)
        if hasattr(scenario_type, 'value'):
            st = scenario_type.value
        else:
            st = str(scenario_type) if scenario_type else "临时限速"

        type_map = {
            "temporary_speed_limit": DispatchOrderType.TEMPORARY_SPEED_LIMIT,
            "sudden_failure": DispatchOrderType.SUDDEN_FAILURE,
            "section_interrupt": DispatchOrderType.SECTION_BLOCKADE,
            "weather_restriction": DispatchOrderType.WEATHER_RESTRICTION,
        }
        order_type = type_map.get(st, DispatchOrderType.OTHER)

        # 计算延误分钟数
        delay_minutes = 0
        if hasattr(disruption, 'injected_delays') and disruption.injected_delays:
            delay_minutes = sum(
                d.initial_delay_seconds for d in disruption.injected_delays
            ) / 60

        # 提取受影响车站
        affected_stations = []
        if hasattr(disruption, 'injected_delays'):
            for d in disruption.injected_delays:
                if hasattr(d, 'location') and d.location.station_code:
                    affected_stations.append(d.location.station_code)

        # 项目事件编号由阶段与服务日时刻构成，不代表运营方命令编号。
        return DispatchOrder(
            order_id=f"D-{stage:03d}-{_sec_to_time_str(current_time_sec).replace(':', '')}",
            order_type=order_type,
            issued_at_sec=current_time_sec,
            affected_station_codes=affected_stations,
            affected_section_ids=sorted({d.location.section_id for d in disruption.injected_delays
                                         if d.location.section_id}),
            affected_train_ids=list(getattr(disruption, 'affected_trains', [])),
            delay_minutes=delay_minutes,
            detail_params=copy.deepcopy(getattr(disruption, 'scenario_params', {}) or {}),
        )

    # ── 查询接口 ──────────────────────────────────────────────────────────

    def get_current_timetable(self, state: ScheduleState) -> Dict[str, List[Dict]]:
        """
        获取当前运行图（= 基本图 + 全部累积延误 + 最近优化结果）。

        这是用户查询的权威数据源。调度员问 "G1563 现在预计几点到 AYD？"
        时，答案来自此方法返回的 current_arrival 字段。

        Returns:
            {train_id: [{station_code, original_arrival, current_arrival,
                         original_departure, current_departure, delay_minutes, is_passed}]}
        """
        return state.reconstruct_full_timetable(
            self._original_trains,
            state.last_optimized_schedule,
        )

    def query_train(self, state: ScheduleState, train_id: str) -> Optional[List[Dict]]:
        """
        查询指定列车的当前状态。

        Returns:
            [{station_code, original_arrival, current_arrival,
              original_departure, current_departure, delay_minutes, is_passed}]
        """
        timetable = self.get_current_timetable(state)
        return timetable.get(train_id)

    def query_station(
        self, state: ScheduleState, station_code: str, time_sec: Optional[int] = None
    ) -> List[Dict]:
        """
        查询某站在特定时刻（或全天）的列车到发情况。

        Args:
            station_code: 车站代码
            time_sec: 时间范围（秒），None = 全天

        Returns:
            经停该站的列车列表，含当前预计到发时刻和延误信息
        """
        timetable = self.get_current_timetable(state)
        result = []

        for tid, stops in timetable.items():
            for s in stops:
                if s["station_code"] != station_code:
                    continue
                # 如果指定了时间范围，筛选接近的列车
                if time_sec is not None:
                    arr_sec = _time_str_to_seconds(s["current_arrival"])
                    dep_sec = _time_str_to_seconds(s["current_departure"])
                    # 在该时刻前后 2 小时内
                    if not (arr_sec - 7200 <= time_sec <= dep_sec + 7200):
                        continue
                result.append({
                    "train_id": tid,
                    **s,
                })
                break  # 每列车在每个站只出现一次

        # 按当前到达时间排序
        result.sort(key=lambda x: _time_str_to_seconds(x["current_arrival"]))
        return result

    # ── 存储接口 ──────────────────────────────────────────────────────────

    def save_current_diagram(
        self,
        state: ScheduleState,
        base_dir: Optional[str] = None,
        date_str: str = "",
    ) -> str:
        """
        将当前运行图、状态和调度命令按日期时间分类存储。

        目录结构（对齐铁路 CTC 系统）:
          data/adjusted_diagrams/2026/06/02/
            ├── 00_baseline.json           # 原始基本运行图
            ├── 01_1000_stage1.json        # 第一次调整（10:00）
            ├── 02_1400_stage2.json        # 第二次调整（14:00）
            └── daily_summary.json         # 日终汇总

        Args:
            state: 当前运行状态
            base_dir: 存储根目录，默认 data/adjusted_diagrams/
            date_str: 日期字符串 YYYY-MM-DD，默认从 frozen_before_sec 推算

        Returns:
            保存的文件路径
        """
        from pathlib import Path
        from datetime import datetime, timedelta

        if base_dir is None:
            base_dir = str(_DIAGRAM_ROOT)

        if not date_str:
            # 从当前日期推算（也可以从 state 中明确获取）
            now = datetime.now()
            date_str = now.strftime("%Y-%m-%d")

        stage_dir = _date_directory(base_dir, date_str)
        stage_dir.mkdir(parents=True, exist_ok=True)

        # 生成文件名
        time_str = _sec_to_time_str(state.frozen_before_sec).replace(":", "")
        from uuid import uuid4
        filename = f"{state.stage:02d}_{time_str}_stage{state.stage}_{uuid4().hex[:8]}.json"
        filepath = stage_dir / filename

        # 构建完整存档
        full_timetable = self.get_current_timetable(state)
        archive = {
            "date": date_str,
            "state": state.to_dict(),
            "stage": state.stage,
            "frozen_before": _sec_to_time_str(state.frozen_before_sec),
            "frozen_before_sec": state.frozen_before_sec,
            "solver_used": state.last_solver_used,
            "total_delay_min": state.last_total_delay_min,
            "max_delay_min": state.last_max_delay_min,
            "dispatch_orders": [
                {
                    "order_id": o.order_id,
                    "order_type": o.order_type.value,
                    "issued_at": _sec_to_time_str(o.issued_at_sec),
                    "affected_trains": o.affected_train_ids,
                    "delay_minutes": o.delay_minutes,
                }
                for o in state.dispatch_orders
            ],
            "full_timetable": full_timetable,
            # 保留稀疏数据用于后续状态恢复
            "accumulated_delays": state.accumulated_delays,
            "passed_stations": state.passed_stations,
        }

        _write_json_atomic(filepath, archive)

        logger.info(f"[存储] 运行图已保存: {filepath} ({len(full_timetable)} 列车)")

        # 如果 baseline 不存在，自动保存（无条件，不依赖 stage）
        baseline_path = stage_dir / "00_baseline.json"
        if not baseline_path.exists():
            baseline = {
                "date": date_str,
                "description": "京广高铁基本运行图（原始时刻表）",
                "full_timetable": ScheduleState().reconstruct_full_timetable(self._original_trains),
            }
            _write_json_atomic(baseline_path, baseline)
            logger.info(f"[存储] 基本图已保存: {baseline_path}")

        return str(filepath)

    def save_daily_summary(self, state: ScheduleState, base_dir: Optional[str] = None, date_str: str = "") -> str:
        """
        保存日终汇总——对应调度所的"运转日志"。

        包含全天调度命令序列、各阶段延误变化、恢复情况。
        """
        from pathlib import Path
        from datetime import datetime

        if base_dir is None:
            base_dir = str(_DIAGRAM_ROOT)
        if not date_str:
            date_str = datetime.now().strftime("%Y-%m-%d")

        stage_dir = _date_directory(base_dir, date_str)
        stage_dir.mkdir(parents=True, exist_ok=True)

        summary = {
            "date": date_str,
            "total_incidents": len(state.dispatch_orders),
            "final_stage": state.stage,
            "final_total_delay_min": state.last_total_delay_min,
            "final_max_delay_min": state.last_max_delay_min,
            "dispatch_orders": [
                {
                    "order_id": o.order_id,
                    "order_type": o.order_type.value,
                    "issued_at": _sec_to_time_str(o.issued_at_sec),
                    "affected_trains": o.affected_train_ids,
                    "delay_minutes": o.delay_minutes,
                    "solver_used": o.solver_used,
                    "total_delay_after_min": o.total_delay_after_min,
                }
                for o in state.dispatch_orders
            ],
            "recovery_info": self.get_recovery_info(state),
        }

        filepath = stage_dir / "daily_summary.json"
        _write_json_atomic(filepath, summary)

        logger.info(f"[存储] 日终汇总已保存: {filepath}")
        return str(filepath)

    # ── 重置接口 ──────────────────────────────────────────────────────────

    def reset_to_original(self) -> ScheduleState:
        """
        重置到初始基本运行图——对应测试阶段的"回到初始状态"按钮。

        清除所有累积延误、调度命令、冻结视界，回到运营开始前的状态。

        用途:
          - 调试: 测试完一个场景后快速回到初始状态
          - 培训: 调度员模拟训练中"重新开始"
          - 每日切换: 跨天后切换到新的基本运行图

        Returns:
            全新的初始 ScheduleState（stage=0, 无延误, 无命令）
        """
        logger.info("[重置] 已回到初始基本运行图 — 所有延误和调度命令已清除")
        return ScheduleState(
            frozen_before_sec=0,
            accumulated_delays={},
            passed_stations={},
            dispatch_orders=[],
            stage=0,
            last_total_delay_min=0.0,
            last_max_delay_min=0.0,
            last_solver_used="",
            last_optimized_schedule=None,
        )
