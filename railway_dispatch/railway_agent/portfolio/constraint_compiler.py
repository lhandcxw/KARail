# -*- coding: utf-8 -*-
"""
Portfolio v2 — 约束编译器（产品单源）
=====================================
实验 `experiments/tii_experiments/portfolio_expansion_v2/src/constraint_compiler.py`
的产品化镜像：逻辑逐行不变，仅移除 sys.path hack，改为产品 models 绝对导入。
将 compiled_delay_injection dict ↔ DelayInjection Pydantic 转换。
"""
from typing import Dict, Any

from models.data_models import (
    DelayInjection, InjectedDelay, DelayLocation, ScenarioType,
)


def _normalize_scenario_type(type_str: str) -> ScenarioType:
    """将字符串映射为 ScenarioType 枚举"""
    mapping = {
        "temporary_speed_limit": ScenarioType.TEMPORARY_SPEED_LIMIT,
        "sudden_failure": ScenarioType.SUDDEN_FAILURE,
        "section_interrupt": ScenarioType.SECTION_INTERRUPT,
    }
    if type_str in mapping:
        return mapping[type_str]
    raise ValueError(f"未知 scenario_type: '{type_str}'")


def compile_to_delay_injection(compiled: Dict[str, Any]) -> DelayInjection:
    """将 compiled_delay_injection dict 转换为 DelayInjection Pydantic 对象"""
    scenario_type = _normalize_scenario_type(compiled["scenario_type"])

    injected_delays = []
    for inj in compiled.get("injected_delays", []):
        loc_data = inj.get("location", {})
        location = DelayLocation(
            location_type=loc_data.get("location_type", "station"),
            station_code=loc_data.get("station_code"),
            section_id=loc_data.get("section_id"),
            position=loc_data.get("position"),
        )
        injected_delays.append(InjectedDelay(
            train_id=inj["train_id"],
            location=location,
            initial_delay_seconds=inj["initial_delay_seconds"],
            timestamp=inj.get("timestamp", ""),
        ))

    return DelayInjection(
        scenario_type=scenario_type,
        scenario_id=compiled.get("scenario_id", ""),
        injected_delays=injected_delays,
        affected_trains=compiled.get("affected_trains", []),
        scenario_params=compiled.get("scenario_params", {}),
    )


def serialize_delay_injection(di: DelayInjection) -> Dict[str, Any]:
    """将 DelayInjection 序列化回 dict（用于指纹计算和存储）"""
    return {
        "scenario_type": di.scenario_type.value,
        "scenario_id": di.scenario_id,
        "injected_delays": [
            {
                "train_id": inj.train_id,
                "location": {
                    "location_type": inj.location.location_type,
                    "station_code": inj.location.station_code,
                    "section_id": inj.location.section_id,
                    "position": inj.location.position,
                },
                "initial_delay_seconds": inj.initial_delay_seconds,
                "timestamp": inj.timestamp,
            }
            for inj in di.injected_delays
        ],
        "affected_trains": di.affected_trains,
        "scenario_params": di.scenario_params,
    }


def validate_roundtrip(compiled: Dict[str, Any]) -> bool:
    """验证编译后的 DelayInjection 可序列化往返"""
    try:
        di = compile_to_delay_injection(compiled)
        serialized = serialize_delay_injection(di)
        # 重新编译，验证一致性
        di2 = compile_to_delay_injection(serialized)
        serialized2 = serialize_delay_injection(di2)

        # 比较关键字段
        if serialized["scenario_type"] != serialized2["scenario_type"]:
            return False
        if len(serialized["injected_delays"]) != len(serialized2["injected_delays"]):
            return False
        for a, b in zip(serialized["injected_delays"], serialized2["injected_delays"]):
            if a["train_id"] != b["train_id"]:
                return False
            if a["initial_delay_seconds"] != b["initial_delay_seconds"]:
                return False
        return True
    except Exception:
        return False
