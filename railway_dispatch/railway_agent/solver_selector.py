# -*- coding: utf-8 -*-
"""
求解器选择与评分模块（Solver Selector）

【实现类型】规则驱动（推荐方法）+ 计算驱动（评分方法）
【设计定位】score_result 和 find_pareto_front 为数学计算（非AI）；
  recommend_solver 为基于场景特征的条件规则推荐，作为 LLM 决策的参考基准。
【实验阶段策略】L2 层优先使用 LLM Function Calling 选择求解器，
  SolverSelector.recommend_solver 仅作为规则对比基线或 LLM 失败时的兜底。

职责：
  1. 多目标评分：对求解结果进行基于优化目标的综合评分（计算驱动）
  2. Pareto分析：识别多目标空间中的非支配解集（计算驱动）
  3. 求解器推荐：基于AccidentCard特征和 urgency 推荐求解器与参数（规则驱动）

设计原则：
  - 高内聚：所有求解器选择逻辑集中于此，消除 layer2_planner/skills 中的重复/不一致
  - 低耦合：不依赖求解器执行，只接收结果字典做纯计算
  - 可测试：所有核心方法为纯函数，无副作用
"""

from typing import Dict, List, Any, Optional
import logging

from scheduler_comparison.metrics import DELAY_METRICS, HighSpeedMetricsWeight, require_common_profile
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class SolverSelector:
    """
    求解器选择器

    score_result/find_pareto_front 为数学计算；
    recommend_solver 为基于阈值的规则推荐（兜底用途）。
    统一求解器评分、Pareto分析和推荐逻辑。
    """

    @classmethod
    def get_thresholds(cls) -> Dict[str, float]:
        """
        从统一配置中心加载评分阈值，确保与 dispatch_env.yaml 单一来源对齐。
        """
        return {
            "max_delay_minutes": float(DispatchEnvConfig.scoring_max_delay_baseline_minutes()),
            "avg_delay_minutes": float(DispatchEnvConfig.scoring_avg_delay_baseline_minutes()),
            "total_delay_minutes": float(DispatchEnvConfig.scoring_total_delay_baseline_minutes()),
            "affected_trains_count": float(DispatchEnvConfig.scoring_affected_trains_baseline()),
            "solving_time_seconds": float(DispatchEnvConfig.get("testing.solving_time_threshold_seconds", 60.0)),
            "on_time_rate": 1.0,
        }

    @staticmethod
    def score_result(result: Dict[str, Any], objective: str = "min_total_delay") -> Dict[str, Any]:
        """
        对单个求解结果进行综合评分（越低越好）

        Args:
            result: 求解结果字典，需包含 metrics 相关字段
            objective: 优化目标，影响权重分配

        Returns:
            Dict: 原结果附加 "composite_score" 和各分项得分
        """
        # 复制结果，避免修改原始数据
        scored = dict(result)

        # 提取指标（防御性处理 None）
        max_delay = result.get("max_delay_minutes") or 0
        avg_key = ('fixed_population_avg_max_delay_minutes'
                   if result.get('fixed_population_avg_max_delay_minutes') is not None else 'avg_delay_minutes')
        avg_delay = result.get(avg_key) or 0
        total_delay = result.get("total_delay_minutes") or 0
        affected = result.get("affected_trains_count") or 0
        comp_time = result.get("solving_time_seconds") or 0
        on_time = result.get("on_time_rate")
        if on_time is None:
            on_time = 1.0

        th = SolverSelector.get_thresholds()

        # 归一化（0-100，越低越好）
        max_delay_score = min(max_delay / th["max_delay_minutes"] * 100, 100)
        avg_delay_score = min(avg_delay / th["avg_delay_minutes"] * 100, 100)
        total_delay_score = min(total_delay / th["total_delay_minutes"] * 100, 100)
        affected_score = min(affected / th["affected_trains_count"] * 100, 100)
        comp_score = min(comp_time / th["solving_time_seconds"] * 100, 100)
        on_time_score = (1 - on_time) * 100

        # 获取权重
        weights = SolverSelector._resolve_weights(objective)

        composite = (
            max_delay_score * weights["max_delay_weight"] +
            avg_delay_score * weights["avg_delay_weight"] +
            total_delay_score * weights["total_delay_weight"] +
            affected_score * weights["affected_trains_weight"] +
            comp_score * weights["computation_time_weight"] +
            on_time_score * weights["on_time_rate_weight"]
        )

        scored["composite_score"] = round(composite, 2)
        scored['average_metric_used'] = avg_key
        scored["_score_breakdown"] = {
            "max_delay_score": round(max_delay_score, 2),
            "avg_delay_score": round(avg_delay_score, 2),
            "total_delay_score": round(total_delay_score, 2),
            "affected_score": round(affected_score, 2),
            "computation_score": round(comp_score, 2),
            "on_time_score": round(on_time_score, 2),
            "weights_used": objective,
        }
        return scored

    @staticmethod
    def _resolve_weights(objective: str) -> Dict[str, float]:
        """根据优化目标解析权重（归一化后）"""
        if objective == "min_max_delay":
            w = HighSpeedMetricsWeight.for_min_max_delay()
        elif objective == "min_avg_delay":
            w = HighSpeedMetricsWeight.for_min_avg_delay()
        elif objective == "min_total_delay":
            w = HighSpeedMetricsWeight.for_min_total_delay()
        elif objective == "real_time":
            w = HighSpeedMetricsWeight.for_real_time()
        elif objective == "min_propagation":
            w = HighSpeedMetricsWeight.for_min_propagation()
        else:
            w = HighSpeedMetricsWeight.for_balanced()

        return {
            "max_delay_weight": w.max_delay_weight,
            "avg_delay_weight": w.avg_delay_weight,
            "total_delay_weight": w.total_delay_weight,
            "affected_trains_weight": w.affected_trains_weight,
            "computation_time_weight": w.computation_time_weight,
            "on_time_rate_weight": w.on_time_rate_weight,
        }

    @classmethod
    def rank_candidates(cls, successful, objective):
        """Rank comparable minute-based records, preserving Pareto order before sorting."""
        require_common_profile(row.get("solver_metadata") for row in successful)
        scored = cls.score_results_relative(successful, objective)
        pareto = cls.find_pareto_front(scored)
        primary = f"{DELAY_METRICS[objective]}_minutes"
        scored.sort(key=lambda row: (row.get(primary, float("inf")), row.get("composite_score", 9999)))
        return scored, pareto

    @staticmethod
    def score_results_relative(results: List[Dict[str, Any]], objective: str = "min_total_delay") -> List[Dict[str, Any]]:
        """
        多求解器相对评分（解决大延误场景下固定阈值失效问题）

        策略：
        1. 在所有成功求解器的结果中，对每个指标做 min-max 归一化
        2. 如果所有求解器某指标相同，该指标权重归零
        3. 计算加权综合得分（越低越好）

        适用场景：延误超过固定阈值时，固定阈值评分会全部封顶为100，
        相对评分仍能区分求解器优劣。
        """
        successful = [r for r in results if r.get("success")]
        if len(successful) <= 1:
            return [SolverSelector.score_result(r, objective) for r in successful]

        # 需要归一化的指标
        avg_key = ('fixed_population_avg_max_delay_minutes'
                   if all(r.get('fixed_population_avg_max_delay_minutes') is not None for r in successful) else 'avg_delay_minutes')
        metric_keys = ["max_delay_minutes", avg_key, "total_delay_minutes",
                       "affected_trains_count", "solving_time_seconds"]

        # 计算每个指标的 min/max
        ranges = {}
        for key in metric_keys:
            values = [r.get(key, 0) or 0 for r in successful]
            min_v, max_v = min(values), max(values)
            ranges[key] = (min_v, max_v, max_v - min_v)

        weights = SolverSelector._resolve_weights(objective)
        scored = []

        for r in successful:
            scores = {}
            weighted_sum = 0.0
            weight_key_map = {
                "max_delay_minutes": "max_delay_weight",
                avg_key: "avg_delay_weight",
                "total_delay_minutes": "total_delay_weight",
                "affected_trains_count": "affected_trains_weight",
                "solving_time_seconds": "computation_time_weight",
            }
            for key in metric_keys:
                min_v, max_v, span = ranges[key]
                weight_name = weight_key_map.get(key, "")
                weight = weights.get(weight_name, 0)
                if span == 0 or weight == 0:
                    scores[key] = 0.0
                    continue
                raw = r.get(key, 0) or 0
                normalized = (raw - min_v) / span * 100  # 0~100, 越低越好
                scores[key] = round(normalized, 2)
                weighted_sum += normalized * weight

            s = dict(r)
            s["composite_score"] = round(weighted_sum, 2)
            s["_score_relative"] = True
            s['average_metric_used'] = avg_key
            s["_score_breakdown"] = scores
            scored.append(s)

        return scored

    @staticmethod
    def find_pareto_front(
        results: List[Dict[str, Any]],
        objectives: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        找出Pareto最优解集（非支配解）

        默认在 (max_delay, avg_delay, total_delay, affected_trains, computation_time)
        五维空间中寻找非支配解。

        Args:
            results: 求解结果列表（每个结果应已含评分字段）
            objectives: 要最小化的指标字段名列表，默认五维

        Returns:
            Pareto最优解列表
        """
        if not results:
            return []

        if objectives is None:
            avg_key = ('fixed_population_avg_max_delay_minutes'
                       if all(r.get('fixed_population_avg_max_delay_minutes') is not None for r in results) else 'avg_delay_minutes')
            objectives = [
                "max_delay_minutes",
                avg_key,
                "total_delay_minutes",
                "affected_trains_count",
                "solving_time_seconds",
            ]

        # 过滤出所有目标字段都存在的结果
        valid_results = []
        for r in results:
            if all(r.get(k) is not None for k in objectives):
                valid_results.append(r)

        if not valid_results:
            return []

        def _dominates(a: Dict, b: Dict) -> bool:
            """判断a是否支配b（在所有目标上不差于b，且至少一个目标严格更好）"""
            strictly_better = False
            for key in objectives:
                av = a.get(key) or 0
                bv = b.get(key) or 0
                if av > bv:
                    return False
                if av < bv:
                    strictly_better = True
            return strictly_better

        pareto = []
        for r in valid_results:
            is_dominated = False
            for other in valid_results:
                if other is r:
                    continue
                if _dominates(other, r):
                    is_dominated = True
                    break
            if not is_dominated:
                pareto.append(r)

        # 按 composite_score 排序（如果存在）
        pareto.sort(key=lambda x: x.get("composite_score", 9999))
        return pareto

    @staticmethod
    def recommend_solver(
        accident_card_dict: Dict[str, Any],
        urgency: str = "medium",
        is_peak: bool = False,
        time_budget_seconds: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        【规则方法】基于事故特征推荐求解器和优化目标
        作为 LLM 决策的规则对比基线 (实验阶段纯LLM, 不使用规则回退)。

        Args:
            accident_card_dict: AccidentCard 的字典表示
            urgency: assess_impact 返回的紧急程度
            is_peak: 是否为高峰时段
            time_budget_seconds: 可用时间预算（秒）

        Returns:
            Dict: {
                "solver": str,
                "optimization_objective": str,
                "time_limit": int | None,
                "optimality_gap": float | None,
                "reasoning": str
            }
        """
        def recommendation(solver: str, reasoning: str, objective: str = "min_total_delay") -> Dict[str, Any]:
            return {
                "solver": solver,
                "optimization_objective": objective,
                "time_limit": None if solver == "fcfs" else DispatchEnvConfig.solver_time_limit(),
                "optimality_gap": (
                    DispatchEnvConfig.solver_optimality_gap() if solver in {"mip", "hierarchical"} else None
                ),
                "reasoning": reasoning,
            }

        scene = accident_card_dict.get("scene_category", "")
        delay = accident_card_dict.get("expected_duration")
        if not delay:
            return recommendation("fcfs", "缺少延误时间信息，无法基于规则推荐求解器，使用FCFS保守策略")
        is_complete = accident_card_dict.get("is_complete", False)
        affected_count = len(accident_card_dict.get("affected_train_ids") or [])

        emergency_delay_threshold = DispatchEnvConfig.get("agent_workflow.emergency_delay_threshold", 60)
        large_scale_train_threshold = DispatchEnvConfig.get("agent_workflow.large_scale_train_threshold", 10)
        large_scale_delay_threshold = DispatchEnvConfig.get("agent_workflow.large_scale_delay_threshold", 30)
        real_time_budget_threshold = DispatchEnvConfig.get("agent_workflow.real_time_budget_threshold", 30)
        small_delay_threshold = DispatchEnvConfig.get("agent_workflow.small_delay_threshold", 15)

        is_large_scale = affected_count > large_scale_train_threshold or delay > large_scale_delay_threshold

        if not is_complete:
            return recommendation("fcfs", "信息不完整 → FCFS（保守策略，避免错误优化）")

        if scene == "区间封锁":
            return recommendation("hierarchical", "区间封锁 → Hierarchical（规则基线优先采用分区策略）")

        if time_budget_seconds is not None and time_budget_seconds < real_time_budget_threshold:
            return recommendation("fcfs", f"时间预算仅{time_budget_seconds}秒 → FCFS（低于实时预算阈值）")

        scale = f"{affected_count}列/延误{delay}分"
        if scene == "临时限速":
            if is_large_scale:
                return recommendation("hierarchical", f"临时限速+大规模（{scale}）→ Hierarchical")
            return recommendation("mip", f"临时限速（{scale}）→ MIP（固定计划顺序）")

        if is_large_scale:
            return recommendation("hierarchical", f"大规模扰动（{scale}）→ Hierarchical")

        is_emergency = urgency in ("high", "critical") or delay > emergency_delay_threshold
        if is_emergency and delay >= small_delay_threshold:
            return recommendation("hierarchical", f"紧急延误（{delay}分）→ Hierarchical（优先控制最大延误）", "min_max_delay")

        if is_peak:
            return recommendation("hierarchical", "高峰时段 → Hierarchical（高峰规则）")

        # Custom thresholds can leave a non-large delay above the emergency threshold.
        if affected_count <= 3 and delay > emergency_delay_threshold:
            return recommendation("ils", f"单点大延误（{scale}）→ ILS（迭代局部搜索）")

        if affected_count <= large_scale_train_threshold:
            return recommendation("mip", f"小规模扰动（{scale}）→ MIP（固定计划顺序）")

        return recommendation("hierarchical", "未匹配规模规则 → Hierarchical")
