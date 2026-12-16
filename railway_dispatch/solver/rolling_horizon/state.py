# -*- coding: utf-8 -*-
"""
滚动时域调度器 · 数据模型
==========================
DispatchOrderType / DispatchOrder / ScheduleState（状态传递对象）。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from enum import Enum
import copy

from ._core import _time_str_to_seconds, _sec_to_time_str

# ═══════════════════════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════════════════════

class DispatchOrderType(str, Enum):
    """项目事件类型；不替代运营方调度命令分类制度。"""
    TEMPORARY_SPEED_LIMIT = "临时限速"
    SUDDEN_FAILURE = "突发故障"
    SECTION_BLOCKADE = "区间封锁"
    WEATHER_RESTRICTION = "恶劣天气"
    EQUIPMENT_MAINTENANCE = "设备检修"
    RESCUE_OPERATION = "救援组织"
    OTHER = "其他"


@dataclass
class DispatchOrder:
    """
    项目事件处理记录，保存输入范围、时刻及求解结果摘要。
    当前没有连接CTC命令下达或现场执行接口。
    """
    order_id: str                                    # 调度命令编号
    order_type: DispatchOrderType                    # 命令类型
    issued_at_sec: int                               # 下达时刻（秒，从零点算）
    affected_station_codes: List[str] = field(default_factory=list)  # 受影响车站
    affected_section_ids: List[str] = field(default_factory=list)    # 受影响区间
    affected_train_ids: List[str] = field(default_factory=list)      # 受影响车次
    delay_minutes: float = 0.0                        # 初始延误时间（分钟），保留秒转分钟小数
    detail_params: Dict[str, Any] = field(default_factory=dict)      # 详细参数

    # 处置结果（求解后填入）
    resolved_at_sec: Optional[int] = None             # 现场完成时刻；基础模式没有此观测
    processing_duration_seconds: Optional[float] = None  # 本次程序处理耗时，非服务日时刻
    solver_used: Optional[str] = None                 # 使用的求解器
    total_delay_after_min: Optional[float] = None     # 处置后总延误


@dataclass
class ScheduleState:
    """
    运行状态 — 滚动时域调度的"状态传递"对象

    原始图由调度器持有。成功阶段保存完整到发快照；稀疏出发延误
    用于摘要，不用于替代快照中的到达时刻。已通过标记由方案时刻推导，
    不是现场列车位置观测。
    """
    # 冻结视界：此时刻之前的事件不可修改
    frozen_before_sec: int = 0

    # 累积延误（稀疏存储）: train_id → {station_code: delay_seconds}
    # 仅存储有延误的列车和站点，空值表示无延误
    accumulated_delays: Dict[str, Dict[str, int]] = field(default_factory=dict)

    # 已通过车站: train_id → [station_code, ...]（按通过顺序排列）
    passed_stations: Dict[str, List[str]] = field(default_factory=dict)

    # 已执行的调度命令列表（按时间排序）
    dispatch_orders: List[DispatchOrder] = field(default_factory=list)

    # 阶段号：第几次调整（初始为 0，每处理一次事故 +1）
    stage: int = 0

    # 上一次求解结果摘要（用于追踪恢复进度）
    last_total_delay_min: float = 0.0
    last_max_delay_min: float = 0.0
    last_solver_used: str = ""

    # 最近一次求解的完整优化时刻表（用于重建当前运行图）
    # 格式: {train_id: [{station_code, arrival_time, departure_time, ...}, ...]}
    last_optimized_schedule: Optional[Dict] = None

    def get_accumulated_delay_at_station(self, train_id: str, station_code: str) -> int:
        """查询某列车在某站的累积延误（秒）"""
        if train_id not in self.accumulated_delays:
            return 0
        return self.accumulated_delays[train_id].get(station_code, 0)

    def is_station_passed(self, train_id: str, station_code: str) -> bool:
        """检查某列车是否已通过某站"""
        if train_id not in self.passed_stations:
            return False
        return station_code in self.passed_stations[train_id]

    def to_dict(self) -> Dict:
        """序列化为字典"""
        return {
            "frozen_before_sec": self.frozen_before_sec,
            "accumulated_delays": copy.deepcopy(self.accumulated_delays),
            "passed_stations": copy.deepcopy(self.passed_stations),
            "dispatch_orders": [
                {
                    "order_id": o.order_id,
                    "order_type": o.order_type.value,
                    "issued_at_sec": o.issued_at_sec,
                    "affected_train_ids": list(o.affected_train_ids),
                    "affected_station_codes": list(o.affected_station_codes),
                    "affected_section_ids": list(o.affected_section_ids),
                    "detail_params": copy.deepcopy(o.detail_params),
                    "resolved_at_sec": o.resolved_at_sec,
                    "processing_duration_seconds": o.processing_duration_seconds,
                    "delay_minutes": o.delay_minutes,
                    "solver_used": o.solver_used,
                    "total_delay_after_min": o.total_delay_after_min,
                }
                for o in self.dispatch_orders
            ],
            "stage": self.stage,
            "last_total_delay_min": self.last_total_delay_min,
            "last_max_delay_min": self.last_max_delay_min,
            "last_solver_used": self.last_solver_used,
            "last_optimized_schedule": copy.deepcopy(self.last_optimized_schedule),
            "_has_optimized_schedule": self.last_optimized_schedule is not None,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "ScheduleState":
        """从字典反序列化"""
        if not isinstance(data, dict):
            raise ValueError('运行状态必须是字典')
        snapshot = data.get('last_optimized_schedule')
        if snapshot is not None and not isinstance(snapshot, dict):
            raise ValueError('优化运行图必须是字典')
        if data.get('_has_optimized_schedule') and not snapshot:
            raise ValueError('存档声明存在优化运行图，但缺少完整快照，不能精确恢复')
        orders = []
        for o in data.get("dispatch_orders", []):
            try:
                ot = DispatchOrderType(o["order_type"])
            except (ValueError, KeyError):
                ot = DispatchOrderType.OTHER
            od = DispatchOrder(
                order_id=o.get("order_id", ""),
                order_type=ot,
                issued_at_sec=o.get("issued_at_sec", 0),
                affected_train_ids=list(o.get("affected_train_ids", [])),
                affected_station_codes=list(o.get("affected_station_codes", [])),
                affected_section_ids=list(o.get("affected_section_ids", [])),
                detail_params=copy.deepcopy(o.get("detail_params", {})),
                resolved_at_sec=o.get("resolved_at_sec"),
                processing_duration_seconds=o.get("processing_duration_seconds"),
                delay_minutes=o.get("delay_minutes", 0),
                solver_used=o.get("solver_used"),
                total_delay_after_min=o.get("total_delay_after_min"),
            )
            orders.append(od)

        return cls(
            frozen_before_sec=data.get("frozen_before_sec", 0),
            accumulated_delays=copy.deepcopy(data.get("accumulated_delays", {})),
            passed_stations=copy.deepcopy(data.get("passed_stations", {})),
            dispatch_orders=orders,
            stage=data.get("stage", 0),
            last_total_delay_min=data.get("last_total_delay_min", 0.0),
            last_max_delay_min=data.get("last_max_delay_min", 0.0),
            last_solver_used=data.get("last_solver_used", ""),
            last_optimized_schedule=copy.deepcopy(data.get("last_optimized_schedule")),
        )

    def summary(self) -> str:
        """人类可读的状态摘要"""
        lines = [
            f"=== 运行状态 (第{self.stage}阶段) ===",
            f"冻结时刻: {_sec_to_time_str(self.frozen_before_sec)}",
            f"已执行调度命令: {len(self.dispatch_orders)} 条",
            f"累积总延误: {self.last_total_delay_min:.1f} min",
            f"累积最大延误: {self.last_max_delay_min:.1f} min",
            f"上次求解器: {self.last_solver_used}",
        ]
        # 列出有延误的列车（最多5列）
        delayed_trains = [tid for tid, ds in self.accumulated_delays.items() if ds]
        if delayed_trains:
            lines.append(f"当前有延误的列车 ({len(delayed_trains)} 列):")
            for tid in delayed_trains[:5]:
                lines.append(f"  - {tid}")
            if len(delayed_trains) > 5:
                lines.append(f"  ... 等 {len(delayed_trains)} 列")
        return "\n".join(lines)

    def reconstruct_full_timetable(
        self,
        original_trains: List[Any],
        last_optimized_schedule: Optional[Dict] = None,
    ) -> Dict[str, List[Dict]]:
        """
        重建完整的当前运行图（= 基本图 + 累积延误 + 优化调整）。

        这是用户查询的"真相来源"。无论是调度员查询"G1563 几点到 AYD？"
        还是 LLM Agent 推送延误信息，都应基于此方法返回的时刻表。

        有完整快照时直接读取其到发时刻。没有快照时，按稀疏出发延误
        同步平移原始到发；该兼容路径不能恢复独立到发调整。

        Args:
            original_trains: 原始列车列表（Pydantic Train 或 dict）
            last_optimized_schedule: 最近一次求解的优化结果

        Returns:
            {train_id: [{station_code, arrival_time, departure_time, delay_minutes}, ...]}
        """
        if last_optimized_schedule is None:
            last_optimized_schedule = self.last_optimized_schedule
        if last_optimized_schedule is not None and not isinstance(last_optimized_schedule, dict):
            raise ValueError('优化运行图必须是字典')
        full_timetable = {}

        for train in original_trains:
            tid = train.train_id if hasattr(train, 'train_id') else train.get('train_id', '')
            stops = []
            if hasattr(train, 'schedule') and hasattr(train.schedule, 'stops'):
                stops = train.schedule.stops
            elif isinstance(train, dict):
                stops = train.get("schedule", {}).get("stops", [])

            # Explicit read overlays may be partial. Match the first occurrence
            # as before, without rescanning a train's schedule for every stop.
            adjusted = {}
            if last_optimized_schedule and tid in last_optimized_schedule:
                for row in last_optimized_schedule[tid]:
                    adjusted.setdefault(row.get("station_code"), row)
            passed = set(self.passed_stations.get(tid, ()))
            train_stops = []
            for stop in stops:
                if hasattr(stop, 'station_code'):
                    sc = stop.station_code
                    orig_arr = getattr(stop, 'arrival_time', '00:00:00')
                    orig_dep = getattr(stop, 'departure_time', '00:00:00')
                    station_name = getattr(stop, 'station_name', sc)
                else:
                    sc = stop.get("station_code", "")
                    orig_arr = stop.get("arrival_time", "00:00:00")
                    orig_dep = stop.get("departure_time", "00:00:00")
                    station_name = stop.get("station_name", sc)

                orig_arr_sec = _time_str_to_seconds(orig_arr)
                orig_dep_sec = _time_str_to_seconds(orig_dep)

                # 第二层：叠加累积延误
                accumulated = self.get_accumulated_delay_at_station(tid, sc)
                current_arr_sec = max(orig_arr_sec, orig_arr_sec + accumulated)
                current_dep_sec = max(orig_dep_sec, orig_dep_sec + accumulated, current_arr_sec)

                # 第三层：叠加优化结果（如果有更精确的数据）
                if sc in adjusted:
                    current_arr_sec = _time_str_to_seconds(adjusted[sc]['arrival_time'])
                    current_dep_sec = _time_str_to_seconds(adjusted[sc]['departure_time'])

                # 计算延误分钟数
                delay_sec = max(0, current_arr_sec - orig_arr_sec)
                delay_min = round(delay_sec / 60, 1)

                train_stops.append({
                    "station_code": sc,
                    "station_name": station_name,
                    "original_arrival": orig_arr,
                    "original_departure": orig_dep,
                    "current_arrival": _sec_to_time_str(current_arr_sec),
                    "current_departure": _sec_to_time_str(current_dep_sec),
                    "delay_minutes": delay_min,
                    "arrival_delay_minutes": delay_min,
                    "departure_delay_minutes": round(max(0, current_dep_sec - orig_dep_sec) / 60, 1),
                    "arrival_delay_seconds": delay_sec,
                    "departure_delay_seconds": max(0, current_dep_sec - orig_dep_sec),
                    "is_passed": sc in passed,
                })

            full_timetable[tid] = train_stops

        return full_timetable
