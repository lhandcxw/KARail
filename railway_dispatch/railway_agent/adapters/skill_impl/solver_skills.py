# -*- coding: utf-8 -*-
"""真求解技能族（第二十四迭代自 adapters/skills.py 拆出，行为零变）

DispatchSolveSkill / MultiSolverComparisonSkill / RunSolverSkill / SolverRecommendationSkill
与共享的 _get_scheduler_instance。族内跨类实例化闭合，不产生跨文件边。"""
from typing import Dict, List, Any, Optional
import time

from models.data_models import DelayLocation, delay_seconds_from_minutes
from scheduler_comparison.scheduler_interface import SchedulerRegistry, DelayInjection
from scheduler_comparison.metrics import DELAY_METRICS, ConstraintProfileMismatch, objective_minutes, objective_values
from railway_agent.solver_selector import SolverSelector
from railway_agent.request_budget import check_budget, current_budget
from config import DispatchEnvConfig

from .contracts import DispatchSkillOutput, BaseDispatchSkill, logger


# ============================================
# 求解器加载（共享方法）
# ============================================

def _get_scheduler_instance(scheduler_name: str, trains: List, stations: List, **solver_kwargs):
    """
    获取调度器实例（使用 Scheduler 系统）

    【迁移说明】
    - 原逻辑：使用 SolverRegistry.get_solver() + 动态导入 solver.*_adapter
    - 新逻辑：直接使用 SchedulerRegistry.create()，无需适配器层
    """
    try:
        scheduler = SchedulerRegistry.create(scheduler_name, trains, stations, **solver_kwargs)
        return scheduler
    except Exception as e:
        logger.error(f"加载调度器失败 {scheduler_name}: {e}")
        return None


def _solver_profiles() -> Dict[str, Dict[str, Any]]:
    """求解器画像表（第二十五迭代 D-1 单源化）。

    刻意取函数形态而非常量：mip 的 est_time 为配置活读，冻结为模块级常量
    会使该值在 import 期锁定、失去运行期可调性。
    """
    return {
        "fcfs": {"est_time": 1.5, "est_quality": "fast", "strength": "秒级响应"},
        "mip": {"est_time": DispatchEnvConfig.get("agent_workflow.mip_estimated_time_seconds", 5.0), "est_quality": "optimal", "strength": "固定顺序整数优化，最优性须核对实际界限"},
        "hierarchical": {"est_time": 1.5, "est_quality": "balanced", "strength": "自动分层"},
        "max-delay-first": {"est_time": 0.03, "est_quality": "good_for_max_delay", "strength": "控制最大延误"}
    }


# ============================================
# 核心：通用调度求解技能
# ============================================

class DispatchSolveSkill(BaseDispatchSkill):
    """
    通用调度求解技能

    支持参数化选择已注册求解器和配置参数。
    求解器类型和参数由调用方（L2 Agent 或 web 接口）决定，Skill 本身不做决策。
    """

    name = "dispatch_solve_skill"

    def execute(
        self,
        train_ids: List[str],
        station_codes: List[str],
        delay_injection: Dict[str, Any],
        optimization_objective: str = "min_total_delay",
        **kwargs
    ) -> DispatchSkillOutput:
        start_time = time.time()

        solver_config = delay_injection.get("solver_config", {})
        scheduler_name = solver_config.get("solver", "fcfs")  # solver 为配置层统一参数名
        obj = solver_config.get("optimization_objective", optimization_objective)

        # 使用 Scheduler 系统
        request_options = {key: value for key, value in solver_config.items()
                           if key not in ('solver', 'optimization_objective')}
        scheduler = _get_scheduler_instance(scheduler_name, self.trains, self.stations)
        if scheduler is None:
            return DispatchSkillOutput(
                optimized_schedule={},
                delay_statistics={},
                computation_time=time.time() - start_time,
                success=False,
                message=f"调度器 {scheduler_name} 不可用",
                skill_name=self.name
            )

        # 构建 DelayInjection
        # 执行调度（使用 Scheduler 系统）
        try:
            delay_info = self._build_delay_injection(delay_injection)
            scheduler_result = scheduler.solve(
                delay_info,
                objective=obj,
                solver_config=request_options
            )
            objectives = objective_values(scheduler_result.metrics, "seconds", success=scheduler_result.success)
        except Exception as e:
            logger.error(f"[{self.name}] 调度失败: {e}")
            return DispatchSkillOutput(
                optimized_schedule={},
                delay_statistics={},
                computation_time=time.time() - start_time,
                success=False,
                message=f"调度失败: {str(e)}",
                skill_name=self.name
            )

        computation_time = time.time() - start_time

        metrics = scheduler_result.metrics or {}
        optimized_schedule = {}
        if hasattr(scheduler_result, 'schedule') and scheduler_result.schedule:
            optimized_schedule = scheduler_result.schedule
        elif hasattr(scheduler_result, 'optimized_schedule') and scheduler_result.optimized_schedule:
            optimized_schedule = scheduler_result.optimized_schedule

        def metric(name, default):
            return metrics.get(name, default) if isinstance(metrics, dict) else getattr(metrics, name, default)

        delay_stats = {f"{key}_seconds": value for key, value in objectives.items()}
        delay_stats["avg_delay_seconds"] = metric("avg_delay_seconds", 0)
        delay_stats["affected_trains_count"] = metric("affected_trains_count", len(train_ids))

        return DispatchSkillOutput(
            optimized_schedule=optimized_schedule,
            delay_statistics=delay_stats,
            computation_time=computation_time,
            success=scheduler_result.success,
            message=(f"调度求解完成。调度器: {scheduler_name}, 优化目标: {obj}"
                     if scheduler_result.success else scheduler_result.message),
            skill_name=self.name,
            solver_metadata=scheduler_result.metadata
        )


