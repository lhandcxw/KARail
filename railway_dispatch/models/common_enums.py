# -*- coding: utf-8 -*-
"""
统一枚举定义
集中管理所有跨模块共享的枚举类型，避免循环导入
"""

from enum import Enum


class PolicyDecisionType(str, Enum):
    """策略引擎决策类型"""
    ACCEPT = "accept"
    FALLBACK = "fallback"
    RERUN = "rerun"


class RequestSourceType(str, Enum):
    """请求来源类型"""
    NATURAL_LANGUAGE = "natural_language"
    FORM = "form"
    API = "api"


class SceneTypeCode(str, Enum):
    """场景类型编码"""
    TEMPORARY_SPEED_LIMIT = "temporary_speed_limit"
    SUDDEN_FAILURE = "sudden_failure"
    SECTION_INTERRUPT = "section_interrupt"
    UNKNOWN = "unknown"


class FaultTypeCode(str, Enum):
    """故障类型编码"""
    WIND = "wind"
    RAINSTORM = "rainstorm"
    SNOW = "snow"
    EQUIPMENT_FAILURE = "equipment_failure"
    SIGNAL_FAILURE = "signal_failure"
    POWER_FAILURE = "power_failure"
    OBSTACLE = "obstacle"
    CONSTRUCTION = "construction"
    FIRE = "fire"
    EARTHQUAKE = "earthquake"
    VEHICLE_BREAKDOWN = "vehicle_breakdown"
    SPEED_LIMIT = "speed_limit"
    UNKNOWN = "unknown"


# 故障代码 → 中文标签映射
_fault_code_map = {
    "wind": "大风",
    "rainstorm": "暴雨",
    "snow": "冰雪",
    "equipment_failure": "设备故障",
    "signal_failure": "信号故障",
    "power_failure": "接触网故障",
    "obstacle": "异物侵限",
    "construction": "施工",
    "fire": "火灾",
    "earthquake": "地震",
    "vehicle_breakdown": "动车组故障",
    "speed_limit": "临时限速",
    "unknown": "未知",
}

# 场景代码 → 中文标签映射
_scene_code_map = {
    "temporary_speed_limit": "临时限速",
    "sudden_failure": "突发故障",
    "section_interrupt": "区间封锁",
    "unknown": "未知",
}


def fault_code_to_label(code: str) -> str:
    """故障类型编码 → 中文标签"""
    if isinstance(code, FaultTypeCode):
        code = code.value
    return _fault_code_map.get(code, code)


def scene_code_to_label(code: str) -> str:
    """场景类型编码 → 中文标签"""
    if isinstance(code, SceneTypeCode):
        code = code.value
    return _scene_code_map.get(code, code)
