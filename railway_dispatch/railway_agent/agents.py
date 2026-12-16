# -*- coding: utf-8 -*-
"""
统一LLM驱动架构 Agent 模块（方案A：规划-执行分离）

架构说明：
- 移除RuleAgent，统一使用LLM驱动的工作流
- 支持两种LLM调用方式：
  1. API调用阿里云模型（DashScope）
  2. 调用微调后的本地模型
- 内部使用完整L1-L4工作流
- L2仅做规划决策（planner_decision），求解执行统一移交L3
- L3根据场景规模自动选择执行策略（小规模全面对比/大规模子集/紧急仅FCFS）
"""


from typing import Dict, Any, List, Optional
from dataclasses import dataclass
import json
import time
import math
import re
import logging
from copy import deepcopy
from collections import OrderedDict
from threading import RLock, Lock, TIMEOUT_MAX
from config import DispatchEnvConfig

from .adapters.skill_registry import READ_ONLY_TOOL_NAMES, SkillRegistry, get_skill_registry
from .adapters.skills import DispatchSkillOutput
from .adapters.tool_protocol import normalize_tool_response, read_tool_result, validate_tool_arguments
from .adapters.errors import QACitationError
from .workflow.intent_router import IntentRouter
from .dispatch_answer import dispatch_answer
from .session_manager import get_session_manager
from railway_agent.prompts.prompt_loader import PromptLoader
from railway_agent.request_budget import check_budget, current_budget, inference_guard, request_scope
from railway_agent.agent_context import classification_input, correction_input
from railway_agent.orchestration.workspace_queries import timetable_read_scope

logger = logging.getLogger(__name__)

# Light mode 提示注入文案单一源（templates.yaml light_mode.light_hints；该顶层键在 PromptManager
# 的 _PROMPT_LOADER_ONLY_IDS 中被整段跳过）；缺名降级空串+告警
_LIGHT_HINTS = {k: v for k, v in
                ((PromptLoader.get_prompt("light_mode") or {}).get("light_hints") or {}).items()
                if isinstance(v, str)}
for _k in ("context_prev_result", "entity_line", "entity_train_id",
           "entity_station_code", "entity_station_name"):
    if _k not in _LIGHT_HINTS:
        logger.warning(f"[Agent] 模板缺 light_hints: {_k}")
        _LIGHT_HINTS[_k] = ""

# 第二套用户可见文案单一权威源 templates.yaml llm_adapter.clarification_messages；缺名降级空串+告警
_CLARIFY_MSG = {k: v for k, v in
                ((PromptLoader.get_prompt("llm_adapter") or {}).get("clarification_messages") or {}).items()
                if isinstance(v, str)}
for _k in ("incomplete_join", "supplement_join", "incomplete_first_join", "incomplete_plain"):
    if _k not in _CLARIFY_MSG:
        logger.warning(f"[Agent] 模板缺 clarification_messages: {_k}")
        _CLARIFY_MSG[_k] = ""


# ============================================
# Agent结果数据类
# ============================================

@dataclass
class AgentResult:
    """Agent执行结果"""
    success: bool
    recognized_scenario: str
    selected_skill: str
    selected_solver: str
    reasoning: str
    llm_summary: str  # LLM 评估摘要
    dispatch_result: Optional[DispatchSkillOutput]
    model_response: str
    computation_time: float
    model_used: str = ""
    error_message: str = ""
    evaluation_report: Optional[Dict[str, Any]] = None  # L4层评估报告（含高铁专用指标）
    natural_language_plan: str = ""  # 自然语言调度方案
    operations_guide: Optional[Dict[str, Any]] = None  # 调度员操作指南
    knowledge_context: Optional[Dict[str, Any]] = None
    knowledge_contexts: Optional[Dict[str, Any]] = None
    fact_evidence: Optional[Dict[str, Any]] = None
    tool_results: Optional[List[Dict[str, Any]]] = None
    planner_tool_evidence: Optional[Dict[str, Any]] = None
    policy_decision: Optional[Dict[str, Any]] = None
    validation_result: Optional[Dict[str, Any]] = None
    explanation_admitted: Optional[bool] = None
    explanation_validation: Optional[Dict[str, Any]] = None
    comparison_analysis: str = ""


# ============================================
# 统一LLM驱动 Agent
# ============================================