# ============================================
# 多策略对比技能
# ============================================

class MultiSolverComparisonSkill(BaseDispatchSkill):
    """执行配置候选集，以请求目标优先排序；预算和规模阈值为产品配置。

    时间估计与规模门槛不是可解性或最优性证明。
    """

    name = "compare_strategies_skill"

    def execute(
        self,
        train_ids: List[str],
        station_codes: List[str],
        delay_injection: Dict[str, Any],
        optimization_objective: str = "min_total_delay",
        **kwargs
    ) -> DispatchSkillOutput:
        start_time = time.monotonic()

        strategies = kwargs.get("strategies") or delay_injection.get("solver_config", {}).get("strategies")
        time_budget = kwargs.get("time_budget", 300)
        network_snapshot = kwargs.get("network_snapshot")

        check_budget("策略比较开始")
        problem_scale = self._assess_problem_scale(train_ids, network_snapshot)
        candidate_train_count = problem_scale["candidate_train_count"]
        candidate_station_count = problem_scale["candidate_station_count"]
        delay_mins = delay_injection.get("expected_duration") or 0
        affected_count = len(train_ids)
        scenario_type = delay_injection.get("scenario_type", "")

        # ── 统一配置入口: solver_selection ──
        mip_max_trains = DispatchEnvConfig.get("solver_selection.hard_constraints.mip_max_trains", 150)
        mip_max_stations = DispatchEnvConfig.get("solver_selection.hard_constraints.mip_max_stations", 15)
        mip_viable = affected_count <= mip_max_trains and candidate_station_count <= mip_max_stations

        em_delay = DispatchEnvConfig.get("solver_selection.hard_constraints.emergency_delay_minutes", 60)
        em_trains = DispatchEnvConfig.get("solver_selection.hard_constraints.emergency_affected_trains", 30)
        is_emergency = (delay_mins > em_delay or affected_count > em_trains) and scenario_type != "section_interrupt"

        # 区间场景的候选范围来自产品配置；此处不证明实际封锁资源可行性。
        is_blockade = (scenario_type == "section_interrupt")

        queue = self._strategy_queue(strategies, time_budget, is_blockade, is_emergency, mip_viable)
        mip_skip_reason = None if mip_viable else (
            f"问题规模{candidate_train_count}列×{candidate_station_count}站超出MIP配置范围"
            f"({mip_max_trains}×{mip_max_stations})")
        results = self._run_strategies(
            queue, self._build_delay_injection(delay_injection), optimization_objective,
            deadline=start_time + time_budget, mip_skip_reason=mip_skip_reason)
        check_budget("策略比较完成")
        # 多目标评分与Pareto分析（使用相对评分，解决大延误场景下固定阈值失效）
        summary = {
            "strategies_tested": len([r for r in results if not r.get("skipped")]),
            "strategies_skipped": len([r for r in results if r.get("skipped")]),
            "problem_scale": problem_scale,
            "mip_viable": mip_viable,
            "time_budget_seconds": time_budget,
        }
        return self._comparison_output(results, optimization_objective, summary, start_time)

    @staticmethod
    def _strategy_queue(strategies, time_budget, is_blockade, is_emergency, mip_viable):
        if not strategies:
            if is_blockade:
                # 封锁区内FCFS, 封锁区外hierarchical可优化
                strategies = DispatchEnvConfig.get("solver_selection.hard_constraints.blockade.zone_internal", ["fcfs"])
                if time_budget > 30:  # 时间充裕可加外部优化
                    strategies = sorted(set(strategies) | set(DispatchEnvConfig.get(
                        "solver_selection.hard_constraints.blockade.zone_external", ["fcfs", "hierarchical"])))
            elif is_emergency:
                strategies = DispatchEnvConfig.get("solver_selection.scenario_strategies.emergency.solvers", ["fcfs", "hierarchical"])
            elif time_budget < 30:
                strategies = DispatchEnvConfig.get("solver_selection.time_tiers.emergency.solvers", ["fcfs"])
            elif time_budget < 90:
                strategies = DispatchEnvConfig.get("solver_selection.time_tiers.fast.solvers",
                    ["fcfs", "max-delay-first", "hierarchical"])
            else:
                base = list(DispatchEnvConfig.get("solver_selection.time_tiers.standard.solvers",
                    ["fcfs", "max-delay-first", "hierarchical", "mip"]))
                if not mip_viable and "mip" in base:
                    base.remove("mip")
                strategies = base

        sorted_strategies = list(strategies)
        if "fcfs" in sorted_strategies:
            sorted_strategies.remove("fcfs")
            sorted_strategies.insert(0, "fcfs")

        return sorted_strategies

    def _run_strategies(self, queue, delay_info, optimization_objective, *, deadline, mip_skip_reason):
        results = []
        parent = current_budget()

        for scheduler_name in queue:
            parent_seconds = check_budget("策略比较")
            remaining_budget = deadline - time.monotonic()
            if parent_seconds is not None:
                remaining_budget = min(remaining_budget, parent_seconds)

            if remaining_budget <= 0:
                results.append({"scheduler": scheduler_name, "success": False, "error": "超过时间预算", "skipped": True})
                continue

            # ================================================================
            # v3.0 时间预算驱动的执行决策（唯一有效的跳过理由）
            # ================================================================
            # 核心原则：不因"FCFS看起来够好"而跳过MIP，只因"时间不够"跳过
            # MIP最优性仅限固定计划顺序，需核对返回状态与实际界限。

            if scheduler_name == "mip":
                # MIP 需要至少 30s 安全余量（避免求解到一半被中断）
                if remaining_budget < 30:
                    results.append({
                        "scheduler": scheduler_name,
                        "success": False,
                        "error": f"剩余时间预算{remaining_budget:.0f}秒不足30秒，跳过MIP避免中断",
                        "skipped": True
                    })
                    continue
                if mip_skip_reason:
                    results.append({"scheduler": scheduler_name, "success": False,
                                    "error": mip_skip_reason, "skipped": True})
                    continue

            elif scheduler_name == "hierarchical":
                # Hierarchical 内部包含 FCFS + MIP窗口，需要至少 15s
                if remaining_budget < 15:
                    results.append({
                        "scheduler": scheduler_name,
                        "success": False,
                        "error": f"剩余时间预算{remaining_budget:.0f}秒不足15秒，跳过Hierarchical",
                        "skipped": True
                    })
                    continue

            scheduler = _get_scheduler_instance(scheduler_name, self.trains, self.stations,
                                                time_limit=remaining_budget)
            if scheduler is None:
                results.append({"scheduler": scheduler_name, "success": False, "error": "调度器不可用"})
                continue

            try:
                options = {"cancel_event": parent.stopped} if parent else {}
                resp = scheduler.solve(delay_info, objective=optimization_objective, solver_config=options)
                metrics = resp.metrics
                def _m(key, default=0):
                    if metrics is None:
                        return default
                    if isinstance(metrics, dict):
                        return metrics.get(key, default)
                    return getattr(metrics, key, default)

                result = {
                    "scheduler": scheduler_name,
                    "success": resp.success,
                    **objective_minutes(metrics, success=resp.success),
                    "avg_delay_minutes": _m("avg_delay_seconds", 0) / 60,
                    "solver_metadata": resp.metadata,
                    "affected_trains_count": _m("affected_trains_count", 0),
                    "solving_time_seconds": round(_m("computation_time", 0), 2),
                    "message": getattr(resp, "message", ""),
                    "error": resp.message if not resp.success else None
                }
                results.append(result)
            except Exception as e:
                check_budget("策略求解异常")
                logger.error(f"[{self.name}] {scheduler_name} 求解失败: {e}")
                results.append({"scheduler": scheduler_name, "success": False, "error": str(e)})

        return results

    def _comparison_output(self, results, optimization_objective, summary, start_time):
        successful = [r for r in results if r.get("success")]
        try:
            scored_successful, pareto_results = SolverSelector.rank_candidates(successful, optimization_objective)
        except ConstraintProfileMismatch as error:
            return DispatchSkillOutput(
                optimized_schedule={}, computation_time=time.monotonic() - start_time,
                success=False, skill_name=self.name, message=str(error),
                delay_statistics={
                    **summary, "results": results, "best_scheduler": None,
                    "pareto_solvers": [], "mip_value_report": None, "comparison_summary": str(error),
                })
        best = scored_successful[0] if scored_successful else None

        computation_time = time.monotonic() - start_time

        summary_lines = []
        for r in scored_successful:
            summary_lines.append(
                f"{r['scheduler']}: 总延误{r.get('total_delay_minutes')}分, "
                f"最大延误{r.get('max_delay_minutes')}分, 耗时{r.get('solving_time_seconds')}秒, "
                f"综合得分={r.get('composite_score', 'N/A')}"
            )
        for r in results:
            if not r.get("success"):
                if r.get("skipped"):
                    summary_lines.append(f"{r['scheduler']}: 跳过({r.get('error', '')})")
                else:
                    summary_lines.append(f"{r['scheduler']}: 失败({r.get('error', '')})")

        pareto_names = [p.get("scheduler", p.get("solver", "unknown")) for p in pareto_results] if pareto_results else []

        # 计算 MIP 价值：即使 MIP 不是最优，也报告它相比 FCFS 的改进
        mip_value_report = None
        fcfs_baseline = next((r for r in reversed(successful) if r["scheduler"] == "fcfs"), None)
        if fcfs_baseline:
            mip_result = next((r for r in successful if r.get("scheduler") == "mip"), None)
            if mip_result:
                fcfs_total = fcfs_baseline.get("total_delay_minutes", 0)
                mip_total = mip_result.get("total_delay_minutes", 0)
                improvement = fcfs_total - mip_total
                if improvement > 0:
                    mip_value_report = f"MIP相比FCFS减少总延误{improvement:.1f}分钟({improvement/max(fcfs_total,1)*100:.1f}%)"

        return DispatchSkillOutput(
            optimized_schedule={},
            delay_statistics={
                **summary,
                "results": scored_successful + [r for r in results if not r.get("success")],
                "best_scheduler": best.get("scheduler") if best else None,
                "pareto_solvers": pareto_names,
                "mip_value_report": mip_value_report,
                "comparison_summary": " | ".join(summary_lines)
            },
            computation_time=computation_time,
            success=best is not None,
            message=f"策略对比完成。最优: {best.get('scheduler') if best else '无'}, Pareto集: {pareto_names}",
            skill_name=self.name
        )

    def _assess_problem_scale(self, train_ids: List[str], network_snapshot: Optional[Any]) -> Dict[str, int]:
        """评估问题规模，用于判断MIP可行性"""
        if network_snapshot and hasattr(network_snapshot, 'candidate_train_ids'):
            candidate_trains = len(network_snapshot.candidate_train_ids)
        else:
            candidate_trains = len(train_ids) if train_ids else len(self.trains or [])

        if network_snapshot and hasattr(network_snapshot, 'stations'):
            candidate_stations = len(network_snapshot.stations)
        else:
            candidate_stations = len(self.stations or [])

        return {
            "candidate_train_count": candidate_trains,
            "candidate_station_count": candidate_stations
        }



