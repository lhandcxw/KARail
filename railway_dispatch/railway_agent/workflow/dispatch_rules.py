"""Domain rules shared by native dispatch graphs and the synchronous adapter."""
import logging
from typing import Any, Dict, List, Optional

from config import DispatchEnvConfig
from models.common_enums import FaultTypeCode, RequestSourceType, SceneTypeCode
from models.preprocess_models import CanonicalDispatchRequest, CompletenessInfo, LocationInfo

logger = logging.getLogger(__name__)


def _field(record, name, default):
    return record.get(name, default) if isinstance(record, dict) else getattr(record, name, default)


def apply_requested_objective(l2_result, objective):
    """Apply an explicit objective without mutating the planner's original evidence."""
    if objective is None:
        return l2_result
    plan = dict(l2_result.get("planner_decision", {}), optimization_objective=objective,
                objective_reasoning="调用方明确指定优化目标")
    return dict(l2_result, planner_decision=plan)


def assess_iteration(l4_result, attempt, max_attempts, *, feedback):
    """Return the diagnosis even on the last round. Only policy can request another round."""
    rollback = l4_result.get("rollback_feedback")
    requested = _field(rollback, "needs_rerun", False)
    diagnosis = feedback(rollback, l4_result, attempt, max_attempts)
    if requested and attempt + 1 >= max_attempts:
        logger.warning("[ARDO] Replanning budget exhausted after %d attempts", max_attempts)
    return diagnosis, bool(requested and attempt + 1 < max_attempts)


def build_feedback(rollback, l4_result, attempt, max_attempts):
    """构建 L4→L2 反馈载荷（末轮亦构建）。

    载荷直取 L4 结构化字段（无正则抠串）；action/banned_solvers 由本方法按真实
    attempt 经 failure_taxonomy 重算，覆盖 L4 侧的建议值。
    """
    from .failure_taxonomy import (banned_solvers_for, decide_action,
                                   is_fcfs, normalize_failure_type)
    if not isinstance(rollback, dict) and not hasattr(rollback, 'rollback_reason'):
        return None

    policy = l4_result.get("policy_decision")
    fixes = _field(rollback, "suggested_fixes", []) or []
    suggestions = _field(policy, "suggested_fixes", []) or []
    fb_dict = {
        "rollback_reason": _field(rollback, "rollback_reason", ""),
        "suggested_fixes": list(dict.fromkeys([*fixes, *suggestions])),
        "failure_type": _field(rollback, "failure_type", ""),
        "failed_solver": _field(rollback, "failed_solver", ""),
        "failed_metric": _field(rollback, "failed_metric", ""),
        "actual_value": _field(rollback, "actual_value", 0.0),
        "threshold": _field(rollback, "threshold", 0.0),
        "iteration": attempt + 1,
    }

    ftype = fb_dict["failure_type"]
    fb_dict["action"] = decide_action(
        ftype, attempt=attempt, max_attempts=max_attempts,
        is_already_fcfs=is_fcfs(fb_dict["failed_solver"])).value
    fb_dict["banned_solvers"] = banned_solvers_for(ftype, fb_dict["failed_solver"])
    if normalize_failure_type(ftype) != ftype:
        logger.info(f"[ARDO] failure_type {ftype!r} 非规范词，已按词表归一处理")
    return fb_dict


def iteration_weights(objective: str):
    default_weights = DispatchEnvConfig.get("workflow.iteration_weights", {})
    if objective == "min_max_delay":
        return default_weights.get("min_max_delay", {
            "max_delay": 0.35, "total_delay": 0.15, "avg_delay": 0.10,
            "on_time": 0.20, "affected": 0.15, "propagation": 0.05
        })
    elif objective == "min_avg_delay":
        return default_weights.get("min_avg_delay", {
            "avg_delay": 0.30, "total_delay": 0.20, "max_delay": 0.10,
            "on_time": 0.20, "affected": 0.15, "propagation": 0.05
        })
    else:  # min_total_delay 或其他
        return default_weights.get("min_total_delay", {
            "total_delay": 0.35, "max_delay": 0.15, "avg_delay": 0.10,
            "on_time": 0.20, "affected": 0.15, "propagation": 0.05
        })


