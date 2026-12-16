# -*- coding: utf-8 -*-
"""
第四层：程序reflect/Policy裁决、replan反馈与准入后解释。

统一时刻表与指标核对 -> 硬约束验证 -> PolicyEngine ->
未准入返回反馈；准入后调用解释模型并执行有限事实检查。
解释未通过检查时采用程序事实说明，模型评分不改变规则决定。

LLM 在本层的定位：
  - 不是"打分器"（PolicyEngine 已做阈值判断）
  - 而是"调度方案解释专家"——将数值结果转化为调度员可理解和汇报的材料

架构说明（方案A）：
  - L4 接收 L3 的 solver_response（含 comparison_results）
  - 若评估不通过，返回 RollbackFeedback 给 L2，触发重新规划（最多3次迭代）
"""

import logging
import json
from typing import Dict, Any, Optional

from models.workflow_models import EvaluationReport, RollbackFeedback, RankingResult, BaselineMetrics
from railway_agent.prompts.models import PromptContext
from railway_agent.adapters.llm_prompt_adapter import get_llm_prompt_adapter
from railway_agent.adapters.llm_adapter import get_llm_caller
from railway_agent.prompts.prompt_loader import PromptLoader
from railway_agent.policy_engine import PolicyEngine
from config import DispatchEnvConfig
from scheduler_comparison.timetable_metrics import summarize_schedule, METRIC_CONTRACT_VERSION
from railway_agent.rag.evidence import retrieve_context, evidence_prompt, evidence_record
from .l4_grounding import (number, clock, select_schedule, validate_input,
                           render_facts, check_metrics,
                           quality_reference, quality_reference_note)
from .l4_summary import summary_facts, compose_explanation, parse_summary

logger = logging.getLogger(__name__)

# L4 System Prompt 从配置文件加载，实验阶段可直接修改 templates.yaml 调优
L4_SYSTEM_PROMPT = PromptLoader.get_system_prompt("l4_evaluation")

# layer4 fallback 兜底文案单一源（templates.yaml l4_natural_language_plan data 子键读回）
_L4NL = PromptLoader.get_prompt("l4_natural_language_plan")
# RAG 领域知识拼接文案单一源（l4_natural_language_plan.rag_knowledge_texts）；缺名降级空串+告警
_RAG_TEXTS = {k: v for k, v in (_L4NL.get("rag_knowledge_texts") or {}).items() if isinstance(v, str)}
for _k in ("query_base", "query_solver_suffix"):
    if _k not in _RAG_TEXTS:
        logger.warning(f"[L4] 模板缺 rag_knowledge_texts: {_k}")
        _RAG_TEXTS[_k] = ""