def _incident_delays(card, train_ids, location_code):
    """Translate card fields to the skill payload using the same convention as L3."""
    location = DelayLocation.from_incident(
        getattr(card, "location_type", None) or "station", location_code, getattr(card, "affected_section", None)
    )
    fields = location.model_dump(exclude={"position"})
    fields["initial_delay_seconds"] = int(delay_seconds_from_minutes(card.expected_duration))
    start = getattr(card, "start_time", None)
    if start:
        fields["timestamp"] = start.isoformat() if hasattr(start, "isoformat") else str(start)
    return [dict(fields, train_id=tid) for tid in train_ids]


class RunSolverSkill(BaseDispatchSkill):
    """执行单个求解器技能（L2 Agent专用）"""
    name = "run_solver"

    def execute(self, train_ids, station_codes, delay_injection, optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        accident_card = kwargs.get("accident_card")
        if not accident_card:
            return self._missing_accident_card()

        solver_name = kwargs.get("solver", "fcfs")
        objective = optimization_objective
        time_limit = kwargs.get("time_limit", 120)
        gap = kwargs.get("optimality_gap", 0.05)

        if objective not in ("min_max_delay", "min_total_delay", "min_avg_delay"):
            return DispatchSkillOutput({}, {}, time.time()-start_time, False,
                                       f"不支持的优化目标: {objective}", self.name)

        # 使用现有 SkillRegistry 的 dispatch_solve_skill 执行
        # 先构建 delay_injection
        location_code = getattr(accident_card, 'location_code', "") or ""
        expected_duration = getattr(accident_card, 'expected_duration', None)
        if not expected_duration:
            raise ValueError("缺少延误时间信息，请补充预计延误时长（分钟）")
        affected_train_ids = getattr(accident_card, 'affected_train_ids', None) or []
        try:
            injected = _incident_delays(accident_card, affected_train_ids, location_code)
        except ValueError as exc:
            return DispatchSkillOutput({}, {}, time.time()-start_time, False, str(exc), self.name)
        request_options = {"time_limit": time_limit, "optimality_gap": gap} if solver_name in ('mip', 'hierarchical') else {}

        # 调用 dispatch_solve_skill
        solver = DispatchSolveSkill(self.trains, self.stations)
        solve_result = solver.execute(
            train_ids=affected_train_ids,
            station_codes=[location_code] if location_code else [],
            delay_injection={
                "scenario_type": getattr(accident_card, 'scene_type', 'sudden_failure'),
                "scenario_id": getattr(accident_card, 'scene_id', 'default'),
                "injected_delays": injected,
                "solver_config": {
                    "solver": solver_name,
                    "optimization_objective": objective,
                    **request_options
                }
            },
            optimization_objective=objective
        )

        # 转换为 L2 期望的 Dict 格式
        stats = solve_result.delay_statistics
        try:
            delays = objective_minutes(stats, success=solve_result.success)
        except ValueError as exc:
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={}, computation_time=solve_result.computation_time,
                success=False, message=f"求解结果指标无效: {exc}", skill_name=self.name,
            )
        result = {
            "solver": solver_name,
            "success": solve_result.success,
            **delays,
            "avg_delay_minutes": stats.get("avg_delay_seconds", 0) / 60,
            "solving_time_seconds": round(solve_result.computation_time, 2),
            "affected_trains_count": stats.get("affected_trains_count", len(affected_train_ids)),
            "optimized_schedule": solve_result.optimized_schedule,
            "solver_metadata": solve_result.solver_metadata,
            "error": solve_result.message if not solve_result.success else None
        }
        return DispatchSkillOutput(
            optimized_schedule=result.get("optimized_schedule", {}),
            delay_statistics=result,
            computation_time=time.time() - start_time,
            success=solve_result.success,
            message=f"求解器 {solver_name} 执行完成" if solve_result.success else f"求解失败: {solve_result.message}",
            skill_name=self.name
        )