def _iteration_percentages(iteration, *, fixed_population):
    """Uncapped percentages of configured baselines in historical addition order."""
    report = iteration["l4_result"].get("evaluation_report")
    skill = iteration["l3_result"].get("skill_execution_result", {})

    def scaled(value, baseline):
        return value / float(baseline) * 100

    # Unprofiled historical records retain their original denominator.
    average = (skill["fixed_population_avg_max_delay_minutes"] if fixed_population
               else skill.get("avg_delay_minutes", 0))
    config = DispatchEnvConfig
    normalized = {
        "max_delay": scaled(skill.get("max_delay_minutes", 0), config.scoring_max_delay_baseline_minutes()),
        "avg_delay": scaled(average, config.scoring_avg_delay_baseline_minutes()),
        "total_delay": scaled(skill.get("total_delay_minutes", 0), config.scoring_total_delay_baseline_minutes()),
        "on_time": (1 - (_field(report, "on_time_rate", None) or 0.0)) * 100,
        "affected": scaled(skill.get("affected_trains_count", 0), config.scoring_affected_trains_baseline()),
        "propagation": scaled(_field(report, "propagation_coefficient", None) or 0.0,
                              config.scoring_propagation_depth_baseline()),
    }
    return normalized


def iteration_score_components(iteration, weights):
    """Compatibility score for historical records without a constraint profile."""
    raw = _iteration_percentages(iteration, fixed_population=False)
    return {k: (v if k == "on_time" else min(v, 100)) * weights[k] for k, v in raw.items()}


def _profiled_scores(iterations, metadata, objective, weights):
    """Only candidates tied for the best raw objective determine secondary scales."""
    from scheduler_comparison.metrics import DELAY_METRICS, objective_values, require_common_profile
    from scheduler_comparison.timetable_metrics import finite_nonnegative

    require_common_profile(metadata)
    primary = DELAY_METRICS[objective]
    values = [objective_values(row["l3_result"]["skill_execution_result"], "minutes")[primary]
              for row in iterations]
    best = min(values)
    tied = [i for i, value in enumerate(values) if value == best]
    logger.debug("Objective %s values=%s tied=%s", objective, values, tied)
    if len(tied) == 1:
        return {tied[0]: 0.0}

    raw = {i: _iteration_percentages(iterations[i], fixed_population=True) for i in tied}
    # Preserve configured scales below 100%. Above it, rescale the whole column
    # by the same divisor, so two different large values cannot both become 100.
    scales = dict.fromkeys(raw[tied[0]], 1.0)
    for row in raw.values():
        for key, value in row.items():
            scales[key] = max(scales[key], finite_nonnegative(value, key) / 100)
    scores = {}
    for i, row in raw.items():
        parts = {k: v / scales[k] * weights[k] for k, v in row.items()}
        scores[i] = sum(parts.values())
        logger.debug("Round %d secondary score=%s components=%s", i + 1, scores[i], parts)
    return scores


def select_best_iteration(iteration_results: List[Dict[str, Any]], objective: str = "min_total_delay") -> int:
    """Rank admitted rounds. Exact ties retain input order."""
    if len(iteration_results) <= 1:
        return 0

    metadata = [r["l3_result"].get("skill_execution_result", {}).get("solver_metadata") or {}
                for r in iteration_results]
    weights = iteration_weights(objective)
    if any("constraint_profile_fingerprint" in meta for meta in metadata):
        scores = _profiled_scores(iteration_results, metadata, objective, weights)
    else:
        scores = {}
        for i, row in enumerate(iteration_results):
            score = 0.0
            for value in iteration_score_components(row, weights).values():
                score += value
            scores[i] = score
    return min(scores, key=scores.__getitem__)


def iteration_policy_decision(iteration: Dict[str, Any]) -> Optional[str]:
    """迭代轮次的 PE 判定（归一化 str,Enum）。无 policy_decision 视为未放行。"""
    l4 = iteration.get("l4_result") or {}
    pd = l4.get("policy_decision") or {}
    if not isinstance(pd, dict):
        return None
    d = pd.get("decision")
    if d is None:
        return None
    return d.value if hasattr(d, "value") else str(d)


def iteration_is_valid_feasible(iteration: Dict[str, Any]) -> bool:
    """轮次方案是否满足：求解成功 且 硬约束验证通过（fail-closed）。
    无验证记录时不作为可行轮次。"""
    l3 = iteration.get("l3_result") or {}
    skill = l3.get("skill_execution_result") or {}
    if not skill.get("success"):
        return False
    l4 = iteration.get("l4_result") or {}
    vr = l4.get("validation_result")
    if vr is None:
        return False
    report = l4.get('evaluation_report')
    admitted = _field(report, 'is_feasible', False)
    return bool(vr.get("is_valid", False) and admitted)


