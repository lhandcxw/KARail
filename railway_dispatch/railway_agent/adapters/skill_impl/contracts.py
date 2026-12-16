# -*- coding: utf-8 -*-
"""技能层框架契约（第二十四迭代自 adapters/skills.py 拆出，行为零变）

DispatchSkillOutput 数据模型与 BaseDispatchSkill 抽象基类。
只依赖 stdlib 与 scheduler_comparison 的类型名，不反向依赖任何技能实现。"""
from typing import Dict, List, Any
from dataclasses import dataclass, field
import logging

from scheduler_comparison.scheduler_interface import DelayInjection

logger = logging.getLogger("railway_agent.adapters.skills")


# ============================================
# 数据模型（外部模块依赖，保持不变）
# ============================================

@dataclass
class DispatchSkillOutput:
    """调度Skill输出结果"""
    optimized_schedule: Dict[str, List[Dict]]
    delay_statistics: Dict[str, Any]
    computation_time: float
    success: bool
    message: str = ""
    skill_name: str = ""
    solver_metadata: Dict[str, Any] = field(default_factory=dict)


# ============================================
# 基础技能类
# ============================================

class BaseDispatchSkill:
    """铁路调度Skill基类"""

    name: str = "base_dispatch_skill"

    def __init__(self, trains=None, stations=None):
        self.trains = trains
        self.stations = stations

    def _missing_accident_card(self) -> DispatchSkillOutput:
        """缺 accident_card 上下文的统一返回（第二十五迭代 D-2 单源化）。"""
        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics={},
            computation_time=0.0, success=False,
            message="缺少 accident_card 上下文", skill_name=self.name
        )

    def _build_delay_injection(self, delay_injection: Dict[str, Any]) -> DelayInjection:
        """
        构建 DelayInjection（使用 Scheduler 系统）
        从 delay_injection 字典转换为 DelayInjection 对象
        """
        from models.data_models import InjectedDelay, DelayLocation, delay_seconds_from_minutes

        injected_delays = []
        for delay in delay_injection.get("injected_delays", []):
            delay_location = DelayLocation(
                location_type=delay.get("location_type", "station"),
                station_code=delay.get("station_code"),
                section_id=delay.get("section_id"),
                position=delay.get("station_name", delay.get("station_code", ""))
            )
            seconds = (delay["initial_delay_seconds"] if "initial_delay_seconds" in delay
                       else delay_seconds_from_minutes(delay.get("delay_minutes", 0)))
            injected_delay = InjectedDelay(
                train_id=delay.get("train_id"),
                location=delay_location,
                initial_delay_seconds=seconds,
                timestamp=delay.get("timestamp", "2024-01-01 08:00:00")
            )
            injected_delays.append(injected_delay)

        return DelayInjection(
            scenario_type=delay_injection.get("scenario_type", "sudden_failure"),
            scenario_id=delay_injection.get("scenario_id", "default"),
            injected_delays=injected_delays,
            affected_trains=[d.get("train_id") for d in delay_injection.get("injected_delays", [])]
        )

