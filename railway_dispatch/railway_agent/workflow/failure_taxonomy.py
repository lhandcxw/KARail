# -*- coding: utf-8 -*-
"""
失败分类法与 ARDO 动作分流（单源）

L4 诊断与 engine 编排共用此模块，取代旧有的「reason 文本匹配 + 正则抠串」判据。
全部为纯函数/常量：无 IO、无 LLM、无配置读取，可被门独立直测。

责任边界：
  - 本模块只决定「怎么重规划」（动作分流）；
  - 「要不要重规划」仍唯一由 PolicyEngine 的 needs_rerun 裁决（F3 目标失配为受控例外，缺省关）。
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Iterable, Optional

# ── 规范词表（4 值闭集，与代码实际可达产出集一一对应）──
FAILURE_SOLVER_ERROR = "solver_error"
FAILURE_CONSTRAINT_VIOLATION = "constraint_violation"
FAILURE_MAX_DELAY = "max_delay"
FAILURE_QUALITY = "quality"
FAILURE_NONE = ""

FAILURE_TYPES = frozenset({
    FAILURE_SOLVER_ERROR,
    FAILURE_CONSTRAINT_VIOLATION,
    FAILURE_MAX_DELAY,
    FAILURE_QUALITY,
})

# 入站容错：历史词（prompt 曾教 timeout；代码曾产 quality_gate）
LEGACY_ALIASES = {
    "timeout": FAILURE_SOLVER_ERROR,
    "quality_gate": FAILURE_QUALITY,
}

# 「已是最保守解」判据所依据的求解器名（该态下降级为自由重规划）
FCFS_NAMES = frozenset({"fcfs", "fcfs_only"})


class ArdoAction(str, Enum):
    """ARDO 轮间动作（与实验侧 ACTION_* 同义）。"""
    NONE = "none"
    REPLAN = "replan"
    NEXT_SOLVER = "next_solver"
    TERMINAL_FCFS = "terminal_fcfs"


def normalize_failure_type(value: Any) -> str:
    """别名归一；非词表成员一律归零（FAILURE_NONE）。"""
    if not isinstance(value, str):
        return FAILURE_NONE
    v = LEGACY_ALIASES.get(value, value)
    return v if v in FAILURE_TYPES else FAILURE_NONE


def classify_failure(*, skill_success: bool = True, validation_valid: bool = True,
                     max_delay: Optional[float] = None, max_delay_threshold: Optional[float] = None,
                     feasibility_score: Optional[float] = None,
                     min_feasibility_score: Optional[float] = None) -> str:
    """结构化判据（不做 reason 文本匹配）。优先级：求解失败 > 约束违规 > 延误超阈 > 质量不达标。"""
    if not skill_success:
        return FAILURE_SOLVER_ERROR
    if not validation_valid:
        return FAILURE_CONSTRAINT_VIOLATION
    if max_delay_threshold and max_delay is not None and max_delay > max_delay_threshold:
        return FAILURE_MAX_DELAY
    if min_feasibility_score and feasibility_score is not None and feasibility_score < min_feasibility_score:
        return FAILURE_QUALITY
    return FAILURE_NONE


def extract_metric_evidence(*, failure_type: Any, max_delay: Optional[float] = None,
                            max_delay_threshold: Optional[float] = None,
                            feasibility_score: Optional[float] = None,
                            min_feasibility_score: Optional[float] = None) -> Dict[str, Any]:
    """直取失败指标实际值与阈值（取代正则抠串）。无证据返回空 dict。"""
    ft = normalize_failure_type(failure_type)
    if ft == FAILURE_MAX_DELAY and max_delay is not None and max_delay_threshold:
        return {"failed_metric": "max_delay",
                "actual_value": float(max_delay), "threshold": float(max_delay_threshold)}
    if ft == FAILURE_QUALITY and feasibility_score is not None and min_feasibility_score:
        return {"failed_metric": "feasibility_score",
                "actual_value": float(feasibility_score), "threshold": float(min_feasibility_score)}
    return {}


def objective_cost(metrics: Optional[Dict[str, Any]], objective: str = "") -> Optional[float]:
    """按目标函数取标量代价；缺值返回 None（不做 0 填充）。"""
    if not isinstance(metrics, dict):
        return None
    key = "max_delay_minutes" if objective == "min_max_delay" else "total_delay_minutes"
    v = metrics.get(key)
    if v is None:
        v = metrics.get("max_delay_minutes" if key == "total_delay_minutes" else "total_delay_minutes")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def detect_target_mismatch(selected_cost: Optional[float], executed_costs: Optional[Iterable[float]],
                           tau: float = 0.0) -> Dict[str, Any]:
    """F3 支配性检测：被选代价劣于已执行最优超过 tau ⇒ 目标失配。"""
    out = {"detected": False, "selected": selected_cost, "best_executed": None, "tau": tau}
    if selected_cost is None or not executed_costs:
        return out
    try:
        best = min(float(c) for c in executed_costs if c is not None)
    except (TypeError, ValueError):
        return out
    out["best_executed"] = best
    out["detected"] = bool(selected_cost > best + float(tau or 0.0))
    return out


def decide_action(failure_type: Any, *, attempt: int, max_attempts: int,
                  is_already_fcfs: bool = False, target_mismatch: bool = False) -> ArdoAction:
    """失败类型 → ARDO 动作。

    默认保持性红线：无诊断（failure_type 归零）且无目标失配 ⇒ NONE，落回既有 needs_rerun 布尔路径。
    """
    ft = normalize_failure_type(failure_type)
    if ft == FAILURE_NONE and not target_mismatch:
        return ArdoAction.NONE

    is_last = attempt >= max_attempts - 1
    if is_last:
        # 目标失配在末轮不额外开启（失配时 PE 未必判 RERUN，末轮再起轮次无收益）
        return ArdoAction.NONE if (ft == FAILURE_NONE and target_mismatch) else ArdoAction.TERMINAL_FCFS

    if ft == FAILURE_NONE:
        return ArdoAction.REPLAN
    if ft == FAILURE_SOLVER_ERROR:
        # 禁 fcfs 不可违：已是最保守解时退化为自由重规划
        return ArdoAction.REPLAN if is_already_fcfs else ArdoAction.NEXT_SOLVER
    return ArdoAction.REPLAN


def banned_solvers_for(failure_type: Any, failed_solver: Any = "") -> list:
    """NEXT_SOLVER 的禁解集：禁本轮失败求解器（fcfs 永不禁）。"""
    ft = normalize_failure_type(failure_type)
    if ft != FAILURE_SOLVER_ERROR:
        return []
    name = (failed_solver or "").strip().lower()
    return [] if (not name or name in FCFS_NAMES) else [failed_solver]


def is_fcfs(solver_name: Any) -> bool:
    """求解器名是否指向 FCFS 基线。"""
    return (solver_name or "").strip().lower() in FCFS_NAMES
