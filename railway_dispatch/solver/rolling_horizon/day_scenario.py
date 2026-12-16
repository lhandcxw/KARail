# -*- coding: utf-8 -*-
"""
滚动时域调度器 · 日场景（多事故链式场景）系统
==============================================
DayScenarioEvent / DayScenario / DayScenarioRunner 与京广高铁日场景工厂。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

from ._core import _sec_to_time_str, logger
from .scheduler import RollingHorizonScheduler

# ═══════════════════════════════════════════════════════════════════════════
# 日场景（多事故链式场景）系统
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class DayScenarioEvent:
    """
    日场景中的单个事件——对应真实调度中的一次事故报告。

    例如: "10:00, G1563次在BDD站车载故障, 预计晚点15分钟"
    """
    time_sec: int                                    # 发生时刻（秒，从零点算）
    event_type: str                                  # 事件类型: "临时限速" / "突发故障" / "区间封锁"
    station_code: str                                # 发生车站
    train_ids: List[str] = field(default_factory=list)  # 受影响列车
    delay_seconds: int = 0                           # 初始延误（秒）
    description: str = ""                            # 事件描述
    extra_params: Dict[str, Any] = field(default_factory=dict)  # 额外参数


@dataclass
class DayScenario:
    """
    日场景 — 一天内多个事件的序贯组合。

    对应真实调度中的"一天": 从首班车到末班车，可能发生多个事故，
    调度员需要逐一处置，每个处置都基于前一个处置后的状态。
    """
    day_id: str                                      # 日场景标识
    date: str = ""                                   # 日期 (YYYY-MM-DD)
    description: str = ""                            # 场景描述
    events: List[DayScenarioEvent] = field(default_factory=list)  # 按时间排序的事件列表

    # 运行结果（求解后填入）
    stage_results: List[Dict[str, Any]] = field(default_factory=list)
    final_state: Optional[Dict] = None               # 最终状态（序列化后）
    total_run_time_s: float = 0.0

    def to_dict(self) -> Dict:
        """序列化"""
        return {
            "day_id": self.day_id,
            "date": self.date,
            "description": self.description,
            "events": [
                {
                    "time_sec": e.time_sec,
                    "time_str": _sec_to_time_str(e.time_sec),
                    "event_type": e.event_type,
                    "station_code": e.station_code,
                    "train_ids": e.train_ids,
                    "delay_seconds": e.delay_seconds,
                    "description": e.description,
                    "extra_params": e.extra_params,
                }
                for e in self.events
            ],
            "stage_results": self.stage_results,
            "final_state": self.final_state,
            "total_run_time_s": self.total_run_time_s,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "DayScenario":
        """反序列化"""
        events = []
        for e in data.get("events", []):
            events.append(DayScenarioEvent(
                time_sec=e.get("time_sec", 0),
                event_type=e.get("event_type", "临时限速"),
                station_code=e.get("station_code", ""),
                train_ids=e.get("train_ids", []),
                delay_seconds=e.get("delay_seconds", 0),
                description=e.get("description", ""),
                extra_params=e.get("extra_params", {}),
            ))
        return cls(
            day_id=data.get("day_id", ""),
            date=data.get("date", ""),
            description=data.get("description", ""),
            events=events,
            stage_results=data.get("stage_results", []),
            final_state=data.get("final_state"),
            total_run_time_s=data.get("total_run_time_s", 0.0),
        )


class DayScenarioRunner:
    """
    日场景运行器 — 使用滚动时域编排器执行一天内的所有事件。

    这是 Portfolio 系统的新维度: 不只看"单个事故", 还看"一天内的序贯决策"。

    用法:
      >>> runner = DayScenarioRunner(trains, stations, solver_name="mip")
      >>> scenario = runner.run(day_scenario)
      >>> print(scenario.stage_results)
    """

    def __init__(
        self,
        trains: List[Any],
        stations: List[Any],
        solver_name: str = "mip",
        **solver_kwargs,
    ):
        self.trains = trains
        self.stations = stations
        self.solver_name = solver_name
        self.solver_kwargs = solver_kwargs

    def run(
        self,
        scenario: DayScenario,
        verbose: bool = True,
    ) -> DayScenario:
        """
        运行日场景中的所有事件。

        每个事件:
          1. 创建 DelayInjection
          2. 调用 RollingHorizonScheduler.handle_disruption()
          3. 记录阶段结果
          4. 将状态传递给下一个事件

        Args:
            scenario: 要运行的日场景
            verbose: 是否打印进度

        Returns:
            更新后的 DayScenario（含结果）
        """
        import time as time_module

        rhs = RollingHorizonScheduler(
            self.trains, self.stations,
            inner_solver=self.solver_name,
            **self.solver_kwargs,
        )

        state = None
        scenario.stage_results = []
        total_start = time_module.time()

        for i, event in enumerate(scenario.events):
            if verbose:
                print(f"  [{i+1}/{len(scenario.events)}] {_sec_to_time_str(event.time_sec)} "
                      f"{event.event_type} @ {event.station_code} "
                      f"({', '.join(event.train_ids[:3])}{'...' if len(event.train_ids) > 3 else ''})")

            # 构建 DelayInjection
            disruption = self._event_to_disruption(event, i)

            # 运行滚动时域
            try:
                state, result = rhs.handle_disruption(
                    disruption,
                    current_state=state,
                    current_time_sec=event.time_sec,
                    objective="min_total_delay",
                )
            except Exception as e:
                logger.error(f"事件 {i+1} 处理失败: {e}")
                scenario.stage_results.append({
                    "stage": i + 1,
                    "event_time": _sec_to_time_str(event.time_sec),
                    "success": False,
                    "error": str(e),
                })
                continue

            # 记录阶段结果
            stage_result = {
                "stage": i + 1,
                "event_time": _sec_to_time_str(event.time_sec),
                "event_type": event.event_type,
                "success": result.success,
                "total_delay_min": (
                    result.metrics.total_delay_seconds / 60
                    if result.success and hasattr(result, 'metrics') and result.metrics
                    else 0
                ),
                "max_delay_min": (
                    result.metrics.max_delay_seconds / 60
                    if result.success and hasattr(result, 'metrics') and result.metrics
                    else 0
                ),
                "affected_trains": (
                    result.metrics.affected_trains_count
                    if result.success and hasattr(result, 'metrics') and result.metrics
                    else 0
                ),
                "solve_time_s": result.metadata.get("solve_time", 0) if hasattr(result, 'metadata') and result.metadata else 0,
            }
            scenario.stage_results.append(stage_result)

            if verbose and result.success:
                td = stage_result["total_delay_min"]
                md = stage_result["max_delay_min"]
                print(f"      总延误: {td:.1f}min | 最大: {md:.1f}min")

        scenario.total_run_time_s = time_module.time() - total_start

        # 序列化最终状态
        if state is not None:
            scenario.final_state = state.to_dict()

        if verbose:
            print(f"  总计: {len(scenario.events)} 事件, "
                  f"耗时: {scenario.total_run_time_s:.1f}s")

        return scenario

    def _event_to_disruption(
        self, event: DayScenarioEvent, stage: int
    ) -> "DelayInjection":
        """将 DayScenarioEvent 转为 DelayInjection"""
        from models.data_models import (
            DelayInjection, InjectedDelay, DelayLocation, ScenarioType
        )

        type_map = {
            "临时限速": ScenarioType.TEMPORARY_SPEED_LIMIT,
            "突发故障": ScenarioType.SUDDEN_FAILURE,
            "区间封锁": ScenarioType.SECTION_INTERRUPT,
        }
        scenario_type = type_map.get(event.event_type, ScenarioType.TEMPORARY_SPEED_LIMIT)

        injected = [
            InjectedDelay(
                train_id=tid,
                location=DelayLocation(
                    location_type="station",
                    station_code=event.station_code,
                ),
                initial_delay_seconds=event.delay_seconds,
                timestamp=_sec_to_time_str(event.time_sec),
            )
            for tid in event.train_ids
        ]

        return DelayInjection(
            scenario_type=scenario_type,
            scenario_id=f"{event.event_type}_{stage}",
            injected_delays=injected,
            affected_trains=list(event.train_ids),
            scenario_params=event.extra_params,
        )


# ═══════════════════════════════════════════════════════════════════════════
# 京广高铁日场景工厂（真实调度场景）
# ═══════════════════════════════════════════════════════════════════════════

def create_beijing_guangzhou_day_scenarios(
    trains: List[Any],
    stations: List[Any],
) -> List[DayScenario]:
    """
    创建京广高铁代表性日场景。

    基于真实调度经验设计，覆盖:
      - 单事故简单日（仅 1 个事件）
      - 双事故序贯日（2 个事件，前后相关）
      - 高峰三事故日（3 个事件，压力测试）
      - 多类型混合日（临时限速 + 突发故障 + 恶劣天气）
    """
    # 获取所有列车 ID 和车站代码
    all_train_ids = [
        t.train_id if hasattr(t, 'train_id') else t.get('train_id', '')
        for t in trains
    ]

    station_codes_set = set()
    for s in stations:
        if hasattr(s, 'station_code'):
            station_codes_set.add(s.station_code)

    def find_trains_at_station(sta: str, n: int = 2) -> List[str]:
        """找到经过指定车站的列车"""
        result = []
        for t in trains:
            tid = t.train_id if hasattr(t, 'train_id') else t.get('train_id', '')
            stops = t.schedule.stops if hasattr(t, 'schedule') else []
            scs = [s.station_code if hasattr(s, 'station_code') else s.get('station_code', '') for s in stops]
            if sta in scs:
                result.append(tid)
                if len(result) >= n:
                    break
        return result

    scenarios = []

    # ── D001: 轻延误日（高峰时段单事故）──
    trains_at_sjp = find_trains_at_station("SJP", 3)
    scenarios.append(DayScenario(
        day_id="D001_light",
        date="2026-06-02",
        description="轻延误日：早高峰 SJP 单列车晚点 5 分钟",
        events=[
            DayScenarioEvent(
                time_sec=8 * 3600,  # 08:00
                event_type="突发故障",
                station_code="SJP",
                train_ids=trains_at_sjp[:1],
                delay_seconds=300,
                description="早高峰 G 字头在 SJP 出站晚点 5 分钟",
            ),
        ],
    ))

    # ── D002: 中等延误日（双事故——上午 + 下午）──
    trains_at_bdd = find_trains_at_station("BDD", 2)
    trains_at_gyx = find_trains_at_station("GYX", 2)
    scenarios.append(DayScenario(
        day_id="D002_medium",
        date="2026-06-02",
        description="中等延误日：上午 BDD 限速 → 下午 GYX 故障",
        events=[
            DayScenarioEvent(
                time_sec=10 * 3600,  # 10:00
                event_type="临时限速",
                station_code="BDD",
                train_ids=trains_at_bdd[:1],
                delay_seconds=600,
                description="BDD 站区域临时限速, 影响 1 列车晚点 10 分钟",
            ),
            DayScenarioEvent(
                time_sec=15 * 3600,  # 15:00
                event_type="突发故障",
                station_code="GYX",
                train_ids=trains_at_gyx[:2],
                delay_seconds=1800,
                description="GYX 站设备故障, 影响 2 列车各晚点 30 分钟",
            ),
        ],
    ))

    # ── D003: 重度延误日（三事故——典型暴雨天）──
    trains_at_xsd = find_trains_at_station("XSD", 1)
    trains_at_dzd = find_trains_at_station("DZD", 2)
    trains_at_xtd = find_trains_at_station("XTD", 2)
    scenarios.append(DayScenario(
        day_id="D003_heavy",
        date="2026-06-02",
        description="重度延误日：暴雨天 — 上午限速 → 午后故障 → 傍晚限速",
        events=[
            DayScenarioEvent(
                time_sec=9 * 3600,   # 09:00
                event_type="临时限速",
                station_code="XSD",
                train_ids=trains_at_xsd[:1],
                delay_seconds=900,   # 15min
                description="XSD 区域因暴雨临时限速",
            ),
            DayScenarioEvent(
                time_sec=13 * 3600,  # 13:00
                event_type="突发故障",
                station_code="DZD",
                train_ids=trains_at_dzd[:1],
                delay_seconds=2700,  # 45min
                description="DZD 站设备故障, 大面积晚点",
            ),
            DayScenarioEvent(
                time_sec=18 * 3600,  # 18:00
                event_type="临时限速",
                station_code="XTD",
                train_ids=trains_at_xtd[:2],
                delay_seconds=600,   # 10min
                description="XTD 区域晚高峰限速",
            ),
        ],
    ))

    # ── D004: 零事件日（基准日）──
    scenarios.append(DayScenario(
        day_id="D004_baseline",
        date="2026-06-02",
        description="基准日：无事故，正常运行",
        events=[
            DayScenarioEvent(
                time_sec=12 * 3600,  # 12:00
                event_type="临时限速",
                station_code="SJP",
                train_ids=find_trains_at_station("SJP", 1)[:1],
                delay_seconds=0,
                description="零延误基准",
            ),
        ],
    ))

    return scenarios