def is_admitted(iteration, policy_decision=iteration_policy_decision, valid_candidate=iteration_is_valid_feasible):
    """Apply the same policy and validation gate during selection, recovery and publication."""
    return policy_decision(iteration) == "accept" and valid_candidate(iteration)


def checked_candidate_index(index, count: int) -> int:
    # Python list indexing also accepts booleans and negative offsets.
    if type(index) is not int or not 0 <= index < count:
        raise ValueError("Candidate selection returned an invalid index")
    return index


def select_admitted_index(iterations, *, objective: str, admitted, choose_best) -> Optional[int]:
    """Map the selector's filtered offset back to history. Only an empty pool permits FCFS."""
    pool = [(index, record) for index, record in enumerate(iterations) if admitted(record)]
    if not pool:
        return None
    selected = choose_best([record for _, record in pool], objective=objective)
    return pool[checked_candidate_index(selected, len(pool))][0]


def terminal_schedule_ready(l3_result) -> bool:
    result = l3_result or {}
    skill = result.get("skill_execution_result") or {}
    return bool(result.get("success") and skill.get("success") and skill.get("optimized_schedule"))


def build_canonical_request(
    accident_card,
    user_input: str
) -> CanonicalDispatchRequest:
    """
    将 AccidentCard 转换为 CanonicalDispatchRequest

    这是连接 L1 和 SnapshotBuilder 的桥梁。
    SnapshotBuilder 只接收 CanonicalDispatchRequest，不直接处理 AccidentCard。
    """
    # 场景类型映射（从配置文件读取）
    scene_mapping = DispatchEnvConfig.get("workflow.scene_mapping", {
        "临时限速": ["temporary_speed_limit", "临时限速"],
        "突发故障": ["sudden_failure", "突发故障"],
        "区间封锁": ["section_interrupt", "区间封锁"]
    })
    scene_mapped = scene_mapping.get(accident_card.scene_category)
    if scene_mapped:
        scene_code = SceneTypeCode(scene_mapped[0])
        scene_label = scene_mapped[1]
    else:
        scene_code = SceneTypeCode.UNKNOWN
        scene_label = accident_card.scene_category

    # 故障类型映射（从配置文件读取）
    fault_code = FaultTypeCode.UNKNOWN
    fault_lower = (accident_card.fault_type or "").lower()
    fault_type_mapping = DispatchEnvConfig.get("workflow.fault_type_mapping", {
        "雨": "rainstorm", "rain": "rainstorm",
        "风": "wind", "wind": "wind",
        "雪": "snow", "snow": "snow",
        "信号": "signal_failure",
        "接触网": "power_failure",
        "设备": "equipment_failure"
    })
    for keyword, code_str in fault_type_mapping.items():
        if keyword in fault_lower:
            try:
                fault_code = FaultTypeCode(code_str)
            except ValueError:
                fault_code = FaultTypeCode.UNKNOWN
            break

    # 构建位置信息
    location = LocationInfo()
    if accident_card.location_code or accident_card.location_name:
        if accident_card.location_type == "section":
            location = LocationInfo(section_id=accident_card.location_code or accident_card.affected_section,
                                    station_name=accident_card.location_name or None)
        else:
            location = LocationInfo(station_code=accident_card.location_code or None,
                                    station_name=accident_card.location_name or None)

    # 时间信息
    event_time = None
    if accident_card.start_time:
        event_time = accident_card.start_time.isoformat()

    # 预计持续时长
    expected_duration = None
    if accident_card.expected_duration:
        try:
            expected_duration = float(accident_card.expected_duration)
        except (ValueError, TypeError):
            expected_duration = None

    # 完整性信息
    completeness = CompletenessInfo(
        can_enter_solver=accident_card.is_complete,
        missing_fields=accident_card.missing_fields or []
    )

    return CanonicalDispatchRequest(
        source_type=RequestSourceType.NATURAL_LANGUAGE,
        raw_text=user_input,
        scene_type_code=scene_code,
        scene_type_label=scene_label,
        fault_type=fault_code,
        event_time=event_time,
        expected_duration_minutes=expected_duration,
        location=location,
        affected_train_ids=accident_card.affected_train_ids or [],
        fault_severity=accident_card.fault_severity or None,
        corridor_hint=accident_card.affected_section or None,
        completeness=completeness
    )
