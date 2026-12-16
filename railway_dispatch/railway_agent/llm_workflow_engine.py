# -*- coding: utf-8 -*-
"""
LLM驱动的工作流引擎模块（方案A：规划-执行分离）
基于适配器模式的重构版本

架构说明（4层 + SnapshotBuilder）：
- L1: 数据建模层 - Layer1DataModeling（构建 AccidentCard）
- SnapshotBuilder：构建 NetworkSnapshot（在 L1 完成后调用）
- L2: 规划决策层 - Layer2Planner（方案A：仅做规划决策，不直接执行求解器）
- L3: 统一执行层 - Layer3Scheduler（根据规模自动选择执行策略）
- L4: 评估反馈层 - Layer4Evaluation（评估不通过时触发 L2 重规划，最多3次迭代）

标准流程：
  用户输入 -> L1 (AccidentCard) -> SnapshotBuilder (NetworkSnapshot) -> L2 (planner_decision)
    -> L3 (统一执行: 小规模全面对比 / 大规模子集 / 紧急仅FCFS)
    -> L4 (评估)
      -> 通过: 输出方案
      -> 不通过: RollbackFeedback -> L2 (重新规划)

设计要点：
- SnapshotBuilder 为唯一构建 NetworkSnapshot 的入口
- L1 只负责数据建模（AccidentCard），不构建 NetworkSnapshot
- L2 仅输出 planner_decision（含 preferred_solver、optimization_objective、agent_reasoning）
- L3 统一执行，不受 agent_executed_solve 控制，始终执行
- L4 评估不合格时触发反射重规划，最多3次迭代
- 消除 NetworkSnapshot 的重复构建
- 命名统一：使用 scheduler/调度器，不再混用 solver/求解器
"""


from typing import Dict, Any, Optional, List
import logging
import time
from datetime import datetime
from threading import Lock

from models.workflow_models import WorkflowResult, SolverResult
from railway_agent.workflow import (
    Layer1DataModeling,
    Layer2Planner,
    Layer3Scheduler,
    Layer4Evaluation
)
from railway_agent.snapshot_builder import SnapshotBuilder
from railway_agent.workflow.dispatch_rules import (
    apply_requested_objective, assess_iteration, build_canonical_request, build_feedback, is_admitted,
    iteration_is_valid_feasible, iteration_policy_decision, select_admitted_index,
    select_best_iteration, terminal_schedule_ready,
)
from models.data_loader import get_trains_pydantic, get_stations_pydantic
from config import DispatchEnvConfig
from railway_agent.prompts.prompt_loader import PromptLoader
from railway_agent.request_budget import check_budget, workflow_budget

logger = logging.getLogger(__name__)

# 用户可见文案单一源（templates.yaml llm_adapter.engine_messages；该段为 PromptLoader-only，
# 无 template_type，被 PromptManager 整段跳过）；缺名降级空串+告警
_ENG_MSG = {k: v for k, v in
            ((PromptLoader.get_prompt("llm_adapter") or {}).get("engine_messages") or {}).items()
            if isinstance(v, str)}
for _k in ("incomplete_message_prefix",):
    if _k not in _ENG_MSG:
        logger.warning(f"[Engine] 模板缺 engine_messages: {_k}")
        _ENG_MSG[_k] = ""