class LLMAgent:
    """
    统一LLM驱动 Agent

    特点：
    - 完全基于LLM驱动，不依赖规则
    - 使用L1-L4完整工作流
    - 支持阿里云API和本地微调模型
    - 通过PROVIDER配置切换调用方式
    """

    def __init__(self, trains=None, stations=None):
        """
        初始化LLM驱动 Agent

        Args:
            trains: 列车列表
            stations: 车站列表
        """
        from config import LLMConfig

        self.trains = trains
        self.stations = stations
        self.skill_registry: SkillRegistry = get_skill_registry(trains, stations)
        self.provider = LLMConfig.PROVIDER
        self.model_name = LLMConfig.get_model_name()
        # L1 由工作流引擎持有，避免重复构建操作知识嵌入。
        self._intent_router = IntentRouter()
        self._workflow_engine = None

        # 跨模式会话状态（Fix #8）
        self.session_state: Dict[str, Any] = {
            "history": [],           # 自动累积的对话历史
            "last_accident_card": None,
            "last_dispatch_result": None,
            "last_mode": None,
            "turn_count": 0,
        }
        self._session_states = OrderedDict()
        self._handle_lock = RLock()
        self._state_control_lock = Lock()

        logger.debug(f"RailwayDispatchAgent 初始化完成")
        logger.debug(f"  - 提供商: {LLMConfig.get_provider_name()}")
        logger.debug(f"  - 模型: {self.model_name}")

    def _build_prompt_from_delay_injection(self, delay_injection: Dict[str, Any]) -> str:
        """
        将结构化 DelayInjection 转换为自然语言描述，供 handle() 统一入口使用
        【设计原则】所有入口最终都通过自然语言进入 handle()，确保 L1 提取的一致性
        """
        scenario_type = delay_injection.get("scenario_type", "")
        injected_delays = delay_injection.get("injected_delays", [])
        scenario_params = delay_injection.get("scenario_params", {})

        category = {"temporary_speed_limit": "临时限速", "sudden_failure": "突发故障",
                    "section_interrupt": "区间封锁"}.get(scenario_type, "异常事件")
        parts = [f"场景：{category}。"]
        # 结构化入口保留全部事件，不补写天气、施工等未提供的原因。
        for event in injected_delays:
            train_id = event.get("train_id", "")
            station = event.get("location", {}).get("station_code", "")
            timestamp = event.get("timestamp", "")
            minutes = event.get("initial_delay_seconds", 0) / 60
            parts.append(f"{timestamp}，{train_id}在{station}站预计延误{minutes:g}分钟。")
        if scenario_params.get("affected_section"):
            parts.append(f"影响区间：{scenario_params['affected_section']}。")
        parts.append("请生成调度调整方案。")
        return " ".join(parts)

    def _convert_handle_result_to_agent_result(self, handle_result: Dict[str, Any], model_used: str, computation_time: float) -> AgentResult:
        """
        将 handle() 返回的字典转换为 AgentResult
        """
        evidence = {key: handle_result[key] for key in
                    ("knowledge_context", "knowledge_contexts", "fact_evidence", "tool_results",
                     "planner_tool_evidence", "policy_decision", "validation_result",
                     "explanation_admitted", "explanation_validation", "comparison_analysis")
                    if key in handle_result}
        if handle_result.get('success'):
            admitted = (handle_result.get('mode') == 'heavy'
                        and (handle_result.get('policy_decision') or {}).get('decision') == 'accept'
                        and (handle_result.get('validation_result') or {}).get('is_valid') is True
                        and handle_result.get('explanation_admitted') is True
                        and bool(handle_result.get('optimized_schedule'))
                        and bool(handle_result.get('natural_language_plan'))
                        and ((handle_result.get('explanation_validation') or {}).get('passed') is True
                             or handle_result.get('llm_response_type') == 'grounded_fallback'))
            if not admitted:
                handle_result = dict(handle_result, success=False,
                                     message='该调度入口没有已通过项目硬约束、PolicyEngine准入及解释检查的结果')
        if not handle_result.get("success", False):
            return AgentResult(
                success=False,
                recognized_scenario=handle_result.get("recognized_scenario", "error"),
                selected_skill="",
                selected_solver="",
                reasoning="",
                llm_summary="",
                dispatch_result=None,
                model_response=handle_result.get("message", ""),
                computation_time=computation_time,
                model_used=model_used,
                error_message=handle_result.get("message", ""),
                **evidence,
            )

        accident_card = handle_result.get("accident_card", {})
        dispatch_metrics = handle_result.get("dispatch_metrics", {})
        optimized_schedule = handle_result.get("optimized_schedule", {})
        selected_solver = handle_result.get("selected_solver", "unknown")

        dispatch_result = DispatchSkillOutput(
            optimized_schedule=optimized_schedule,
            delay_statistics=dispatch_metrics,
            computation_time=dispatch_metrics.get("computation_time", 0),
            success=True,
            message=handle_result.get("message", "调度完成"),
            skill_name="dispatch_solve_skill",
        )

        reasoning = handle_result.get("reasoning", "")
        return AgentResult(
            success=True,
            recognized_scenario=handle_result.get("recognized_scenario", "unknown"),
            selected_skill="dispatch_solve_skill",
            selected_solver=selected_solver,
            reasoning=reasoning,
            llm_summary=handle_result.get("message", ""),
            dispatch_result=dispatch_result,
            model_response=reasoning,
            computation_time=computation_time,
            model_used=model_used,
            evaluation_report=handle_result.get("evaluation_report", {}),
            natural_language_plan=handle_result.get("natural_language_plan", ""),
            operations_guide=handle_result.get("operations_guide", {}),
            **evidence,
        )

    def analyze(self, delay_injection: Dict[str, Any], user_prompt: str = "",
                time_budget_seconds: float = 120.0) -> AgentResult:
        """
        结构化调度分析入口

        将结构化 delay_injection 转为自然语言 prompt，
        然后调用 handle() 执行完整 L1-L4 工作流。
        """
        start_time = time.monotonic()

        prompt = user_prompt or self._build_prompt_from_delay_injection(delay_injection)

        handle_result = self.handle(
            user_input=prompt,
            time_budget_seconds=time_budget_seconds,
        )

        computation_time = time.monotonic() - start_time

        return self._convert_handle_result_to_agent_result(
            handle_result, self.model_name, computation_time
        )


    def analyze_with_comparison(
        self, delay_injection: Dict[str, Any], user_prompt: str = "",
        comparison_criteria: str = "balanced"
    ) -> AgentResult:
        """Compatibility API delegates comparison and admission to L2-L4.

        No second comparator may replace an admitted winner without validation.
        Balanced uses the workflow objective; explicit delay criteria override
        the L3 objective through a separate validated argument, not user text.
        """
        objectives = {"balanced": None, "min_max_delay": "min_max_delay",
                      "min_avg_delay": "min_avg_delay", "min_total_delay": "min_total_delay"}
        start_time = time.monotonic()
        if comparison_criteria not in objectives:
            return self._convert_handle_result_to_agent_result(
                {"success": False, "message": "不支持的调度比较准则"}, self.model_name, 0.0)
        prompt = user_prompt or self._build_prompt_from_delay_injection(delay_injection)
        answer = self.handle(user_input=prompt,
                             optimization_objective=objectives[comparison_criteria])
        if answer.get('success') and answer.get('mode') != 'heavy':
            answer = dict(answer, success=False, message='该请求未产生已获准入的调度比较结果')
        return self._convert_handle_result_to_agent_result(
            answer, self.model_name, time.monotonic() - start_time)


    # ================================================================
    # KARail 统一入口（新增）
    # ================================================================

    def handle(self, user_input: str, session_history: Optional[List[Dict[str, str]]] = None,
               time_budget_seconds: float = DispatchEnvConfig.get("timeouts.agent"),
               session_id: Optional[str] = None,
               stream_callback: Optional[callable] = None,
               optimization_objective: Optional[str] = None,
               cancel_event=None,
               progress_callback=None, request_kind="message",
               correction_context=None, previous_accident_card=None, dispatch_submitter=None) -> Dict[str, Any]:
        """按 session_id 隔离上下文；同一实例串行处理，避免状态和本地推理交叉。"""
        if optimization_objective is not None and optimization_objective not in (
                'min_total_delay', 'min_max_delay', 'min_avg_delay'):
            return {'success': False, 'mode': 'error', 'message': '不支持的优化目标'}
        if request_kind not in ('message', 'correction'):
            return {'success': False, 'mode': 'error', 'message': '不支持的请求类型'}
        original_input = user_input
        if request_kind == 'correction':
            user_input = correction_input(original_input, correction_context)
        try:
            if isinstance(time_budget_seconds, bool):
                raise ValueError("时间预算不能是布尔值")
            time_budget_seconds = float(time_budget_seconds)
        except (TypeError, ValueError, OverflowError):
            return {"success": False, "mode": "error", "ui_action": "render_chat",
                    "chat_message": "time_budget_seconds 必须是有限正数",
                    "message": "time_budget_seconds 必须是有限正数"}
        if not math.isfinite(time_budget_seconds) or not 0 < time_budget_seconds <= TIMEOUT_MAX:
            return {"success": False, "mode": "timeout", "ui_action": "render_chat",
                    "chat_message": "Agent 时间预算必须是有限正数且不超过平台等待上限",
                    "message": "Agent 时间预算必须是有限正数且不超过平台等待上限",
                    "computation_time": 0.0}
        wait_start = time.monotonic()
        try:
            with request_scope(time_budget_seconds, cancel_event):
                with inference_guard(self._handle_lock):
                    previous_state = self.session_state
                    self.session_state = self._session_for_request(
                        session_id, request_kind, previous_accident_card)
                    try:
                        remaining = check_budget('Agent开始')
                        result = self._handle_request(user_input, session_history, remaining,
                                                      session_id, stream_callback, optimization_objective,
                                                      progress_callback, dispatch_submitter,
                                                      original_input=original_input)
                        check_budget('Agent结果返回')
                        result['computation_time'] = time.monotonic() - wait_start
                        if request_kind == 'correction':
                            result['request_kind'] = 'correction'
                        return result
                    finally:
                        self.session_state = previous_state
        except TimeoutError:
            message = ('请求已取消' if cancel_event is not None and cancel_event.is_set()
                       else f'请求超过 {time_budget_seconds:g} 秒时间预算，未返回成功结果。请重试或缩小问题范围。')
            return {"success": False, "mode": "timeout", "ui_action": "render_chat",
                    "chat_message": message, "message": message,
                    "computation_time": time.monotonic() - wait_start}

    def _session_for_request(self, session_id, request_kind, previous_card):
        if not session_id:
            return {}
        capacity = max(1, DispatchEnvConfig.get("app.chat_max_sessions"))
        with self._state_control_lock:
            state = self._session_states.pop(session_id, {})
            if request_kind == 'correction':
                state = {}
            elif previous_card and not state.get('last_accident_card'):
                state['last_accident_card'] = deepcopy(previous_card)
            self._session_states[session_id] = state
            while len(self._session_states) > capacity:
                self._session_states.popitem(last=False)
            return state

    def _request_history(self, session_history, session_id):
        """显式历史（含空列表）优先。仅在内存缺失时恢复会话副本。"""
        history = session_history
        if history is None:
            history = self.session_state.get("history", [])
            if not history and session_id:
                try:
                    status = get_session_manager().get_session_status(session_id) or {}
                    history = [m for m in status.get("messages", [])
                               if m.get("role") in ("user", "assistant")]
                except Exception as error:
                    logger.warning("[Agent] 加载会话历史失败: %s", error)
        limit = DispatchEnvConfig.get("app.agent_history_messages")
        return list(history[-limit:]) if limit > 0 else []

    def _handle_request(self, user_input, session_history, time_budget_seconds,
                        session_id, stream_callback, optimization_objective=None,
                        progress_callback=None, dispatch_submitter=None, *, original_input):
        """先处理明确的既有方案追问，再按意图进入查询或调度。"""
        start_time = time.monotonic()
        budget = current_budget()
        deadline = budget.deadline if budget else start_time + time_budget_seconds

        def progress(stage, status, message):
            if progress_callback:
                try:
                    progress_callback({'stage': stage, 'status': status, 'message': message,
                                       'budget_seconds': time_budget_seconds})
                except Exception:
                    logger.warning('请求进度回调失败', exc_info=True)

        merged_history = self._request_history(session_history, session_id)
        if session_history is None and not self.session_state.get("history"):
            # SessionManager 创建会话时会先存首问，提交本轮时只追加一次。
            if merged_history == [{"role": "user", "content": original_input}]:
                merged_history = []
            self.session_state["history"] = list(merged_history)

        try:
            # 明确指向本会话既有说明的追问只读取已准入结果，避免重复意图推理。
            check_budget('既有方案说明')
            # 仅完整匹配解释请求；混合“解释并重新调整”仍进入意图识别与调度。
            explicit_reuse = re.fullmatch(
                r'\s*(?:请)?(?:解释|说明|比较|对比)(?:一下)?(?:刚才|上次|上一轮|前一轮|此前)'
                r'(?:的)?(?:调度方案|方案|调度结果|评估结果)[。！？?!\s]*', user_input)
            reader = getattr(dispatch_submitter, 'read_checked_plan', None)
            reused = reader() if explicit_reuse and reader else None
            if explicit_reuse and reused is None:
                reused = self._reuse_checked_plan(user_input)
            if reused is not None:
                progress('answer', 'running', '正在读取本会话已检查的方案说明')
                self._update_session_state(original_input, reused, None, session_id)
                progress('answer', 'completed', '已读取本会话已检查的方案说明')
                return reused
            # Step 0: 意图识别（实验阶段: 纯LLM模式, 无规则兜底）
            check_budget("意图识别")
            progress('intent', 'running', '正在识别您的需求')
            routing_input = classification_input(user_input, self.session_state.get('last_accident_card'))
            router_result = self._intent_router.classify(routing_input)
            check_budget('意图识别完成')
            progress('intent', 'completed', '需求识别完成')
            intent = router_result.get("intent", "dispatch")
            logger.info(f"[Agent] 意图分类: {intent} (classifier={router_result.get('classifier', 'unknown')}, confidence={router_result.get('confidence', 0)})")

            # Step 1: 非调度意图直接短路，不调用L1数据建模
            if intent in ("query", "chat", "overview"):
                progress('answer', 'running', '正在查询依据并整理回答')
                # 将意图路由器提取的实体注入 l1_result，供 _light_mode 使用（Fix: 实体不再丢弃）
                router_entities = router_result.get("entities", {})
                router_query_type = router_result.get("query_type", "unknown")
                l1_result = {
                    "intent": intent,
                    "accident_card": None,
                    "can_solve": False,
                    "entities": router_entities,
                    "query_type": router_query_type,
                }
                # A correction envelope quotes earlier requests. Those words must
                # not trigger reuse of an earlier explanation.
                result = self._reuse_checked_plan(original_input) if original_input == user_input else None
                if result is None:
                    result = self._light_mode(user_input, l1_result, merged_history, deadline,
                                              stream_callback=stream_callback)
                check_budget('Light结果返回')
                progress('answer', 'completed', '回答整理完成')
                self._update_session_state(original_input, result, None, session_id)
                return result

            # Step 2: dispatch 意图进入 Heavy Mode
            if dispatch_submitter is not None:
                check_budget("调度任务登记前")
                result = dispatch_submitter(
                    user_input, objective=optimization_objective,
                    previous_card=self.session_state.get('last_accident_card'))
                self._update_session_state(original_input, result, None, session_id)
                return result
            # 【注意】L1 由 workflow_engine.execute_full_workflow() 内部执行，此处不预先调用，避免重复执行
            check_budget("调度求解")
            result = self._heavy_mode(user_input, None, merged_history, deadline, stream_callback=stream_callback,
                                      optimization_objective=optimization_objective,
                                      progress_callback=progress_callback)
            check_budget('Heavy结果返回')

            # 将正确意图写回返回结果中的 accident_card
            accident_card_data = result.get("accident_card")
            if isinstance(accident_card_data, dict):
                accident_card_data["intent"] = intent
            elif hasattr(accident_card_data, 'intent'):
                accident_card_data.intent = intent

            #更新跨模式会话状态
            self._update_session_state(original_input, result, accident_card_data, session_id)
            return result

        except QACitationError as e:
            logger.warning("[Agent] 领域问答证据检查未通过: %s", e)
            message = "本次回答未通过原文引用或完整性检查，未展示草稿。可恢复输入后缩小问题范围，或重试。"
            return {"success": False, "mode": "qa_evidence_error", "ui_action": "render_chat",
                    "chat_message": message, "message": message,
                    "computation_time": time.monotonic() - start_time}
        except TimeoutError as e:
            logger.warning(str(e))
            return {
                "success": False,
                "mode": "timeout",
                "ui_action": "render_chat",
                "chat_message": "请求处理超时。可恢复输入后缩小问题范围，或稍后重试。",
                "message": "请求处理超时。可恢复输入后缩小问题范围，或稍后重试。",
                "computation_time": time.monotonic() - start_time
            }
        except Exception as e:
            logger.exception(f"[Agent] handle 执行错误: {e}")
            return {
                "success": False,
                "mode": "error",
                "ui_action": "render_chat",
                "chat_message": "请求处理失败。可恢复输入后重试；如重复出现，请联系系统维护人员。",
                "message": "请求处理失败。可恢复输入后重试；如重复出现，请联系系统维护人员。",
                "computation_time": time.monotonic() - start_time
            }

    def _update_session_state(self, user_input: str, result: Dict[str, Any], accident_card: Any,
                               session_id: Optional[str] = None):
        """更新内部会话状态（Fix #8），并同步到 SessionManager"""
        mode = result.get("mode", "unknown")
        check_budget('会话结果提交')
        self.session_state["turn_count"] = self.session_state.get("turn_count", 0) + 1
        self.session_state["last_mode"] = mode
        if accident_card is not None:
            self.session_state["last_accident_card"] = deepcopy(accident_card)

        # 累积对话历史
        history = self.session_state.get("history", [])
        history.append({"role": "user", "content": user_input})
        assistant_content = result.get("content") or result.get("message", "")
        history.append({"role": "assistant", "content": assistant_content})
        history_limit = DispatchEnvConfig.get("app.agent_history_messages")
        self.session_state["history"] = history[-history_limit:] if history_limit > 0 else []

        # 如果是调度模式，保存结果快照
        if mode == "heavy" and result.get("success"):
            # Cache only the fields read by follow-ups. Callers own the returned
            # result and may modify it independently of the admission record.
            fields = ('dispatch_metrics', 'selected_solver', 'eval_grade', 'natural_language_plan',
                      'comparison_analysis', 'policy_decision', 'validation_result',
                      'explanation_admitted', 'explanation_validation', 'llm_response_type')
            self.session_state["last_dispatch_result"] = {
                **{key: deepcopy(result.get(key)) for key in fields},
                "knowledge_contexts": {"L4": deepcopy((result.get("knowledge_contexts") or {}).get("L4", {}))},
                "timestamp": time.time(),
            }
        # 同步到 SessionManager（如果提供了 session_id）
        if session_id:
            try:
                session_mgr = get_session_manager()
                session_mgr.update_messages(session_id, self.session_state.get("history", []))
                if mode == "heavy" and result.get("success"):
                    session_mgr.update_layer_result(session_id, 4, {
                        "success": True,
                        "evaluation_report": result.get("evaluation_report"),
                        "accident_card": accident_card,
                        "dispatch_metrics": result.get("dispatch_metrics"),
                        **{key: result[key] for key in ("knowledge_contexts", "fact_evidence")
                           if key in result},
                    })
                    session_mgr.complete_session(session_id)
            except Exception as e:
                logger.warning(f"[Agent] 同步会话状态到 SessionManager 失败: {e}")

        logger.debug(f"[Agent] 会话状态更新: turn={self.session_state['turn_count']}, mode={mode}")

    def forget_session(self, session_id):
        """仅移除缓存引用。正在执行的请求不会在退出时重新插入该引用。"""
        with self._state_control_lock:
            self._session_states.pop(session_id, None)

    def _reuse_checked_plan(self, user_input: str) -> Optional[Dict[str, Any]]:
        """仅明确回指本会话的解释请求复用已检查文本；不生成新方案。"""
        start_time = time.monotonic()
        # Explicit follow-ups reuse the checked L4 text; three summary metrics
        # are insufficient evidence for a new free-form schedule explanation.
        if (any(word in user_input for word in ('刚才', '上次', '上一轮', '前一轮', '此前'))
                and any(word in user_input for word in ('方案', '调度结果', '评估结果'))
                and any(word in user_input for word in ('解释', '说明', '比较', '对比', '为什么', '原因'))):
            last = self.session_state.get('last_dispatch_result') or {}
            verified = ((last.get('policy_decision') or {}).get('decision') == 'accept'
                        and (last.get('validation_result') or {}).get('is_valid') is True
                        and last.get('explanation_admitted') is True
                        and ((last.get('explanation_validation') or {}).get('passed') is True
                             or last.get('llm_response_type') == 'grounded_fallback'))
            text = last.get('natural_language_plan') if verified else ''
            if text and last.get('comparison_analysis'):
                text += '\n\n' + last['comparison_analysis']
            text = text or '当前会话没有可复用的已通过项目约束与PolicyEngine准入的方案说明。'
            return {'success': True, 'mode': 'light', 'ui_action': 'render_chat',
                    'content': text, 'chat_message': text, 'tool_calls': [], 'tool_results': [],
                    'model_route': 'validated_l4_cache', 'explanation_reused': bool(verified and last.get('natural_language_plan')),
                    'knowledge_context': deepcopy((last.get('knowledge_contexts') or {}).get('L4', {})),
                    'computation_time': time.monotonic() - start_time,
                    **{key: deepcopy(last[key]) for key in
                       ('policy_decision', 'validation_result', 'explanation_admitted',
                        'explanation_validation', 'llm_response_type') if verified and key in last}}
        return None

    @timetable_read_scope()
    def _execute_read_tool(self, call, tools):
        name = call["name"]
        try:
            if name not in READ_ONLY_TOOL_NAMES:
                raise ValueError(f"Light 模式不允许工具: {name}")
            schema = next(tool["function"]["parameters"] for tool in tools
                          if tool["function"]["name"] == name)
            validate_tool_arguments(call["arguments"], schema)
            output = self.skill_registry.execute(name, call["arguments"], tool_call_id=call["id"])
            return read_tool_result(call, output)
        except TimeoutError:
            raise
        except Exception as error:
            logger.warning("[Agent Light] 工具 %s 调用失败: %s", name, error, exc_info=True)
            return {"tool": name, "success": False, "error": "工具调用失败，请查看服务日志"}

    def _light_mode(self, user_input: str, l1_result: Dict[str, Any],
                    session_history: Optional[List[Dict[str, str]]] = None,
                    deadline: Optional[float] = None,
                    stream_callback: Optional[callable] = None) -> Dict[str, Any]:
        """Light Mode：查询工具调用及结果总结。"""
        check_budget("查询阶段开始")
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("Light Mode 全局超时")
        start_time = time.monotonic()
        from railway_agent.adapters.llm_adapter import get_llm_caller

        # 轻量工具集（查询/分析类，不含调度求解）
        light_tools = self.skill_registry.get_tools_schema(read_only=True)

        #如果有上一次的调度结果，注入上下文
        context_hint = ""
        if self.session_state.get("last_dispatch_result"):
            last = self.session_state["last_dispatch_result"]
            metrics = last.get("dispatch_metrics") or {}
            context_hint = _LIGHT_HINTS["context_prev_result"].format(
                solver=last.get('selected_solver', '未知'),
                max_delay=metrics.get('max_delay_minutes', '待确认'),
                count=metrics.get('affected_trains_count', '待确认'),
                grade=last.get('eval_grade', 'N'),
            )

        from railway_agent.prompts.prompt_loader import PromptLoader
        base_prompt = PromptLoader.get_system_prompt("light_mode")

        # 注入意图路由器已提取的实体，降低LLM Function Calling参数推断难度
        entities = l1_result.get("entities", {})
        query_type = l1_result.get("query_type", "unknown")
        entity_hint = ""
        if entities:
            parts = []
            tid = entities.get("train_id")
            sc = entities.get("station_code")
            sn = entities.get("station_name")
            if tid:
                parts.append(_LIGHT_HINTS["entity_train_id"].format(tid=tid))
            if sc:
                parts.append(_LIGHT_HINTS["entity_station_code"].format(sc=sc))
            elif sn:
                parts.append(_LIGHT_HINTS["entity_station_name"].format(sn=sn))
            if parts:
                entity_hint = _LIGHT_HINTS["entity_line"].format(
                    entities=", ".join(parts), query_type=query_type)
        system_prompt = base_prompt + (f"\n{context_hint}" if context_hint else "") + entity_hint
        from railway_agent.rag.evidence import retrieve_context, evidence_prompt, evidence_record
        from config import LLMConfig
        # 非知识对话与项目功能介绍走通用路径，避免从规章命中补造项目事实。
        from railway_agent.rag.domain_qa import is_domain_qa_request
        qa_route = (l1_result.get("intent") == "chat" and LLMConfig.DOMAIN_QA_ENABLED
                    and LLMConfig.PROVIDER == "local" and is_domain_qa_request(user_input))
        if qa_route:
            from railway_agent.rag.domain_qa import retrieve_qa_context
            knowledge_context = retrieve_qa_context(user_input)
            if knowledge_context["status"] == "unavailable":
                raise RuntimeError("领域QA核验语料不可用")
            if knowledge_context["status"] == "no_match":
                content = "我无法验证此信息。本次核验语料未检得可支持回答的原文。"
                if stream_callback:
                    stream_callback(content)
                return {"success": True, "mode": "light", "ui_action": "render_chat",
                        "chat_message": content, "content": content, "tool_calls": [], "tool_results": [],
                        "knowledge_context": evidence_record(knowledge_context),
                        "qa_evidence_status": "no_match", "computation_time": time.monotonic() - start_time}
        else:
            knowledge_context = retrieve_context("LIGHT", user_input)
        system_prompt += "\n\n" + PromptLoader.get_system_prompt("evidence_policy")

        messages = [{"role": "system", "content": system_prompt}]

        history_limit = DispatchEnvConfig.get("llm_params.light_history_messages")
        if session_history:
            logger.info(f"[Agent Light] 注入历史 {len(session_history)} 条消息")
            for msg in (session_history[-history_limit:] if history_limit > 0 else []):
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role in ("user", "assistant"):
                    messages.append({"role": role, "content": content})

        from harness.context_budget import history_boundary
        protected_from = len(messages)
        messages.append({"role": "user", "content": user_input + "\n\n" + evidence_prompt(knowledge_context)})
        call_params = {
            "max_tokens": DispatchEnvConfig.get("llm_params.light_max_tokens"),
            "temperature": DispatchEnvConfig.get("llm_params.light_temperature"),
            "stream_callback": stream_callback,
        }

        try:
            check_budget("查询回答开始")
            llm = get_llm_caller()
            from config import LLMConfig
            if qa_route and knowledge_context["status"] == "retrieved":
                response = llm.call_domain_qa(messages=messages, knowledge_context=knowledge_context,
                    max_tokens=DispatchEnvConfig.get("llm.domain_qa.max_tokens"),
                    temperature=DispatchEnvConfig.get("llm.domain_qa.temperature"), stream_callback=stream_callback)
            else:
                with history_boundary(protected_from):
                    response = llm.call_with_tools(messages=messages, tools=light_tools, **call_params)
        except (TimeoutError, QACitationError):
            raise
        except Exception as e:
            logger.error(f"[Agent Light Mode] LLM调用失败: {e}")
            # 实验阶段: LLM失败则直接报错, 不静默降级
            raise RuntimeError(f"[Agent Light Mode] LLM调用失败: {e}") from e

        response = normalize_tool_response(response)
        assistant_msg = response["assistant_message"]
        content = assistant_msg.get("content", "")
        tool_calls = response.get("tool_calls", [])

        # 执行工具调用
        tool_results = []
        answer_source = 'model'
        if tool_calls:
            # tool 响应必须跟随包含相应 tool_calls 的 assistant 消息。
            messages.append(assistant_msg)
            for call in tool_calls:
                check_budget("查询工具执行前")
                result = self._execute_read_tool(call, light_tools)
                check_budget("查询工具执行后")
                tool_results.append(result)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                })

            from railway_agent.query_answer import render_train_timetable, render_station_timetable
            factual = ((render_train_timetable(tool_results[0]) or render_station_timetable(tool_results[0]))
                       if l1_result.get('intent') == 'query' and len(tool_results) == 1 else None)
            if factual is not None:
                requested = entities.get('train_id')
                if requested and tool_results[0].get('arguments', {}).get('train_id') != requested:
                    raise RuntimeError('工具车次与本轮识别的查询目标不一致，请明确车次后重试')
                content = factual
                answer_source = 'tool_template'
            else:
                # 非结构化时刻查询仍使用原有总结路径。
                try:
                    check_budget("查询总结开始")
                    with history_boundary(protected_from):
                        final_resp = llm.call_with_tools(messages=messages, tools=[], **call_params)
                    final_resp = normalize_tool_response(final_resp)
                    if final_resp["tool_calls"]:
                        raise RuntimeError("最终总结仍包含工具调用")
                    content = final_resp["assistant_message"].get("content")
                except TimeoutError:
                    raise
                except Exception:
                    logger.exception("[Agent Light Mode] 最终总结失败")
                    raise

        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Light 模式未产生有效回答")

        intent = l1_result.get("intent", "chat")
        query_data = next((t['data'] for t in tool_results
                           if t.get('success') and isinstance(t.get('data'), dict)
                           and t.get('tool') in READ_ONLY_TOOL_NAMES), {})
        if intent == 'query' and not query_data:
            raise RuntimeError("未取得可支持本次查询的项目工具结果，请检查车次或车站")
        return {
            "success": True,
            "mode": "light",
            "ui_action": "render_query" if intent == "query" else "render_chat",
            "chat_message": content,
            "content": content,
            "query_type": query_type,
            "raw_data": query_data,
            "answer_source": answer_source,
            "tool_calls": [t["tool"] for t in tool_results],
            "tool_results": tool_results,
            "knowledge_context": evidence_record(knowledge_context),
            "model_route": "domain_qa_v7" if response.get("qa_adapter_path") else "general",
            **({"qa_model": {"response_type": response.get("response_type"),
                             "adapter_path": response["qa_adapter_path"],
                             "citation_ids": response.get("qa_citations", []),
                             "reference_mapping": response.get("qa_reference_mapping"),
                             "raw_answer": response.get("qa_raw_answer"),
                             "generation": response.get("qa_generation", {})}}
               if response.get("qa_adapter_path") else {}),
            "computation_time": time.monotonic() - start_time
        }

    def _heavy_mode(self, user_input: str, l1_result: Dict[str, Any],
                    session_history: Optional[List[Dict[str, str]]] = None,
                    deadline: Optional[float] = None,
                    stream_callback: Optional[callable] = None,
                    optimization_objective: Optional[str] = None,
                    progress_callback=None) -> Dict[str, Any]:
        """
        Heavy Mode：应急调度，走完整 L1-L4 工作流
        """
        check_budget("调度阶段开始")
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("Heavy Mode 全局超时")
        start_time = time.monotonic()

        try:
            from railway_agent.llm_workflow_engine import create_workflow_engine

            workflow_engine = create_workflow_engine()
            remaining_budget = max(0, deadline - time.monotonic()) if deadline else None
            # 多轮补全：传递上一轮的部分事故卡片，供L1合并
            prev_card = self.session_state.get("last_accident_card")
            workflow_result = workflow_engine.execute_full_workflow(
                user_input=user_input,
                canonical_request=None,
                enable_rag=True,
                time_budget_seconds=remaining_budget,
                previous_accident_card=prev_card,
                stream_callback=stream_callback,
                optimization_objective=optimization_objective,
                progress_callback=progress_callback
            )

            check_budget("调度结果转换前")
            result = dispatch_answer(workflow_result, incomplete_template=_CLARIFY_MSG["incomplete_join"])
            result["computation_time"] = time.monotonic() - start_time
            return result

        except TimeoutError:
            raise
        except Exception as e:
            logger.exception(f"[Agent Heavy Mode] 执行错误: {e}")
            return {
                "success": False,
                "mode": "heavy",
                "message": "调度执行失败。可恢复输入后重试；如重复出现，请联系系统维护人员。",
                "computation_time": time.monotonic() - start_time
            }

# ============================================
# 工厂函数
# ============================================

def create_llm_agent(
    trains=None,
    stations=None,
    enable_comparison: bool = True
):
    """
    创建LLM驱动 Agent实例

    Args:
        trains: 列车列表（可选，默认使用真实数据）
        stations: 车站列表（可选，默认使用真实数据）
        enable_comparison: 是否启用调度比较功能

    Returns:
        LLMAgent: Agent实例
    """
    if trains is None or stations is None:
        from models.data_loader import get_trains_pydantic, get_stations_pydantic
        trains = get_trains_pydantic()
        stations = get_stations_pydantic()

    return LLMAgent(trains, stations)


# ============================================
# 技能导出
# ============================================
from .adapters.skills import create_skills, execute_skill