class SolverRecommendationSkill(BaseDispatchSkill):
    """Run the declared candidate set and select by the requested objective.

    Rule recommendations and configured time estimates are not optimality
    certificates. MIP has a fixed planned order; metadata bounds its claim.
    """
    name = "compare_strategies"

    def _run_actual_comparison(self, train_ids, station_codes, delay_injection, optimization_objective, **kwargs):
        """按目标指标选择成功候选，同分比较总延误。无成功候选时返回 FCFS 兜底。"""
        accident_card = kwargs.get('accident_card')
        if accident_card:
            expected_delay = getattr(accident_card, 'expected_duration', 0)
            affected = getattr(accident_card, 'affected_train_ids', []) or train_ids
            location_code = getattr(accident_card, 'location_code', station_codes[0] if station_codes else '')
            scenario_type = getattr(accident_card, 'scene_type', 'sudden_failure')
            full_delay_injection = {
                "scenario_type": scenario_type,
                "scenario_id": f"exact_{scenario_type}_{expected_delay}",
                "injected_delays": _incident_delays(accident_card, affected, location_code),
                "expected_duration": expected_delay,
            }
        else:
            full_delay_injection = delay_injection

        compare_skill = MultiSolverComparisonSkill(self.trains, self.stations)
        # 显式预算低于比较上限时沿用调用方限制。
        kwargs['strategies'] = kwargs.get('strategies') or ["fcfs", "max-delay-first", "hierarchical", "mip"]
        kwargs['time_budget'] = min(kwargs.get('time_budget', 300), 300)
        output = compare_skill.execute(
            train_ids, station_codes, full_delay_injection,
            optimization_objective=optimization_objective, **kwargs
        )
        # A refused comparison may include successful individual rows for diagnostics.
        stats = output.delay_statistics
        results = stats.get("results", []) if isinstance(stats, dict) else []
        successful = [r for r in results if r.get("success") and not r.get("skipped")]
        if not successful:
            return "fcfs", "无可用候选，FCFS兜底", ["fcfs"], "no_candidate_fallback"
        if not output.success:
            return "fcfs", "候选比较未通过，FCFS兜底", ["fcfs"], "comparison_failed_fallback"

        # Recommendations retain their total-delay tie break and the original pipeline order.
        metric = DELAY_METRICS.get(optimization_objective, "total_delay")
        primary_key = f"{metric}_minutes"
        winner = min(successful, key=lambda row: (row.get(primary_key, 9999), row.get("total_delay_minutes", 9999)))
        best = winner.get("scheduler")
        reasoning = f"小规模候选比较（{len(successful)}个成功结果），按目标推荐: {best}"
        pipeline = [best] + [r.get('scheduler') for r in successful if r.get('scheduler') != best]
        return best, reasoning, pipeline, "comparison"

    @staticmethod
    def _rule_recommendation(
        *, time_budget, time_emergency, objective, is_interval_block, mip_viable, scale_trains, scale_stations
    ):
        """Select a pipeline when comparison is ineligible or fails."""
        tier_fast = DispatchEnvConfig.get("solver_selection.time_tiers.fast.max_seconds", 90)
        if time_budget < time_emergency:
            recommended = "fcfs"
            pipeline = ["fcfs"]
            reasoning = f"时间预算仅{time_budget}秒，按应急预算规则推荐FCFS"

        elif time_budget < tier_fast:
            if objective == "min_max_delay":
                recommended = "max-delay-first"
                pipeline = ["max-delay-first", "fcfs"]
                reasoning = f"时间有限（{time_budget}秒），max-delay-first控制最大延误"
            else:
                recommended = "fcfs"
                pipeline = ["fcfs", "hierarchical"]
                reasoning = f"时间有限（{time_budget}秒），FCFS+Hierarchical快速响应"

        else:
            if is_interval_block:
                # 当前项目策略将封锁候选限制为FCFS，不等同于物理可行性证明。
                recommended = "fcfs"
                pipeline = ["fcfs", "hierarchical"]
                reasoning = f"区间封锁: 按项目策略优先推荐FCFS，备选Hierarchical"

            elif not mip_viable:
                if objective == "min_max_delay":
                    recommended = "max-delay-first"
                    pipeline = ["max-delay-first", "hierarchical", "fcfs"]
                    reasoning = f"大规模（{scale_trains}列×{scale_stations}站）超MIP范围，MDF+Hierarchical"
                else:
                    recommended = "hierarchical"
                    pipeline = ["hierarchical", "fcfs"]
                    reasoning = f"大规模（{scale_trains}列×{scale_stations}站）超MIP范围，Hierarchical为主"

            else:
                recommended = "mip"
                pipeline = ["mip", "hierarchical", "fcfs"]
                if objective == "min_max_delay":
                    reasoning = f"大规模（{scale_trains}列），MIP优化固定顺序模型的最大延误，最优性以实际界限为准，Hierarchical/FCFS兜底"
                else:
                    reasoning = f"规模可控（{scale_trains}列×{scale_stations}站），MIP固定顺序整数优化，核对实际最优性状态，Hierarchical兜底"

        return recommended, reasoning, pipeline

    def execute(self, train_ids, station_codes, delay_injection, optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        accident_card = kwargs.get("accident_card")
        if not accident_card:
            return self._missing_accident_card()

        objective = optimization_objective
        affected_count = len(getattr(accident_card, 'affected_train_ids', None) or [])
        expected_delay = getattr(accident_card, 'expected_duration', None)
        if not expected_delay:
            raise ValueError("缺少延误时间信息，请补充预计延误时长（分钟）")

        scene_category = getattr(accident_card, 'scene_category', '')
        network_snapshot = kwargs.get("network_snapshot")
        time_budget = kwargs.get("time_budget", 120)

        scale_trains = affected_count
        if network_snapshot and hasattr(network_snapshot, 'stations'):
            scale_stations = len(network_snapshot.stations)
        else:
            scale_stations = len(self.stations or [])

        mip_max_t = DispatchEnvConfig.get("solver_selection.hard_constraints.mip_max_trains", 150)
        mip_max_s = DispatchEnvConfig.get("solver_selection.hard_constraints.mip_max_stations", 15)
        mip_viable = scale_trains <= mip_max_t and scale_stations <= mip_max_s
        is_interval_block = (scene_category == "区间封锁")
        small_scale = DispatchEnvConfig.get("solver_selection.scenario_strategies.small.max_affected_trains", 5)
        time_emergency = DispatchEnvConfig.get("solver_selection.time_tiers.emergency.max_seconds", 30)

        source = "rule"
        if scale_trains <= small_scale and time_budget >= time_emergency:
            try:
                recommended, reasoning, pipeline, source = self._run_actual_comparison(
                    train_ids, station_codes, delay_injection, objective, **dict(kwargs, time_budget=time_budget)
                )
            except TimeoutError:
                raise
            except Exception as e:
                source = "rule_after_error"
                logger.error(f"[SolverRecommendationSkill] 小规模候选比较失败: {e}")

        # Legacy small_scale_exact includes comparisons that returned a fallback.
        used_comparison = source not in {"rule", "rule_after_error"}
        if not used_comparison:
            recommended, reasoning, pipeline = self._rule_recommendation(
                time_budget=time_budget, time_emergency=time_emergency, objective=objective,
                is_interval_block=is_interval_block, mip_viable=mip_viable,
                scale_trains=scale_trains, scale_stations=scale_stations,
            )

        simulated_results = []
        solver_profiles = _solver_profiles()
        for s in pipeline:
            profile = solver_profiles.get(s, {})
            simulated_results.append({
                "scheduler": s,
                "recommended": s == recommended,
                "estimated_solving_time_seconds": profile.get("est_time", 5),
                "estimated_quality": profile.get("est_quality", "unknown"),
                "strength": profile.get("strength", "")
            })

        result = {
            "success": True,
            "is_recommendation_only": True,
            "recommendation_source": source,
            "recommended_solver": recommended,
            "execution_pipeline": pipeline,
            "optimization_objective": objective,
            "time_budget_seconds": time_budget,
            "problem_scale_trains": scale_trains,
            "problem_scale_stations": scale_stations,
            "mip_viable": mip_viable,
            "reasoning": reasoning,
            "scenario_analysis": {
                "affected_count": affected_count,
                "expected_delay_minutes": expected_delay,
                "scene_category": scene_category,
                "is_interval_block": is_interval_block,
                "small_scale_exact": used_comparison,
            },
            "simulated_results": simulated_results,
            "comparison_summary": f"推荐: {recommended} | 执行序列: {' -> '.join(pipeline)} | 原因: {reasoning}"
        }

        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=result,
            computation_time=time.time() - start_time,
            success=True,
            message=f"策略推荐: {recommended} | {reasoning}", skill_name=self.name
        )