class LLMWorkflowEngine:
    """
    LLM 工作流引擎（ARDO 反射编排版）

    主入口 execute_full_workflow：L1(建卡/补全) -> L2(ReAct 规划) -> L3(调度求解) -> L4(评估/PolicyEngine)
    自适应反射迭代 L2→L3→L4，最多 ardo_max_attempts 轮；无轮被 PE ACCEPT 时走终局安全门
    （terminal-FCFS仍须经Policy准入，否则拒绝）。策略与迭代权重自 DispatchEnvConfig 读取。

    多轮信息补全由上层 LLMAgent（SessionManager + L1 跨轮合并）承担，本类不再内置对话状态机。
    """

    def __init__(self):
        """初始化工作流引擎"""
        self.layer1 = Layer1DataModeling()
        self.layer3 = Layer3Scheduler()
        self.layer4 = Layer4Evaluation()

        # 数据加载 - 唯一形状：Pydantic（L2 工具面与 L3 调度器共用同一份）
        self.trains_pydantic = get_trains_pydantic()
        self.stations_pydantic = get_stations_pydantic()

        # L2 Agent 需要列车和车站数据来执行工具调用（技能表由 L2 自持构建，数据源即此处传入）
        self.layer2 = Layer2Planner(
            trains=self.trains_pydantic,
            stations=self.stations_pydantic
        )

    @workflow_budget
    def execute_full_workflow(
        self,
        user_input: str,
        canonical_request: Optional[Any] = None,
        enable_rag: bool = True,
        time_budget_seconds: Optional[float] = None,
        previous_accident_card: Optional[Any] = None,
        stream_callback: Optional[callable] = None,
        optimization_objective: Optional[str] = None,
        progress_callback=None
    ) -> WorkflowResult:
        """
        执行完整工作流（自适应反射架构：L1 -> L2 -> L3 -> L4 -> [反射 -> 重规划]）

        行业最佳实践融合：
        - ReAct 循环：Agent 在 L2 可基于反馈重新推理
        - Reflection 模式：L4 评估不合格时触发 L2 重规划
        - 轮次上限由 agent_workflow.ardo_max_attempts 配置
        - 自动选择最优迭代结果返回

        Args:
            user_input: 用户输入
            canonical_request: L0预处理结果（可选）
            enable_rag: 是否启用RAG
            time_budget_seconds: 全局时间预算（秒），None表示无限制
            previous_accident_card: 上一轮提取的部分事故卡片（用于多轮信息补全）

        Returns:
            WorkflowResult: 工作流结果
        """
        knowledge_contexts = {}
        fact_evidence = None
        # Keep the public timestamp in epoch seconds. Durations use a monotonic clock.
        started = time.monotonic()
        perf_timings = {"workflow_start": time.time()}

        def progress(stage, status, message, attempt=None):
            if progress_callback:
                try:
                    progress_callback({'stage': stage, 'status': status, 'message': message,
                                       'attempt': attempt})
                except Exception:
                    logger.warning('工作流进度回调失败', exc_info=True)
                # A callback can cancel the request while the stage is being announced.
                check_budget(f"{stage}进度通知后")

        try:
            if optimization_objective is not None and optimization_objective not in (
                    'min_total_delay', 'min_max_delay', 'min_avg_delay'):
                raise ValueError('不支持的优化目标')
            # 步骤1：L1 - 数据建模层
            check_budget("L1数据建模层")
            progress('L1', 'running', '正在核对事件、位置和列车信息')
            logger.debug("========== 步骤1：L1 数据建模层 ==========")
            t_l1_start = time.monotonic()
            l1_result = self.layer1.execute(
                user_input=user_input,
                canonical_request=canonical_request,
                enable_rag=enable_rag,
                previous_accident_card=previous_accident_card,
                stream_callback=stream_callback
            )
            knowledge_contexts["L1"] = l1_result.get("knowledge_context", {})
            check_budget('L1完成')
            progress('L1', 'completed', '事件信息核对完成')
            fact_evidence = l1_result.get("fact_evidence")
            t_l1_end = time.monotonic()
            perf_timings["l1_seconds"] = round(t_l1_end - t_l1_start, 3)
            logger.info(f"[Perf] L1 数据建模耗时: {perf_timings['l1_seconds']:.3f}s")

            accident_card = l1_result.get("accident_card")
            if accident_card is None:
                raise ValueError("L1 未返回 accident_card")

            # 检查是否可以进入求解
            if not getattr(accident_card, 'is_complete', False):
                missing = getattr(accident_card, 'missing_fields', [])
                logger.debug(f"信息不完整，无法求解: {missing}")
                return self._build_incomplete_result(
                    user_input,
                    accident_card,
                    missing,
                    l1_result=l1_result
                )

            # ========== 步骤1.5：构建 NetworkSnapshot ==========
            check_budget("SnapshotBuilder")
            network_snapshot = None
            t_snapshot_start = time.monotonic()
            try:
                canonical_request = self._build_canonical_request(accident_card, user_input)
                network_snapshot = SnapshotBuilder.build_with_fallback(canonical_request)
                if network_snapshot is None:
                    raise ValueError('显式快照构建返回空结果')
                else:
                    logger.info(
                        f"[Snapshot] 构建成功: 候选列车 {len(network_snapshot.candidate_train_ids)} 列, "
                        f"走廊 {network_snapshot.solving_window.get('observation_corridor', 'N/A')}"
                    )
            except TimeoutError:
                raise
            except Exception as e:
                return WorkflowResult(success=False, message='局部及全量快照均不可用，需人工核对', error=str(e),
                                      debug_trace={'failure_stage': 'snapshot', 'reason': str(e),
                                                   'accident_card': accident_card.model_dump(mode='json'),
                                                   'knowledge_contexts': knowledge_contexts, 'fact_evidence': fact_evidence})
            perf_timings["snapshot_seconds"] = round(time.monotonic() - t_snapshot_start, 3)
            logger.info(f"[Perf] SnapshotBuilder 耗时: {perf_timings['snapshot_seconds']:.3f}s")

            iteration_results, iteration_timings, ardo_diagnosis = self._run_iterations(
                accident_card, network_snapshot, enable_rag=enable_rag, objective=optimization_objective,
                knowledge_contexts=knowledge_contexts, progress=progress)
            if not iteration_results:
                return self._build_error_result("ARDO 未产生任何迭代结果", knowledge_contexts=knowledge_contexts,
                                                fact_evidence=fact_evidence)

            last_plan = iteration_results[-1]["l2_result"].get("planner_decision") or {}
            objective = last_plan.get("optimization_objective", "min_total_delay")
            best_attempt = select_admitted_index(
                iteration_results, objective=objective, admitted=self._admitted,
                choose_best=self._select_best_iteration)
            if best_attempt is None:
                check_budget('终端FCFS开始')
                progress('fallback', 'running', '原候选未获准入，正在计算和检查终端FCFS')
                return self._run_terminal_fcfs_fallback(
                    accident_card, network_snapshot, objective,
                    user_input, l1_result, perf_timings, enable_rag=enable_rag)

            final_source = "accept"
            best = iteration_results[best_attempt]
            logger.info(f"[ARDO] 共 {len(iteration_results)} 次尝试, 终局来源={final_source}, "
                        f"选择轮次 {best_attempt + 1}")

            perf_timings["workflow_total_seconds"] = round(time.monotonic() - started, 3)
            perf_timings["attempt_timings"] = iteration_timings
            perf_timings["total_attempts"] = len(iteration_results)
            perf_timings["final_source"] = final_source
            perf_timings["ardo_diagnosis"] = ardo_diagnosis
            logger.info(f"[Perf] 工作流总耗时: {perf_timings['workflow_total_seconds']:.3f}s")

            result = self._build_success_result(
                user_input=user_input,
                accident_card=accident_card,
                l1_result=l1_result,
                l2_result=best["l2_result"],
                l3_result=best["l3_result"],
                l4_result=best["l4_result"],
                iteration_count=len(iteration_results),
                best_iteration=best_attempt + 1,
                network_snapshot=network_snapshot,
                perf_timings=perf_timings
            )
            return result

        except TimeoutError as e:
            logger.warning(f"工作流全局超时: {e}")
            return WorkflowResult(
                success=False,
                message="调度超时，请查看服务日志",
                error=str(e),
                debug_trace={"error": str(e), "timeout": True,
                             "knowledge_contexts": knowledge_contexts, "fact_evidence": fact_evidence}
            )
        except Exception as e:
            logger.error(f"工作流执行失败: {e}", exc_info=True)
            from railway_agent.adapters.errors import LoRAUnavailableError
            public_message = ("L1 LoRA 适配器不可用，请检查适配器路径及加载日志"
                              if isinstance(e, LoRAUnavailableError)
                              else "工作流执行失败，请查看服务日志")
            return self._build_error_result(str(e), public_message=public_message,
                                            knowledge_contexts=knowledge_contexts, fact_evidence=fact_evidence)

    def _run_iterations(self, card, snapshot, *, enable_rag, objective, knowledge_contexts, progress):
        """Keep one history entry per completed round, including final feedback."""
        limit = DispatchEnvConfig.get("agent_workflow.ardo_max_attempts", 3)
        history, timings, diagnoses = [], [], []
        feedback = None
        for attempt in range(limit):
            check_budget(f"ARDO attempt {attempt + 1}")
            logger.info("[ARDO] attempt %d/%d", attempt + 1, limit)
            record, timing = self._execute_iteration(
                card, snapshot, number=attempt + 1, previous_feedback=feedback,
                enable_rag=enable_rag, objective=objective, knowledge_contexts=knowledge_contexts,
                progress=progress)
            history.append(record)
            timings.append(timing)
            feedback, replan = assess_iteration(
                record["l4_result"], attempt, limit, feedback=self._build_feedback_dict)
            if feedback:
                diagnoses.append(feedback)
            if not replan:
                break
            logger.info("[ARDO] L4 -> L2 (%d -> %d): %.150s", attempt + 1, attempt + 2,
                        (feedback or {}).get("rollback_reason", ""))
        return history, timings, diagnoses

    def _execute_iteration(self, card, snapshot, *, number, previous_feedback, enable_rag,
                           objective, knowledge_contexts, progress):
        """Execute one synchronous L2–L4 round. Preserve evidence even on partial failure."""
        started = time.monotonic()
        timing = {"attempt": number}

        def stage(name, execute, running, completed, **inputs):
            check_budget(f"{name} attempt {number}")
            progress(name, "running", running, number)
            stage_start = time.monotonic()
            result = execute(enable_rag=enable_rag, **inputs)
            knowledge_contexts[name] = result.get("knowledge_context", {})
            check_budget(f"{name}完成")
            progress(name, "completed", completed, number)
            elapsed = round(time.monotonic() - stage_start, 3)
            timing[f"{name.lower()}_seconds"] = elapsed
            logger.info("[Perf] %s 耗时: %.3fs", name, elapsed)
            return result

        l2 = stage("L2", self.layer2.execute, "正在查询项目依据并制定求解策略", "求解策略已形成",
                   accident_card=card, previous_feedback=previous_feedback, network_snapshot=snapshot)
        l2 = apply_requested_objective(l2, objective)
        plan = l2.get("planner_decision", {})
        l3 = stage("L3", self.layer3.execute, "正在计算候选调度方案", "候选方案计算完成，等待准入检查",
                   accident_card=card, trains=self.trains_pydantic, stations=self.stations_pydantic,
                   planner_decision=plan, network_snapshot=snapshot)
        l4 = stage("L4", self.layer4.execute, "正在检查约束、准入条件和方案说明", "本轮方案检查完成",
                   skill_execution_result=l3["skill_execution_result"], solver_response=l3.get("solver_response"))
        timing["attempt_total_seconds"] = round(time.monotonic() - started, 3)
        return {"iteration": number, "l2_result": l2, "l3_result": l3, "l4_result": l4}, timing

    _build_feedback_dict = staticmethod(build_feedback)

    def execute_layer1(
        self,
        user_input: str,
        canonical_request: Optional[Any] = None,
        enable_rag: bool = True
    ) -> Dict[str, Any]:
        """仅执行L1层"""
        return self.layer1.execute(
            user_input=user_input,
            canonical_request=canonical_request,
            enable_rag=enable_rag
        )

    def execute_layer2(
        self,
        accident_card,
        previous_feedback: Optional[Dict[str, Any]] = None,
        network_snapshot: Optional[Any] = None,
        enable_rag: bool = True
    ) -> Dict[str, Any]:
        """仅执行L2层"""
        return self.layer2.execute(
            accident_card=accident_card,
            previous_feedback=previous_feedback,
            network_snapshot=network_snapshot,
            enable_rag=enable_rag
        )

    def execute_layer3(
        self,
        accident_card,
        planner_decision: Optional[Dict[str, Any]] = None,
        trains: Optional[List[Any]] = None,
        stations: Optional[List[Any]] = None,
        network_snapshot: Optional[Any] = None,
        enable_rag: bool = True
    ) -> Dict[str, Any]:
        """仅执行L3层 (v5.0: 纯执行者, 无自主逻辑)"""
        if trains is None:
            trains = self.trains_pydantic
        if stations is None:
            stations = self.stations_pydantic

        return self.layer3.execute(
            accident_card=accident_card,
            trains=trains,
            stations=stations,
            planner_decision=planner_decision,
            network_snapshot=network_snapshot,
            enable_rag=enable_rag
        )

    def execute_layer4(
        self,
        skill_execution_result: Dict[str, Any],
        solver_response: Any,
        enable_rag: bool = True
    ) -> Dict[str, Any]:
        """仅执行L4层"""
        return self.layer4.execute(
            skill_execution_result=skill_execution_result,
            solver_response=solver_response,
            enable_rag=enable_rag
        )

    _select_best_iteration = staticmethod(select_best_iteration)

    # ================================================================
    # 终局安全门（Exp3 fail-closed / Exp4-A3 语义 → 产品，DP-03）
    # ================================================================

    _iter_policy_decision = staticmethod(iteration_policy_decision)

    _iter_is_valid_feasible = staticmethod(iteration_is_valid_feasible)

    def _admitted(self, iteration):
        return is_admitted(iteration, self._iter_policy_decision, self._iter_is_valid_feasible)

    def _run_terminal_fcfs_fallback(
        self,
        accident_card,
        network_snapshot,
        objective: str,
        user_input: str,
        l1_result: Dict[str, Any],
        perf_timings: Dict[str, Any],
        enable_rag: bool = True
    ) -> WorkflowResult:
        """ARDO耗尽时尝试终端FCFS；同样要求硬约束及Policy准入。
        未通过同一L4规则门时返回success=False，不生成可行方案解释。"""
        l3_res = {}
        l4_res = {}

        def refuse(reason, detail=""):
            result = self._build_terminal_refusal(reason, detail)
            result.debug_trace["knowledge_contexts"] = {
                "L1": l1_result.get("knowledge_context", {}),
                "L3": l3_res.get("knowledge_context", {})}
            result.debug_trace["fact_evidence"] = l1_result.get("fact_evidence")
            result.debug_trace['policy_decision'] = l4_res.get('policy_decision')
            result.debug_trace['validation_result'] = l4_res.get('validation_result')
            return result

        try:
            l3_res = self.layer3.execute(
                accident_card=accident_card,
                trains=self.trains_pydantic,
                stations=self.stations_pydantic,
                planner_decision={},  # L3 空推荐 → 内置 FCFS 安全基线单路径
                network_snapshot=network_snapshot,
                enable_rag=enable_rag
            )
        except TimeoutError:
            raise
        except Exception as e:
            logger.error(f"[ARDO] 终端FCFS执行异常: {e}")
            return refuse("terminal_fcfs_error", str(e))

        check_budget("终端FCFS求解完成")
        if not terminal_schedule_ready(l3_res):
            return refuse(
                "terminal_fcfs_failed", str((l3_res or {}).get("message", "无调度结果")))

        # 终端FCFS仍经过同一L4 reflect/Policy门，不以硬约束通过绕过准入。
        try:
            l4_res = self.layer4.execute(
                l3_res['skill_execution_result'], l3_res.get('solver_response'), enable_rag=enable_rag)
        except TimeoutError:
            raise
        except Exception as e:
            logger.error(f"[ARDO] 终端FCFS验证异常: {e}")
            return refuse("terminal_fcfs_validation_error", str(e))
        check_budget("终端FCFS验证完成")
        terminal = {'l3_result': l3_res, 'l4_result': l4_res}
        if not self._admitted(terminal):
            return refuse('terminal_fcfs_policy_rejected', (l4_res.get('policy_decision') or {}).get('reason', '未通过规则门'))
        wf = self._build_success_result(
            user_input=user_input,
            accident_card=accident_card,
            l1_result=l1_result,
            l2_result={},
            l3_result=l3_res,
            l4_result=l4_res,
            iteration_count=0,
            best_iteration=0,
            network_snapshot=network_snapshot,
            perf_timings=perf_timings
        )
        wf.message = "ARDO 原候选未获准入；终端FCFS通过本次项目硬约束及PolicyEngine准入，供人工复核"
        try:
            from models.workflow_models import ValidationReport
            wf.validation_report = ValidationReport(
                is_valid=True,
                issues=[],
                passed_rules=[])
        except Exception:
            pass
        wf.metadata = dict(wf.metadata or {})
        wf.metadata["final_source"] = "terminal_fcfs_policy_accepted"
        return wf

    @staticmethod
    def _build_terminal_refusal(reason: str, detail: str = "") -> WorkflowResult:
        """安全拒绝：未获得经验证方案时不得以 success=True 输出被拒/无效方案。"""
        logger.error(f"[ARDO] 终局安全拒绝: {reason} detail={detail}")
        return WorkflowResult(
            success=False,
            error=reason,
            message="本次结果未通过项目约束验证及规则准入，不作为可执行方案输出；请核对输入、适用约束和求解设置。",
            debug_trace={"final_source": "refused", "reason": reason, "detail": detail}
        )

    def _build_success_result(
        self,
        user_input: str,
        accident_card,
        l1_result: Dict[str, Any],
        l2_result: Dict[str, Any],
        l3_result: Dict[str, Any],
        l4_result: Dict[str, Any],
        iteration_count: int = 1,
        best_iteration: int = 1,
        network_snapshot: Optional[Any] = None,
        perf_timings: Optional[Dict[str, Any]] = None
    ) -> WorkflowResult:
        """构建成功结果"""
        candidate = {'l3_result': l3_result, 'l4_result': l4_result}
        if not self._admitted(candidate):
            return self._build_terminal_refusal('result_not_policy_admitted')
        # 从 L2 结果提取 planner_decision
        planner_decision = l2_result.get("planner_decision", {})

        # 处理 solver_response 转换为 SolverResult
        solver_response = l3_result.get("solver_response")
        solver_result = None
        if solver_response:
            schedule = solver_response.get("optimized_schedule", {})
            if not schedule:
                schedule = {}
            solver_result = SolverResult(
                success=solver_response.get("success", True),
                schedule=schedule,
                metrics=solver_response.get("metrics", {}),
                solving_time_seconds=solver_response.get("solving_time_seconds", 0.0),
                solver_type=solver_response.get("solver_type", "unknown"),
                error_message=solver_response.get("error")
            )

        # 处理 evaluation_report、structured_output 和 rollback_feedback
        evaluation_report = l4_result.get("evaluation_report")
        rollback_feedback = l4_result.get("rollback_feedback")
        structured_output = l4_result.get("structured_output")

        # 将 dict 转换为 Pydantic 对象（避免前向引用解析失败）
        if isinstance(evaluation_report, dict):
            try:
                from models.workflow_models import EvaluationReport
                evaluation_report = EvaluationReport(**evaluation_report)
            except Exception:
                evaluation_report = None
        if isinstance(rollback_feedback, dict):
            try:
                from models.workflow_models import RollbackFeedback
                rollback_feedback = RollbackFeedback(**rollback_feedback)
            except Exception:
                rollback_feedback = None
        if hasattr(rollback_feedback, 'model_dump'):
            rollback_feedback = rollback_feedback.model_dump(mode='json')
        if hasattr(structured_output, 'model_dump'):
            structured_output = structured_output.model_dump(mode='json')

        # L4案例自动入库（失败不影响主流程）
        try:
            from railway_agent.case_manager import CaseManager
            case_mgr = CaseManager()
            admitted, case_reason = case_mgr.attempt_admit_case(
                accident_card=accident_card,
                network_snapshot=network_snapshot,
                l2_result=l2_result,
                l3_result=l3_result,
                l4_result=l4_result,
                iteration_count=iteration_count,
                best_iteration=best_iteration
            )
            if admitted:
                logger.info(f"[WorkflowEngine] L4案例入库成功: {case_reason}")
            else:
                logger.debug(f"[WorkflowEngine] L4案例未入库: {case_reason}")
        except Exception as e:
            logger.warning(f"[WorkflowEngine] L4案例入库钩子异常: {e}")

        return WorkflowResult(
            success=True,
            scene_spec=None,
            task_plan=None,
            solver_result=solver_result,
            evaluation_report=l4_result.get("evaluation_report"),
            ranking_result=l4_result.get("ranking_result"),
            structured_output=structured_output,
            rollback_feedback=rollback_feedback,
            message=f"调度完成: {l4_result.get('policy_decision', {}).get('reason', '') if isinstance(l4_result.get('policy_decision'), dict) else '调度完成'}",
            debug_trace={
                "user_input": user_input,
                "accident_card": accident_card.model_dump(mode='json') if accident_card and hasattr(accident_card, 'model_dump') else accident_card,
                "decision_tier": planner_decision.get("decision_tier", "unknown") if isinstance(planner_decision, dict) else "unknown",
                "skill_dispatch": l2_result.get("skill_dispatch", {}),
                "planner_tool_evidence": l2_result.get('tool_evidence', {}),
                "solver_result": l3_result.get("skill_execution_result", {}),
                "comparison_results": l3_result.get("solver_response", {}).get("comparison_results"),
                "evaluation_report": l4_result.get("evaluation_report").model_dump(mode='json') if l4_result.get("evaluation_report") and hasattr(l4_result.get("evaluation_report"), 'model_dump') else l4_result.get("evaluation_report"),
                "policy_decision": l4_result.get("policy_decision"),
                "llm_summary": l4_result.get("llm_summary", ""),
                "natural_language_plan": l4_result.get("natural_language_plan", ""),
                "dispatcher_operations": l1_result.get("dispatcher_operations", {}),
                "fact_evidence": l1_result.get("fact_evidence"),
                "knowledge_contexts": {layer: result.get("knowledge_context", {})
                                       for layer, result in (("L1", l1_result), ("L2", l2_result),
                                                             ("L3", l3_result), ("L4", l4_result))},
                "reflection_info": {
                    "total_iterations": iteration_count,
                    "best_iteration": best_iteration,
                    "architecture": "Adaptive Reflective Dispatch Orchestrator (ARDO)"
                },
                "snapshot_info": {
                    "used": network_snapshot is not None,
                    "candidate_train_count": len(network_snapshot.candidate_train_ids) if network_snapshot and hasattr(network_snapshot, 'candidate_train_ids') else 0,
                    "observation_corridor": network_snapshot.solving_window.get('observation_corridor') if network_snapshot and hasattr(network_snapshot, 'solving_window') else None
                },
                "performance": perf_timings or {}
            }
        )

    # ================================================================
    # Snapshot 辅助方法
    # ================================================================

    _build_canonical_request = staticmethod(build_canonical_request)

    def _build_incomplete_result(
        self,
        user_input: str,
        accident_card,
        missing_info: List[str],
        l1_result: Optional[Dict[str, Any]] = None
    ) -> WorkflowResult:
        """构建信息不完整结果"""
        card_data = accident_card.model_dump(mode='json') if accident_card and hasattr(accident_card, 'model_dump') else str(accident_card)
        clarification = getattr(accident_card, 'clarification_question', '') or ''
        return WorkflowResult(
            success=False,
            message=clarification if clarification else
            _ENG_MSG["incomplete_message_prefix"].format(missing=", ".join(missing_info)),
            debug_trace={
                "user_input": user_input,
                "accident_card": card_data,
                "missing_info": missing_info,
                "clarification_question": clarification,
                "knowledge_contexts": {"L1": (l1_result or {}).get("knowledge_context", {})},
                "fact_evidence": (l1_result or {}).get("fact_evidence")
            }
        )

    def _build_error_result(self, error_message: str, public_message: Optional[str] = None,
                            knowledge_contexts: Optional[Dict[str, Any]] = None,
                            fact_evidence: Optional[Dict[str, Any]] = None) -> WorkflowResult:
        """构建错误结果"""
        return WorkflowResult(
            success=False,
            message=public_message or f"工作流执行失败: {error_message}",
            error=error_message,
            debug_trace={
                "error": error_message,
                "knowledge_contexts": knowledge_contexts or {},
                "fact_evidence": fact_evidence,
            }
        )


# ============== 便捷接口 ==============

_workflow_engine_instance = None
_workflow_engine_lock = Lock()

def create_workflow_engine() -> LLMWorkflowEngine:
    global _workflow_engine_instance
    if _workflow_engine_instance is None:
        with _workflow_engine_lock:
            if _workflow_engine_instance is None:
                _workflow_engine_instance = LLMWorkflowEngine()
                logger.info("[WorkflowEngine] 已初始化 (单例)")
    return _workflow_engine_instance


# 导出LLMCaller
from .adapters.llm_adapter import LLMCaller, get_llm_caller