class Layer4Evaluation:
    """
    第四层：评估与方案生成层（重构版）

    - 规则使用项目配置，不将其宣称为现行铁路作业标准
    - 支持多方案对比（接收 L3 的 comparison_results 多求解器对比结果）
    - 评估不通过时生成 RollbackFeedback 返回 L2 重新规划
    """

    def __init__(self):
        self.prompt_adapter = get_llm_prompt_adapter()
        self.policy_engine = PolicyEngine()

    def execute(
        self,
        skill_execution_result: Dict[str, Any],
        solver_response: Any,
        enable_rag: bool = True,
        comparison_results: Optional[list] = None,
        generate_explanation: bool = True
    ) -> Dict[str, Any]:
        """
        执行第四层评估

        Args:
            skill_execution_result: 求解执行结果
            solver_response: 求解器响应
            enable_rag: 是否启用分层知识检索
            comparison_results: L2 Agent 的多方案对比结果（可选）
        """
        logger.debug("[L4] 评估与方案生成层")

        # 求解失败：生成默认报告
        if not skill_execution_result.get("success", False):
            logger.warning("[L4] 求解执行失败，生成默认评估报告")
            default_report = self._generate_default_evaluation_report(skill_execution_result, solver_response)
            failure_policy = self.policy_engine.make_decision(is_successful=False)
            feedback = self._build_rollback_feedback(
                failure_policy, skill_execution_result, evaluation_report=default_report)
            failure_detail = skill_execution_result.get('error')
            if failure_detail:
                feedback.rollback_reason = f'{failure_policy.reason}: {str(failure_detail)[:1000]}'
            return {
                "evaluation_report": default_report,
                "ranking_result": None,
                "rollback_feedback": feedback,
                "llm_summary": "求解执行失败，使用默认评估",
                "natural_language_plan": "",
                # 终局安全门(DP-03): 暴露逐轮硬约束验证结果，供 engine 耗尽收口使用
                "validation_result": None,
                "policy_decision": failure_policy.model_dump(mode='json'),
                "explanation_admitted": False,
                "explanation_validation": {"status": "not_generated", "passed": False,
                                           "issues": ["求解失败，未调用解释模型"]},
                "knowledge_context": evidence_record(retrieve_context("L4", "求解失败", enabled=False)),
            }

        # 同一份时刻表用于指标、验证、解释；先reflect/Policy，再生成解释。
        schedule, schedule_conflict = select_schedule(skill_execution_result, solver_response)
        if not isinstance(schedule, dict):
            schedule = {}
        skill_execution_result = dict(skill_execution_result, optimized_schedule=schedule)
        validation_result = validate_input(schedule, schedule_conflict, skill_execution_result.get("solver_metadata"))
        reference = quality_reference(schedule, skill_execution_result.get('solver_metadata') or {}, validation_result)
        evaluation_context = self._build_evaluation_context(
            skill_execution_result, solver_response, comparison_results
        )
        high_speed_metrics = self._calculate_high_speed_metrics(
            skill_execution_result, {"optimized_schedule": schedule}
        )
        evaluation_context.update(
            high_speed_metrics=high_speed_metrics, validation_result=validation_result,
            quality_reference=reference,
            project_constraints={
                "scope": "项目仿真配置，非现行铁路规章认证",
                "headway_seconds": DispatchEnvConfig.headway_time(),
                "min_section_time_ratio": DispatchEnvConfig.min_section_time_ratio(),
                "min_stop_time_seconds": DispatchEnvConfig.get("constraints.min_stop_time"),
                "min_stop_ratio": DispatchEnvConfig.get("constraints.min_stop_ratio"),
                "on_time_threshold_seconds": DispatchEnvConfig.on_time_threshold_seconds(),
                "on_time_operator": "<=",
                "strict_threshold_seconds": DispatchEnvConfig.expert_strict_punctuality_threshold(),
            })
        required_metrics = ('total_delay_minutes', 'max_delay_minutes', 'avg_delay_minutes',
                            'affected_trains_count')
        metric_issues = check_metrics(skill_execution_result, schedule) if validation_result['status'] == 'checked' else []
        evaluation_context['missing_fields'] += metric_issues
        evaluation_context['metric_basis'] = {
            'total_delay_minutes': 'L3全部停站出发延误之和',
            'max_delay_minutes': 'L3停站出发延误最大值',
            'avg_delay_minutes': 'L3提供的平均延误，未转换上游计算口径',
            'on_time_rate': '各列最大出发延误<=项目阈值的列车比例'}
        metrics_complete = all(evaluation_context.get(k) is not None for k in required_metrics) and not metric_issues
        # 此分数是程序准入标志的兼容字段，不再用模型分数批准方案。
        rule_score = 1.0 if (validation_result['is_valid'] and metrics_complete
                             and high_speed_metrics.get('available')) else 0.0
        rule_result = dict(feasibility_score=rule_score, llm_summary="程序reflect检查完成",
                           risk_warnings=validation_result.get('warnings', []) + metric_issues, response_type='rules')
        evaluation_report = self._build_evaluation_report(
            skill_execution_result, solver_response, high_speed_metrics, rule_result
        )
        evaluation_report.constraint_satisfaction = {"project_validation": validation_result['is_valid']}
        evaluation_report.metadata.update(
            missing_fields=evaluation_context['missing_fields'],
            metrics_available=bool(high_speed_metrics.get('available')),
            feasibility_score_source='program_admission_flag',
            validation_result=validation_result, quality_reference=reference)
        policy_decision, validation_result, scene_type = self._make_policy_decision(
            evaluation_report, skill_execution_result, validation_result=validation_result)
        evaluation_report.metadata['scene_type'] = scene_type
        pending = validation_result.get('input_errors', []) + evaluation_context['missing_fields']
        if policy_decision.decision.value != 'accept' and pending:
            policy_decision.reason += '；输入/指标待核对：' + '、'.join(dict.fromkeys(pending))
            policy_decision.suggested_fixes.append('补全并核对列出的原始时刻、指标及校验输入')
        evaluation_context['policy_decision'] = policy_decision.model_dump(mode='json')
        admitted = (evaluation_context['policy_decision']['decision'] == 'accept'
                    and validation_result['is_valid'] and bool(rule_score))
        # 失败仅生成reflect诊断/replan反馈，绝不调用可行方案解释模型。
        knowledge_context = (self._retrieve_evaluation_knowledge(evaluation_context) if admitted and enable_rag
                             else retrieve_context("L4", "", enabled=False))
        evaluation_context['knowledge_context'] = knowledge_context
        if admitted and generate_explanation:
            draft = self._generate_comprehensive_evaluation(evaluation_context, enable_rag=enable_rag)
            llm_result, grounding = compose_explanation(draft, evaluation_context)
            # 基础调整与本次事件的区别由程序展示，不依赖生成说明是否提及。
            note = quality_reference_note(reference)
            if note and note not in llm_result.get('natural_language_plan', ''):
                llm_result['natural_language_plan'] += '\n\n【指标比较口径】\n' + note
        elif admitted:
            grounding = {'passed': True, 'status': 'program_facts', 'issues': []}
            llm_result = render_facts(evaluation_context, admitted=True)
        else:
            grounding = {'passed': False, 'status': 'not_generated',
                         'issues': ['未通过程序规则门，不调用解释模型']}
            llm_result = render_facts(evaluation_context, admitted=False)
        evaluation_report.llm_summary = llm_result.get('llm_summary', '')
        evaluation_report.counterfactual_summary = llm_result.get('comparison_analysis', '')
        evaluation_report.risk_warnings = list(dict.fromkeys(
            evaluation_report.risk_warnings + llm_result.get('risk_warnings', [])))
        evaluation_report.metadata.update(llm_response_type=llm_result.get('response_type'),
                                           explanation_validation=grounding,
                                           explanation_admitted=admitted,
                                           model_route='base' if admitted and generate_explanation else 'not_called')
        rollback_feedback = self._build_rollback_feedback(
            policy_decision, skill_execution_result, validation_result,
            evaluation_report=evaluation_report, scene_type=scene_type)

        # 日志输出
        self._log_evaluation_result(evaluation_report, policy_decision, high_speed_metrics)

        return {
            "evaluation_report": evaluation_report,
            "ranking_result": None,
            "rollback_feedback": rollback_feedback,
            "policy_decision": policy_decision.model_dump(),
            # 终局安全门(DP-03): 暴露逐轮硬约束验证结果，供 engine 耗尽收口使用
            "validation_result": validation_result,
            "llm_summary": evaluation_report.llm_summary,
            "llm_response_type": llm_result.get("response_type", "unknown"),
            "natural_language_plan": llm_result.get("natural_language_plan", ""),
            "comparison_analysis": llm_result.get("comparison_analysis", ""),
            "explanation_validation": grounding,
            "explanation_admitted": admitted,
            "knowledge_context": evidence_record(knowledge_context)
        }

    # ================================================================
    # 核心评估（一次 LLM 调用）
    # ================================================================

    def _build_evaluation_context(
        self,
        skill_execution_result: Dict[str, Any],
        solver_response: Any,
        comparison_results: Optional[list] = None
    ) -> Dict[str, Any]:
        """构建完整的评估上下文（供 LLM 使用）"""
        ctx = {}

        # 基础指标
        ctx["total_delay_minutes"] = number(skill_execution_result.get("total_delay_minutes"))
        ctx["max_delay_minutes"] = number(skill_execution_result.get("max_delay_minutes"))
        ctx["avg_delay_minutes"] = number(skill_execution_result.get("avg_delay_minutes"))
        ctx["affected_trains_count"] = number(skill_execution_result.get("affected_trains_count"))
        ctx["affected_trains"] = skill_execution_result.get("affected_trains", [])
        ctx["solving_time"] = number(skill_execution_result.get("solving_time", skill_execution_result.get("solving_time_seconds")))
        ctx["solver_name"] = skill_execution_result.get("skill_name", "未知")
        ctx["scenario_type"] = skill_execution_result.get("scenario_type", "未知")
        ctx["location"] = skill_execution_result.get("location", "未知位置")

        # 从 solver_response 提取优化后时刻表
        schedule, _ = select_schedule(skill_execution_result, solver_response)

        # 提取受影响列车的具体调整（最多展示 5 列避免 context 过长）
        train_adjustments = {}
        changed_trains = changed_stops = 0
        shown_stops = 0
        for train_id, stops in schedule.items():
            if not isinstance(stops, list):
                continue
            train_stops = []
            for stop in stops:
                if not isinstance(stop, dict):
                    continue
                delay_s = number(stop.get("delay_seconds")) or 0
                if (delay_s > 0 or clock(stop.get('arrival_time')) != clock(stop.get('original_arrival'))
                        or clock(stop.get('departure_time')) != clock(stop.get('original_departure'))):
                    train_stops.append({
                        "station_code": stop.get("station_code", ""),
                        "station_name": stop.get("station_name", ""),
                        "original_arrival": clock(stop.get("original_arrival")),
                        "adjusted_arrival": clock(stop.get("arrival_time")),
                        "original_departure": clock(stop.get("original_departure")),
                        "adjusted_departure": clock(stop.get("departure_time")),
                        "delay_minutes": round(delay_s / 60, 1)
                    })
            if train_stops:
                changed_trains += 1
                changed_stops += len(train_stops)
                if len(train_adjustments) < 5 and shown_stops < 30:
                    train_adjustments[train_id] = train_stops[:30 - shown_stops]
                    shown_stops += len(train_adjustments[train_id])
        ctx["train_adjustments"] = train_adjustments
        ctx['adjustment_coverage'] = dict(shown_trains=len(train_adjustments), shown_stops=shown_stops,
                                         total_changed_trains=changed_trains, total_changed_stops=changed_stops,
                                         truncated=shown_stops < changed_stops)
        ctx['missing_fields'] = [key for key in ('total_delay_minutes', 'max_delay_minutes',
                                'avg_delay_minutes', 'affected_trains_count', 'solving_time') if ctx[key] is None]

        # ── v3.1: 多求解器对比数据（从solver_response.comparison_results提取）──
        comparison_summary = []
        if solver_response or comparison_results:
            comp = (solver_response.get("comparison_results") if isinstance(solver_response, dict)
                    else getattr(solver_response, "comparison_results", None)) or {}
            if hasattr(comp, 'model_dump'):
                comp = comp.model_dump()
            if not isinstance(comp, dict):
                comp = {}
            all_results = comp.get("all_results", [])
            if not all_results and comparison_results:
                all_results = comparison_results
            pareto_names = comp.get("pareto_solvers", []) if isinstance(comp, dict) else getattr(comp, 'pareto_solvers', [])

            for r in all_results:
                s_name = r.get("scheduler", r.get("solver", "unknown"))
                if not r.get("success"):
                    comparison_summary.append({
                        "solver": s_name, "success": False,
                        "error": r.get("error", "unknown"),
                    })
                else:
                    comparison_summary.append({
                        "solver": s_name,
                        "success": True,
                        "total_delay_min": number(r.get("total_delay_minutes")),
                        "max_delay_min": number(r.get("max_delay_minutes")),
                        "avg_delay_min": number(r.get("avg_delay_minutes")),
                        "affected_trains": number(r.get("affected_trains_count")),
                        "time_s": number(r.get("solving_time_seconds")),
                        "is_pareto": s_name in (pareto_names or []),
                        "is_best": s_name == ctx["solver_name"],
                    })

        ctx["has_comparison"] = len(comparison_summary) > 1
        ctx["comparison_summary"] = comparison_summary
        selected = next((c for c in comparison_summary if c.get('success') and c.get('is_best')), None)
        ctx['comparison_differences'] = []
        if selected:
            for other in comparison_summary:
                if other is selected or not other.get('success'):
                    continue
                if all(number(c.get(k)) is not None for c in (selected, other)
                       for k in ('total_delay_min', 'time_s')):
                    ctx['comparison_differences'].append({
                        'selected_solver': selected['solver'], 'other_solver': other['solver'],
                        'total_delay_min_selected_minus_other': selected['total_delay_min'] - other['total_delay_min'],
                        'time_s_selected_minus_other': selected['time_s'] - other['time_s']})
        # 保留兼容旧接口
        if comparison_results:
            ctx["comparison_results"] = comparison_results

        return ctx

    def _retrieve_evaluation_knowledge(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """
        检索 L4 评估相关的领域知识 (Hybrid RAG: 关键词 + 向量混合检索)

        为评估提供:
          - 相关法规标准 (如延误等级定义、准点率标准)
          - 评估指标基准 (如 on_time_threshold=300s)
          - 场景特定的质量要求
          - 历史相似案例的参考结果
        """
        query = _RAG_TEXTS["query_base"].format(
            scene_category=ctx.get("scenario_type", ctx.get("scene_category", "")),
            fault_type=ctx.get("fault_type", ""))
        if ctx.get("solver_name"):
            query += _RAG_TEXTS["query_solver_suffix"].format(solver_name=ctx["solver_name"])
        return retrieve_context("L4", query, ctx)

    def _generate_comprehensive_evaluation(self, ctx: Dict[str, Any], enable_rag: bool = False) -> Dict[str, Any]:
        """
        生成有界摘要；具体时刻、指标及比较明细由程序呈现并校验。
        """
        # 构建 user prompt
        user_content = self._build_evaluation_prompt(ctx)

        knowledge_context = ctx.get("knowledge_context")
        if knowledge_context is None:
            knowledge_context = (self._retrieve_evaluation_knowledge(ctx) if enable_rag
                                 else retrieve_context("L4", "", enabled=False))
        user_content = evidence_prompt(knowledge_context) + "\n\n" + user_content

        # 使用LLM调用生成综合评估
        try:
            llm = get_llm_caller()

            # 方式1：使用 call_with_tools（支持messages参数）
            messages = [
                {"role": "system", "content": L4_SYSTEM_PROMPT},
                {"role": "user", "content": user_content}
            ]
            response = llm.call_with_tools(
                messages=messages,
                max_tokens=DispatchEnvConfig.get("llm_params.evaluation_max_tokens", 1024),
                temperature=DispatchEnvConfig.get("llm_params.evaluation_temperature", 0.3)
            )
            raw = response.get("content", "")

        except TimeoutError:
            raise
        except Exception as e:
            logger.warning(f"[L4] LLM 调用失败（使用call_with_tools）: {e}")
            try:
                # 方式2：回退到传统call方法（使用prompt字符串）
                full_prompt = f"{L4_SYSTEM_PROMPT}\n\n{user_content}"
                response_text, _ = llm.call(
                    prompt=full_prompt,
                    max_tokens=DispatchEnvConfig.get("llm_params.evaluation_max_tokens", 1024),
                    temperature=DispatchEnvConfig.get("llm_params.evaluation_temperature", 0.3)
                )
                raw = response_text
            except TimeoutError:
                raise
            except Exception as e2:
                logger.warning(f"[L4] LLM 调用失败（使用call）: {e2}")
                return {"natural_language_plan": "", "comparison_analysis": "", "response_type": "fallback"}

        if not raw:
            return {"natural_language_plan": "", "comparison_analysis": "", "response_type": "empty"}

        # 解析 LLM 输出（可能是 JSON 也可能是纯文本）
        return parse_summary(raw)

    def _build_evaluation_prompt(self, ctx: Dict[str, Any]) -> str:
        """构建评估 user prompt"""
        # 一份可追溯事实负载；缺值保留null，覆盖范围和验证结果显式提供。
        return ('【已通过程序规则门的项目事实】\n'
                + json.dumps(summary_facts(ctx), ensure_ascii=False, separators=(',', ':'))
                + '\n只生成简短摘要和复核要点；逐车到发变化、指标及比较明细由程序生成。'
                  '只输出overview和review_points两个字段，不复述表格或整份输入。'
                  'overview尽量100字以内，review_points至多3条简短要点。'
                  '摘要不写数字、指标或差值；程序明细会紧随摘要完整展示这些事实。'
                  '中文数量和百分比也属于定量信息，不要换写数字。'
                  '只解释准入状态、基准口径、展示范围与人工复核事项。'
                  '描述对象是本次候选方案，不判断求解器或基准图的兼容性。'
                  '本次只是候选说明，不代表已提交或已发布；必须保留项目内人工确认要求。'
                  '不要使用最优、导致、造成、归因等字样，不补日期、法规、时刻或现场批准。')

    # ================================================================
    # EvaluationReport 构建
    # ================================================================

    def _build_evaluation_report(
        self,
        skill_execution_result: Dict[str, Any],
        solver_response: Any,
        high_speed_metrics: Dict[str, Any],
        llm_result: Dict[str, Any]
    ) -> EvaluationReport:
        """构建 EvaluationReport"""
        total_delay = number(skill_execution_result.get("total_delay_minutes"))
        max_delay = number(skill_execution_result.get("max_delay_minutes"))
        avg_delay = number(skill_execution_result.get("avg_delay_minutes"))
        solving_time = number(skill_execution_result.get("solving_time", skill_execution_result.get("solving_time_seconds")))
        affected_count = number(skill_execution_result.get("affected_trains_count"))

        llm_summary = llm_result.get("llm_summary", "评估完成")
        feasibility_score = llm_result.get("feasibility_score", 0.8)
        risk_warnings = llm_result.get("risk_warnings", [])

        # 安全转换：LLM 可能返回 dict 而非 string（多方案对比场景）
        counterfactual_raw = llm_result.get("comparison_analysis", "")
        if isinstance(counterfactual_raw, dict):
            counterfactual_raw = json.dumps(counterfactual_raw, ensure_ascii=False, indent=2)

        # 【关键修复】优先使用 skill_execution_result 中的 affected_trains_count
        # 原因：_calculate_high_speed_metrics 从 solver_response.schedule 重新计算可能因数据格式问题导致不一致
        l4_affected_count = affected_count
        if l4_affected_count != affected_count:
            logger.debug(f"[L4] affected_trains_count 修正: {affected_count} -> {l4_affected_count}")

        return EvaluationReport(
            solution_id="solution_001",
            is_feasible=float(feasibility_score) >= 0.5,
            total_delay_minutes=total_delay,
            max_delay_minutes=max_delay,
            avg_delay_minutes=avg_delay,
            solving_time_seconds=solving_time,
            affected_trains_count=int(l4_affected_count) if l4_affected_count is not None else None,
            risk_warnings=risk_warnings,
            constraint_satisfaction={},
            llm_summary=llm_summary,
            feasibility_score=float(feasibility_score),
            feasibility_risks=[],
            operational_risks=[],
            human_review_points=[],
            counterfactual_summary=counterfactual_raw,
            why_not_other_solver="",
            confidence=float(feasibility_score),
            baseline_metrics=None,
            on_time_rate=high_speed_metrics.get("on_time_rate", 0.0),
            punctuality_strict=high_speed_metrics.get("punctuality_strict", 0.0),
            delay_std_dev=high_speed_metrics.get("delay_std_dev", 0.0),
            delay_propagation_depth=high_speed_metrics.get("delay_propagation_depth", 0),
            # 【关键修复】delay_propagation_breadth 使用 skill_execution_result 中的 affected_trains_count
            # 保证与求解器输出一致，避免 schedule 数据格式差异导致的不一致
            delay_propagation_breadth=int(l4_affected_count) if l4_affected_count is not None else 0,
            propagation_coefficient=high_speed_metrics.get("propagation_coefficient", 0.0),
            micro_delay_count=high_speed_metrics.get("micro_delay_count", 0),
            small_delay_count=high_speed_metrics.get("small_delay_count", 0),
            medium_delay_count=high_speed_metrics.get("medium_delay_count", 0),
            large_delay_count=high_speed_metrics.get("large_delay_count", 0),
            evaluation_grade=high_speed_metrics.get("evaluation_grade", "unknown"),
            metadata={"llm_response_type": llm_result.get("response_type", "unknown"),
                      "metric_contract_version": METRIC_CONTRACT_VERSION,
                      "grade_definition": "project_configured_grade",
                      "on_time_threshold_seconds": high_speed_metrics.get('on_time_threshold_seconds'),
                      "on_time_operator": "<=",
                      "fixed_population_avg_max_delay_minutes": high_speed_metrics.get('fixed_population_avg_max_delay_minutes')}
        )

    # ================================================================
    # PolicyEngine 决策（保持纯规则）
    # ================================================================

    def _make_policy_decision(self, evaluation_report, skill_execution_result, validation_result=None):
        evaluation_result = {
            "is_feasible": evaluation_report.is_feasible,
            "total_delay_minutes": evaluation_report.total_delay_minutes,
            "max_delay_minutes": evaluation_report.max_delay_minutes,
            "quality_reference": evaluation_report.metadata.get('quality_reference'),
            "feasibility_score": getattr(evaluation_report, 'feasibility_score', 0.8)
        }
        solver_metrics = {"solving_time": skill_execution_result.get("solving_time", 0.0)}
        scene_type = self._infer_scene_type(evaluation_report, skill_execution_result)

        # 【安全修复】调用约束验证器，将结果传入PolicyEngine
        if validation_result is None:
            validation_result = validate_input(skill_execution_result.get('optimized_schedule'), metadata=skill_execution_result.get('solver_metadata'))

        return self.policy_engine.make_decision(
            is_successful=skill_execution_result.get("success", True),
            validation_result=validation_result,
            evaluation_result=evaluation_result,
            solver_metrics=solver_metrics,
            risk_warnings=evaluation_report.risk_warnings,
            llm_suggestion=evaluation_report.llm_summary,
            scene_type=scene_type
        ), validation_result, scene_type

    def _infer_scene_type(self, evaluation_report, skill_execution_result=None):
        # L3实际传入中文scene_category；只映射明确场景，不按延误猜测类别。
        if skill_execution_result:
            mapping = {
                "temporary_speed_limit": "TEMP_SPEED_LIMIT",
                "sudden_failure": "SUDDEN_FAILURE",
                "section_interrupt": "SECTION_INTERRUPT",
                "临时限速": "TEMP_SPEED_LIMIT",
                "突发故障": "SUDDEN_FAILURE",
                "区间封锁": "SECTION_INTERRUPT"
            }
            for key in ('scenario_type', 'scene_category'):
                value = str(skill_execution_result.get(key) or '').strip().lower()
                if value in mapping:
                    return mapping[value]
        return "UNKNOWN"

    def _build_rollback_feedback(self, policy_decision, skill_execution_result=None,
                                 validation_result=None, *, evaluation_report=None,
                                 scene_type=None) -> RollbackFeedback:
        from models.common_enums import PolicyDecisionType
        from .failure_taxonomy import (FAILURE_QUALITY, banned_solvers_for, classify_failure,
                                       decide_action, extract_metric_evidence)

        needs_rerun = (policy_decision.decision == PolicyDecisionType.RERUN)
        reason = policy_decision.reason
        fixes = list(policy_decision.suggested_fixes)

        # ── v4.0: 结构化反馈字段（判据单源见 failure_taxonomy；不做 reason 文本匹配）──
        structured = {}
        thresholds = {}
        if skill_execution_result:
            structured["failed_solver"] = skill_execution_result.get("skill_name", "")
            # 阈值取自 PolicyEngine 实际比较所用的那一份，避免另读 YAML 造成判据漂移
            thresholds = self.policy_engine.scene_thresholds(scene_type or "")
            _max_delay = getattr(evaluation_report, 'max_delay_minutes', None)
            if evaluation_report is not None:
                _max_delay, _ = self.policy_engine.quality_delay(
                    {'max_delay_minutes': _max_delay,
                     'quality_reference': evaluation_report.metadata.get('quality_reference')}, validation_result)
            _feas = getattr(evaluation_report, 'feasibility_score', None)
            failure_type = classify_failure(
                skill_success=skill_execution_result.get("success", True),
                validation_valid=(validation_result or {}).get("is_valid", True),
                max_delay=_max_delay,
                max_delay_threshold=thresholds.get("max_delay_minutes"),
                feasibility_score=_feas,
                min_feasibility_score=thresholds.get("min_feasibility_score"),
            )
            structured["failure_type"] = failure_type
            structured.update(extract_metric_evidence(
                failure_type=failure_type,
                max_delay=_max_delay,
                max_delay_threshold=thresholds.get("max_delay_minutes"),
                feasibility_score=_feas,
                min_feasibility_score=thresholds.get("min_feasibility_score"),
            ))

        solver_name = (skill_execution_result or {}).get("skill_name", "")
        solver_mode = (skill_execution_result or {}).get("solver_mode", "")
        is_already_fcfs = (
            (solver_name and solver_name.lower() == "fcfs")
            or (solver_mode == "fcfs_only")
        )

        # 【安全修复】FALLBACK 也触发重规划，但区分原因：约束违规→强制FCFS，延误/质量→自由选择
        if policy_decision.decision == PolicyDecisionType.FALLBACK:
            if not is_already_fcfs:
                needs_rerun = True
                # FALLBACK 强制重规划但结构化判据未见失败 ⇒ 归质量类，保持 L2 可见反馈不退化
                if not structured.get("failure_type"):
                    structured["failure_type"] = FAILURE_QUALITY

                # 判断 FALLBACK 原因类型
                is_constraint_violation = (
                    validation_result is not None
                    and not validation_result.get("is_valid", True)
                )
                is_severe_risk = any(
                    kw in reason for kw in ["严重风险", "critical", "danger", "约束验证失败"]
                )

                if is_constraint_violation or is_severe_risk:
                    # 安全类 FALLBACK：物理约束违规或严重风险 → 强制 FCFS
                    reason = f"{reason} → 强制切换至FCFS基线方案（安全兜底）"
                    fixes = list(set(fixes + ["强制使用FCFS求解器", "采用保守调度策略"]))
                    logger.info(f"[L4] FALLBACK(安全违规) 触发重规划: solver={solver_name}, 强制FCFS")
                else:
                    # 质量类 FALLBACK：延误过大/可行性评分低 → 重新规划，不强制 FCFS
                    reason = f"{reason} → 触发策略重规划，尝试不同求解器组合"
                    fixes = list(set(fixes + [
                        "尝试不同求解器（MaxDelayFirst/Hierarchical）",
                        "调整优化目标（min_max_delay vs min_total_delay）",
                        "考虑FCFS基线方案作为对比"
                    ]))
                    logger.info(f"[L4] FALLBACK(质量不达标) 触发重规划: solver={solver_name}, 自由选择新策略")

        # action 为 L4 侧建议值（按「尚有轮次」评估）；engine 会按真实 attempt 重算并覆盖
        _ftype = structured.get("failure_type", "")
        action = decide_action(_ftype, attempt=0, max_attempts=2,
                               is_already_fcfs=is_already_fcfs).value
        return RollbackFeedback(
            needs_rerun=needs_rerun,
            rollback_reason=reason,
            suggested_fixes=fixes,
            failure_type=_ftype,
            failed_solver=structured.get("failed_solver", ""),
            failed_metric=structured.get("failed_metric", ""),
            actual_value=structured.get("actual_value", 0.0),
            threshold=structured.get("threshold", 0.0),
            action=action,
            banned_solvers=banned_solvers_for(_ftype, structured.get("failed_solver", "")),
            diagnosis_source="policy_engine",
        )

    def _log_evaluation_result(self, report, policy_decision, metrics):
        if not report:
            return
        logger.info("=" * 50)
        logger.info("【L4评估结果】")
        logger.info(f"  LLM摘要: {report.llm_summary}")
        logger.info(f"  可行性得分: {report.feasibility_score:.2f}")
        logger.info(f"  风险警告: {len(report.risk_warnings)}项")
        logger.info(f"  决策: {policy_decision.decision}")
        logger.info("  高铁专用指标:")
        logger.info("    准点率: %s", f"{report.on_time_rate * 100:.1f}%" if report.on_time_rate is not None else "待确认")
        logger.info("    严格准点率: %s", f"{report.punctuality_strict * 100:.1f}%" if report.punctuality_strict is not None else "待确认")
        logger.info(f"    延误标准差: {report.delay_std_dev:.2f}秒")
        logger.info(f"    传播深度: {report.delay_propagation_depth}站")
        logger.info(f"    传播广度: {report.delay_propagation_breadth}列")
        logger.info(f"    综合评级: {report.evaluation_grade}")
        logger.info("=" * 50)

    def _generate_default_evaluation_report(self, skill_execution_result, solver_response):
        total_delay = number(skill_execution_result.get("total_delay_minutes"))
        max_delay = number(skill_execution_result.get("max_delay_minutes"))
        solving_time = number(skill_execution_result.get("solving_time", skill_execution_result.get("solving_time_seconds")))
        affected = number(skill_execution_result.get("affected_trains_count"))
        return EvaluationReport(
            solution_id="solution_001", is_feasible=False,
            total_delay_minutes=total_delay, max_delay_minutes=max_delay,
            avg_delay_minutes=number(skill_execution_result.get('avg_delay_minutes')),
            solving_time_seconds=solving_time, affected_trains_count=int(affected) if affected is not None else None,
            risk_warnings=["求解执行失败"], constraint_satisfaction={},
            llm_summary="求解失败，建议检查约束条件或使用其他调度器。",
            feasibility_score=0.0, baseline_metrics=None,
            on_time_rate=None, punctuality_strict=None, delay_std_dev=0.0,
            delay_propagation_depth=0, delay_propagation_breadth=0, propagation_coefficient=0.0,
            micro_delay_count=0, small_delay_count=0, medium_delay_count=0, large_delay_count=0,
            evaluation_grade="unknown",
            feasibility_risks=["求解器执行失败"], operational_risks=[], human_review_points=[],
            counterfactual_summary="", why_not_other_solver="", confidence=0.0,
            metadata={"llm_response_type": "default_evaluation", "metrics_available": False,
                      "explanation_admitted": False, "model_route": "not_called",
                      "feasibility_score_source": "program_failed_execution"}
        )

    # ================================================================
    # 高铁专用指标计算（规则，保持不变）
    # ================================================================

    def _calculate_high_speed_metrics(self, skill_execution_result, solver_response):
        try:
            schedule = None
            if solver_response:
                if hasattr(solver_response, 'optimized_schedule'):
                    schedule = solver_response.optimized_schedule
                elif isinstance(solver_response, dict):
                    schedule = solver_response.get('optimized_schedule')
            summary = summarize_schedule(schedule)
            total_trains = summary['total_trains']
            affected_trains = summary['affected_trains_count']
            all_delay_points = [d for row in summary['departure_delays_by_train'].values() for d in row if d > 0]
            on_time_rate = summary['on_time_rate']
            punctuality_strict = summary['punctuality_strict']
            delay_std_dev = summary['delay_variance'] ** 0.5
            max_propagation = summary['propagation_depth']
            propagation_coeff = summary['propagation_coefficient']

            # 【统一】延误分级统计与 config/dispatch_env.yaml 保持一致
            levels = DispatchEnvConfig.delay_levels()
            micro_max = levels.get("micro", {}).get("max_minutes", 5) * 60
            small_max = levels.get("small", {}).get("max_minutes", 30) * 60
            medium_max = levels.get("medium", {}).get("max_minutes", 100) * 60
            micro = sum(1 for d in all_delay_points if 0 < d < micro_max)
            small = sum(1 for d in all_delay_points if micro_max <= d < small_max)
            medium = sum(1 for d in all_delay_points if small_max <= d < medium_max)
            large = sum(1 for d in all_delay_points if d >= medium_max)

            grade = self._calculate_evaluation_grade(
                on_time_rate, punctuality_strict,
                max(all_delay_points) if all_delay_points else 0,
                affected_trains / total_trains if total_trains > 0 else 0,
                propagation_coeff
            )
            return {
                "available": True,
                "metric_contract_version": METRIC_CONTRACT_VERSION,
                "on_time_threshold_seconds": summary['on_time_threshold_seconds'],
                "on_time_operator": "<=", "grade_definition": "project_configured_grade",
                "fixed_population_avg_max_delay_minutes": summary['fixed_population_avg_max_delay_seconds'] / 60,
                "on_time_rate": on_time_rate, "punctuality_strict": punctuality_strict,
                "delay_std_dev": round(delay_std_dev, 2), "delay_propagation_depth": max_propagation,
                "delay_propagation_breadth": affected_trains, "propagation_coefficient": round(propagation_coeff, 3),
                "micro_delay_count": micro, "small_delay_count": small,
                "medium_delay_count": medium, "large_delay_count": large,
                "evaluation_grade": grade, "total_trains": total_trains, "affected_trains": affected_trains,
                "max_delay_seconds": max(all_delay_points) if all_delay_points else 0
            }
        except Exception as e:
            logger.warning(f"[L4] 计算高铁指标失败: {e}")
            return self._get_default_high_speed_metrics()

    def _get_default_high_speed_metrics(self):
        return {
            "available": False, "on_time_rate": None, "punctuality_strict": None, "delay_std_dev": 0.0,
            "delay_propagation_depth": 0, "delay_propagation_breadth": 0, "propagation_coefficient": 0.0,
            "micro_delay_count": 0, "small_delay_count": 0, "medium_delay_count": 0, "large_delay_count": 0,
            "evaluation_grade": "unknown", "total_trains": 0, "affected_trains": 0
        }

    def _calculate_evaluation_grade(self, on_time_rate, punctuality_strict, max_delay, affected_ratio, propagation_coeff):
        """计算综合评级，阈值从配置读取"""
        # 从配置读取评分阈值，确保与 dispatch_env.yaml 单一来源对齐
        grade_config = DispatchEnvConfig.get("evaluation_grade", {})
        on_time_weight = float(grade_config.get("on_time_rate_weight", 30))
        punctuality_weight = float(grade_config.get("punctuality_strict_weight", 25))
        max_delay_weight = float(grade_config.get("max_delay_weight", 20))
        affected_weight = float(grade_config.get("affected_ratio_weight", 15))
        propagation_weight = float(grade_config.get("propagation_weight", 10))
        import math
        weights = [on_time_weight, punctuality_weight, max_delay_weight, affected_weight, propagation_weight]
        if any(not math.isfinite(w) or w < 0 for w in weights):
            return 'unknown'
        for key, default, length in (
                ('max_delay_thresholds', [10, 20, 30], 3),
                ('max_delay_scores', [20, 15, 10, 5], 4),
                ('propagation_thresholds', [0.5, 1.0, 2.0], 3),
                ('propagation_scores', [10, 7, 4, 1], 4),
                ('grade_thresholds', [90, 75, 60], 3)):
            values = grade_config.get(key, default)
            if (not isinstance(values, (list, tuple)) or len(values) != length
                    or any(isinstance(v, bool) or not isinstance(v, (int, float))
                           or not math.isfinite(v) or v < 0 for v in values)):
                return 'unknown'
            if key.endswith('_scores') and (values[0] <= 0 or list(values) != sorted(values, reverse=True)):
                return 'unknown'
            if key.endswith('_thresholds') and list(values) != sorted(values, reverse=(key == 'grade_thresholds')):
                return 'unknown'

        score = 0
        score += on_time_rate * on_time_weight
        score += punctuality_strict * punctuality_weight
        max_min = max_delay / 60
        # 最大延误分级阈值（分钟）
        md_thresholds = grade_config.get("max_delay_thresholds", [10, 20, 30])
        md_scores = grade_config.get("max_delay_scores", [20, 15, 10, 5])
        if max_min < md_thresholds[0]:
            score += md_scores[0] / md_scores[0] * max_delay_weight
        elif max_min < md_thresholds[1]:
            score += md_scores[1] / md_scores[0] * max_delay_weight
        elif max_min < md_thresholds[2]:
            score += md_scores[2] / md_scores[0] * max_delay_weight
        else:
            score += md_scores[3] / md_scores[0] * max_delay_weight
        score += (1 - affected_ratio) * affected_weight
        # 传播系数分级阈值
        prop_thresholds = grade_config.get("propagation_thresholds", [0.5, 1.0, 2.0])
        prop_scores = grade_config.get("propagation_scores", [10, 7, 4, 1])
        if propagation_coeff < prop_thresholds[0]:
            score += prop_scores[0] / prop_scores[0] * propagation_weight
        elif propagation_coeff < prop_thresholds[1]:
            score += prop_scores[1] / prop_scores[0] * propagation_weight
        elif propagation_coeff < prop_thresholds[2]:
            score += prop_scores[2] / prop_scores[0] * propagation_weight
        else:
            score += prop_scores[3] / prop_scores[0] * propagation_weight

        total_weight = on_time_weight + punctuality_weight + max_delay_weight + affected_weight + propagation_weight
        if total_weight <= 0:
            return 'unknown'
        score = score / total_weight * 100
        grade_thresholds = grade_config.get("grade_thresholds", [90, 75, 60])
        if score >= grade_thresholds[0]:
            return "A"
        elif score >= grade_thresholds[1]:
            return "B"
        elif score >= grade_thresholds[2]:
            return "C"
        return "D"



