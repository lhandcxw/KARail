# -*- coding: utf-8 -*-
"""
DPER Planner v4.1 — L2策略规划器 (态势感知工具已恢复)
Prompt统一管理在 templates.yaml

v4.1 修复: 恢复 assess_impact, quick_line_overview, get_train_status, query_timetable,
         check_impact_cascade 共5个态势感知工具。保留 query_portfolio，Oracle 工具按 C50 退役。
         态势工具委托给 SkillRegistry；推荐参考由本层适配。
"""
import logging, json, re, math
import copy
from typing import Dict, Any, List, Optional

from models.workflow_models import AccidentCard
from railway_agent.adapters.llm_adapter import get_llm_caller
from railway_agent.adapters.tool_protocol import normalize_tool_response, validate_tool_arguments
from railway_agent.prompts.prompt_loader import PromptLoader
from railway_agent.rag.evidence import retrieve_context, evidence_prompt, evidence_record
from config import DispatchEnvConfig
from harness.json_preview import bounded_json_preview, canonical_json
from railway_agent.request_budget import check_budget
from .planning_presentation import OBJECTIVE_LABELS, project_planning_explanation

logger = logging.getLogger(__name__)

# 从统一Prompt配置中心加载（templates.yaml单一源）
_L2 = PromptLoader.get_prompt("l2_planner")
L2_SYSTEM_PROMPT = _L2.get("system_prompt", "")
PLANNER_SKILL_PROMPT = _L2.get("planner_skill_prompt", "")


def _planner_evidence_prompt(context):
    """仅精简L2提示展示；完整摘录及其身份仍保存于knowledge_context。"""
    sources = []
    for source in context.get('sources', []):
        displayed = dict(source)
        excerpt = displayed.get('excerpt', '')
        displayed['excerpt'] = excerpt[:160]
        displayed['prompt_excerpt_truncated'] = len(excerpt) > 160
        sources.append(displayed)
    payload = {'layer': context['layer'], 'status': context['status'], 'sources': sources}
    return '知识参考：' + json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def _solver_scope(network_snapshot):
    """Read static adapter requirements; never expand a local task's data scope."""
    from scheduler_comparison.scheduler_interface import SchedulerRegistry
    allowed, excluded = [], []
    has_context = network_snapshot is not None and getattr(network_snapshot, 'boundary_context', None) is not None
    for name in SchedulerRegistry.list_available():
        adapter = SchedulerRegistry.get(name)
        if network_snapshot is not None and not has_context and adapter.requires_complete_model:
            excluded.append({'solver': name, 'code': 'REQUIRES_COMPLETE_MODEL',
                             'reason': '当前任务使用外部快照；该求解器要求完整模型及其内部窗口'})
        else:
            allowed.append(name)
    input_scope = ('snapshot_with_boundary_context' if has_context else 'external_snapshot') if network_snapshot is not None else 'provided_model'
    result = {'input_scope': input_scope, 'allowed_solvers': allowed, 'excluded_solvers': excluded}
    if network_snapshot is not None:
        result.update(scope_expanded=bool(network_snapshot.solving_window.get('scope_expanded')),
                      scope_notice=network_snapshot.solving_window.get('scope_notice', ''),
                      fallback_reason=network_snapshot.solving_window.get('fallback_reason', ''))
    return result

# 工具 description 单一权威源 templates.yaml l2_planner.tool_descriptions；缺名降级空串+告警
_TOOL_DESCRIPTIONS = {k: v for k, v in (_L2.get("tool_descriptions") or {}).items() if isinstance(v, str)}
for _name in ("query_portfolio", "query_similar_cases",
              "assess_impact", "quick_line_overview", "get_train_status",
              "query_timetable", "check_impact_cascade"):
    if _name not in _TOOL_DESCRIPTIONS:
        logger.warning(f"[L2 Planner] 模板缺工具描述: {_name}")
        _TOOL_DESCRIPTIONS[_name] = ""

# 用户消息整句指令单一权威源 templates.yaml l2_planner.user_texts；缺名降级空串+告警
_L2_USER_TEXT = {k: v for k, v in (_L2.get("user_texts") or {}).items() if isinstance(v, str)}
for _k in ("scene_strategy_instruction", "tool_recommend_tail", "awareness_success_tail",
           "tool_error_tail", "self_refine_instruction"):
    if _k not in _L2_USER_TEXT:
        logger.warning(f"[L2 Planner] 模板缺 user_text: {_k}")
        _L2_USER_TEXT[_k] = ""

# 用户消息骨架文案单一权威源 templates.yaml l2_planner.skeleton_texts；缺名降级空串+告警
_L2_SKELETON_TEXT = {k: v for k, v in (_L2.get("skeleton_texts") or {}).items() if isinstance(v, str)}
for _k in ("scene_type_line", "scene_delay_line", "scene_location_line", "snapshot_head",
           "tool_recommend_head", "awareness_result_head", "tool_error_head"):
    if _k not in _L2_SKELETON_TEXT:
        logger.warning(f"[L2 Planner] 模板缺 skeleton_text: {_k}")
        _L2_SKELETON_TEXT[_k] = ""

# SelfRefine 反馈文案单一权威源 templates.yaml l2_planner.feedback_texts；缺名降级空串+告警
_L2_FEEDBACK_TEXT = {k: v for k, v in (_L2.get("feedback_texts") or {}).items() if isinstance(v, str)}
for _k in ("feedback_head", "feedback_type_line", "feedback_solver_line",
           "feedback_metric_line", "feedback_fixes_line"):
    if _k not in _L2_FEEDBACK_TEXT:
        logger.warning(f"[L2 Planner] 模板缺 feedback_text: {_k}")
        _L2_FEEDBACK_TEXT[_k] = ""

# 工具参数 property-description 单一权威源 templates.yaml l2_planner.tool_param_descriptions；
# 归一为内部扁平键（f"{tool}.{prop}"，仅供本模块索引，非 YAML 路径），缺名降级空串+告警
_TOOL_PARAM_DESCRIPTIONS = {}
for _tool, _props in ((_L2.get("tool_param_descriptions") or {})).items():
    if not isinstance(_props, dict):
        continue
    for _prop, _desc in _props.items():
        if isinstance(_desc, str):
            _TOOL_PARAM_DESCRIPTIONS[f"{_tool}.{_prop}"] = _desc
for _k in ("get_train_status.train_id", "query_timetable.train_id",
           "query_timetable.station_code"):
    if _k not in _TOOL_PARAM_DESCRIPTIONS:
        logger.warning(f"[L2 Planner] 模板缺参数描述: {_k}")
        _TOOL_PARAM_DESCRIPTIONS[_k] = ""

# L2 工具集：1个推荐参考、1个案例检索、5个态势感知。
# description 文本来自 templates.yaml l2_planner.tool_descriptions（单一权威源）；结构/schema 内联本文件。
TOOLS = [
    # ── 求解器推荐参考 (1) ──
    {"type":"function","function":{"name":"query_portfolio",
        "description": _TOOL_DESCRIPTIONS["query_portfolio"],
        "parameters":{"type":"object","properties":{},"required":[]}}},
    # ── 历史案例检索 (1) ──
    {"type":"function","function":{"name":"query_similar_cases",
        "description": _TOOL_DESCRIPTIONS["query_similar_cases"],
        "parameters":{"type":"object","properties":{},"required":[]}}},
    # ── 态势感知工具 (5) ──
    {"type":"function","function":{"name":"assess_impact",
        "description": _TOOL_DESCRIPTIONS["assess_impact"],
        "parameters":{"type":"object","properties":{},"required":[]}}},
    {"type":"function","function":{"name":"quick_line_overview",
        "description": _TOOL_DESCRIPTIONS["quick_line_overview"],
        "parameters":{"type":"object","properties":{},"required":[]}}},
    {"type":"function","function":{"name":"get_train_status",
        "description": _TOOL_DESCRIPTIONS["get_train_status"],
        "parameters":{"type":"object","properties":{"train_id":{"type":"string","description":_TOOL_PARAM_DESCRIPTIONS["get_train_status.train_id"]}},"required":["train_id"]}}},
    {"type":"function","function":{"name":"query_timetable",
        "description": _TOOL_DESCRIPTIONS["query_timetable"],
        "parameters":{"type":"object","properties":{"train_id":{"type":"string","description":_TOOL_PARAM_DESCRIPTIONS["query_timetable.train_id"]},"station_code":{"type":"string","description":_TOOL_PARAM_DESCRIPTIONS["query_timetable.station_code"]}}}}},
    {"type":"function","function":{"name":"check_impact_cascade",
        "description": _TOOL_DESCRIPTIONS["check_impact_cascade"],
        "parameters":{"type":"object","properties":{"train_id":{"type":"string"},"station_code":{"type":"string"},"delay_minutes":{"type":"number", "minimum": 0}},"required":["train_id","station_code"]}}},
]

# 工具 → 后端唯一分派表：(kind, target)
#   inline → L2 私有方法名（规划语境专用，入参是 AccidentCard，不产出 DispatchSkillOutput）
#   skill  → 技能注册表内的技能名（单一实例，经 SkillRegistry.execute 执行）
_TOOL_BACKENDS = {
    "query_portfolio": ("inline", "_exec_query_portfolio"),
    "query_similar_cases": ("inline", "_exec_query_cases"),
    "assess_impact": ("skill", "assess_impact"),
    "quick_line_overview": ("skill", "quick_line_overview"),
    "get_train_status": ("skill", "get_train_status"),
    "query_timetable": ("skill", "query_timetable"),
    "check_impact_cascade": ("skill", "check_impact_cascade"),
}
_AWARENESS_TOOLS = {_n for _n, (_k, _) in _TOOL_BACKENDS.items() if _k == "skill"}
for _tool in TOOLS:
    _tool["function"]["parameters"]["additionalProperties"] = False
_RECOMMEND_TOOLS = {_n for _n, (_k, _) in _TOOL_BACKENDS.items() if _k == "inline"}

# TOOLS 有名字却无后端 ⇒ 运行期静默落到「未知工具」，此处提前为 import 期硬失败
_NO_BACKEND = {_t["function"]["name"] for _t in TOOLS} - set(_TOOL_BACKENDS)
if _NO_BACKEND:
    raise RuntimeError(f"[L2 Planner] TOOLS 缺后端实现: {sorted(_NO_BACKEND)}")


class Layer2Planner:
    """L2 Planner Agent v4.1 — DPER框架 + 态势感知工具"""

    def __init__(self, trains=None, stations=None, *, registry=None):
        self.trains = trains; self.stations = stations
        # 自持技能注册表：数据源由本层确定，不依赖全局单例的构造顺序
        self._registry = self._build_registry() if registry is None else registry
        self._llm_caller = None; self._accident_card = None
        # 态势感知结果缓存 (当前规划周期内)
        self._awareness_cache: Dict[str, Any] = {}
        # Portfolio 参数建议缓存（修复：Portfolio time_limit/gap → L2 输出）
        self._portfolio_params: Dict[str, Any] = {}
        # 本轮禁解集（ARDO NEXT_SOLVER 的落地形态，见 _build_output）
        self._banned_solvers: List[str] = []
        self._tool_events=[]
        self._tool_observations=[]

    def _build_registry(self):
        from railway_agent.adapters.skill_registry import SkillRegistry
        return SkillRegistry(self.trains, self.stations)

    def for_timetable(self, trains, stations, *, registry):
        """Bind an existing planner's configuration to a detached timetable."""
        from copy import copy

        bound = copy(self)
        bound.trains, bound.stations = trains, stations
        bound._registry = registry
        return bound

    def _get_llm_caller(self):
        if self._llm_caller is None: self._llm_caller = get_llm_caller()
        return self._llm_caller

    def execute(self, accident_card: AccidentCard,
                previous_feedback: Optional[Dict[str, Any]] = None,
                network_snapshot: Optional[Any] = None,
                enable_rag: bool = True,
                user_input: Optional[str] = None,
                optimization_objective: Optional[str] = None,
                prior_user_inputs: Optional[List[str]] = None,
                memory_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """L2 Planner (v4.1)"""
        objective_labels = OBJECTIVE_LABELS
        if optimization_objective is not None and optimization_objective not in objective_labels:
            raise ValueError('Unsupported planning objective')
        logger.info("[L2 Planner v4.1] 启动 (DPER + 态势感知)")
        self._accident_card = accident_card
        self._awareness_cache = {}
        self._portfolio_params = {}
        self._required_tool_results = {}

        messages = [{"role": "system", "content": f"{L2_SYSTEM_PROMPT}\n\n{PLANNER_SKILL_PROMPT}"}]

        # ── 场景描述（含快照信息）──
        card = accident_card
        delay = card.expected_duration or 0
        affected = len(card.affected_train_ids or [])
        scene_text = (
            _L2_SKELETON_TEXT["scene_type_line"].format(
                scene_category=card.scene_category or '未知', fault_type=card.fault_type or '未知')
            + _L2_SKELETON_TEXT["scene_delay_line"].format(delay=delay, affected=affected)
            + _L2_SKELETON_TEXT["scene_location_line"].format(
                location_name=card.location_name or '', location_code=card.location_code or '',
                is_complete=card.is_complete)
        )

        # ── 快照信息注入 ──
        snapshot_text = ""
        if network_snapshot:
            try:
                cand = len(network_snapshot.candidate_train_ids) if hasattr(network_snapshot, 'candidate_train_ids') else 0
                corridor = ""
                if hasattr(network_snapshot, 'solving_window'):
                    corridor = network_snapshot.solving_window.get('observation_corridor', '')
                if cand > 0:
                    snapshot_text = _L2_SKELETON_TEXT["snapshot_head"].format(
                        cand=cand, corridor=corridor)
            except Exception:
                pass
        scene_text += snapshot_text
        if prior_user_inputs:
            scene_text += '\n' + _L2_USER_TEXT['prior_request_head'] + json.dumps(prior_user_inputs,ensure_ascii=False)
        if user_input is not None:
            scene_text += '\n' + _L2_USER_TEXT['original_request_head'] + json.dumps(user_input, ensure_ascii=False)
        if optimization_objective is not None:
            scene_text += '\n' + _L2_USER_TEXT['explicit_objective'].format(
                objective=optimization_objective,label=objective_labels[optimization_objective])
        else:
            scene_text += '\n' + _L2_USER_TEXT['inferred_objective_instruction']
        solver_scope = _solver_scope(network_snapshot)
        scene_text += '\n本轮求解器输入契约（程序约束，历史推荐不得覆盖）：' + json.dumps(
            solver_scope, ensure_ascii=False, separators=(',', ':'))
        scene_text += '\n' + _L2_USER_TEXT['qualitative_reasoning_instruction']
        scene_text += "\n" + _L2_USER_TEXT["scene_strategy_instruction"]
        self._tool_events=[]
        self._tool_observations=[]
        memory_selection=None
        if memory_context:
            from railway_agent.memory.service import build_memory_prompt
            memory_text,memory_selection=build_memory_prompt(memory_context)
            scene_text+='\n'+memory_text

        # NEXT_SOLVER 落地：本轮禁用上轮失败求解器（fcfs 为安全基线，永不禁）
        self._banned_solvers = []
        if previous_feedback:
            self._banned_solvers = [s for s in (previous_feedback.get("banned_solvers") or [])
                                    if str(s).strip().lower() not in ("fcfs", "fcfs_only")]
            scene_text += "\n\n" + self._format_feedback(previous_feedback)
            logger.info(f"[L2 Planner] SelfRefine: {str(previous_feedback.get('failure_type',''))[:80]}")

        knowledge_context = retrieve_context(
            "L2", f"{card.scene_category or ''} {card.fault_type or ''} 求解器约束 物理可行性",
            card.model_dump(), enabled=enable_rag)
        scene_text += "\n\n" + _planner_evidence_prompt(knowledge_context)
        # 必需的结构化证据由程序实际查询，避免直接策略JSON跳过工具。
        # 记录调用主体；不将程序预查询表述为模型自主调用。
        for name in ('query_portfolio',):
            check_budget(f'L2 {name}预查询')
            self._required_tool_results[name] = self._execute_tool(name, accident_card, {},actor='program_prequery')
            check_budget(f'L2 {name}预查询完成')
        scene_text += '\n程序已执行必需工具预查询（无需重复调用）；以下为实际返回，不是知识摘录：\n' + json.dumps(
            self._required_tool_results, ensure_ascii=False, separators=(',', ':'))
        messages.append({"role": "user", "content": scene_text})

        llm = self._get_llm_caller()  # 实验阶段: LLM不可用时直接抛出异常, 不兜底

        self._format_retry_count = 0
        result = self._run_agent_loop(llm, messages, accident_card)
        if result and result.get("solver_names"):
            logger.info(f"[L2 Planner] 策略: {result['solver_names']}, tier={result.get('tier')}")
            output = self._build_output(result, solver_scope=solver_scope)
            if optimization_objective is not None:
                output['planner_decision']['optimization_objective'] = optimization_objective
                output['planner_decision']['objective_reasoning'] = '调用方明确指定优化目标'
            output["knowledge_context"] = evidence_record(knowledge_context)
            if memory_context is not None:
                packet=copy.deepcopy(memory_context)
                packet['long_term']['knowledge']=evidence_record(knowledge_context)
                packet['counts']['knowledge_sources']=len(knowledge_context.get('sources',[]))
                packet['prompt_selection']=memory_selection
                output['memory_context']=packet
            output['tool_evidence'] = {'actor': 'program_prequery',
                                       'calls': copy.deepcopy(self._tool_events),
                                       'observations': copy.deepcopy(self._tool_observations),
                                       'format_retries': self._format_retry_count,
                                       'planning_request': {
                                           'context_version': 'karail_planning_request_v2',
                                           'user_input_supplied': user_input is not None,
                                           'optimization_objective': optimization_objective,
                                           'agent_max_tokens': DispatchEnvConfig.get('llm_params.agent_max_tokens',512)},
                                       'solver_scope': copy.deepcopy(solver_scope),
                                       'results': copy.deepcopy(self._required_tool_results)}
            return project_planning_explanation(output,explicit_objective=optimization_objective)
        # 实验阶段: LLM未输出有效策略 → 抛出明确错误, 而非静默回退规则
        raise RuntimeError("[L2 Planner] LLM未能输出有效的求解策略JSON (solver_names缺失)。请检查LLM连通性或Prompt")

    def _run_agent_loop(self, llm, messages, card) -> Optional[Dict]:
        """Agent循环 (v4.1: 支持态势感知工具 + 求解器推荐工具, 最多3轮工具调用)"""
        max_tool_rounds = DispatchEnvConfig.get("agent_workflow.max_tool_rounds", 3)
        seen_call_ids = set()
        for round_idx in range(max_tool_rounds + 1):
            resp = self._call_llm(llm, messages)
            if resp is None: return None
            # 直接输出策略JSON
            if resp.get("solver_names"): return resp
            tool_calls = resp.get("tool_calls", [])
            if resp.get('format_error') and not tool_calls and round_idx < max_tool_rounds:
                self._format_retry_count = getattr(self, '_format_retry_count', 0) + 1
                messages.append(resp['assistant_message'])
                messages.append({'role':'user', 'content':
                    '上一条未产生可解析的策略JSON。请根据已提供的程序查询返回，重新输出一个合法JSON对象；'
                    'solver_names必须为求解器名称字符串数组，solver_roles若提供必须为JSON对象。'
                    '不要在数组中使用键值对，不输出markdown标记。其他场景约束仍有效。'})
                continue
            if not tool_calls or round_idx == max_tool_rounds:
                return None
            if any(call["id"] in seen_call_ids for call in tool_calls):
                logger.warning("[L2 Planner] 工具调用 ID 在不同轮次重复")
                return None
            seen_call_ids.update(call["id"] for call in tool_calls)
            messages.append(resp["assistant_message"])
            for call in tool_calls:
                tool_name = call["name"]
                # ── 工具分派（唯一扇入：_TOOL_BACKENDS 查表）──
                if tool_name in _TOOL_BACKENDS:
                    tr = self._execute_tool(tool_name, card, call["arguments"],call_id=call['id'],actor='model_tool_call')
                else:
                    logger.warning(f"[L2 Planner] 未知工具调用: {tool_name}")
                    return None
                if tool_name in _RECOMMEND_TOOLS:
                    observation = (
                        _L2_SKELETON_TEXT["tool_recommend_head"].format(
                            tool_name=tool_name, dump=json.dumps(tr,ensure_ascii=False))
                        + _L2_USER_TEXT["tool_recommend_tail"])
                else:
                    self._awareness_cache[tool_name] = tr
                    observation_json = canonical_json(self._record_tool_observation(call, tr))
                    if tr.get("success"):
                        observation = (
                            _L2_SKELETON_TEXT["awareness_result_head"].format(
                                tool_name=tool_name,
                                dump=observation_json)
                            + _L2_USER_TEXT["awareness_success_tail"])
                    else:
                        observation = (
                            _L2_SKELETON_TEXT["awareness_result_head"].format(
                                tool_name=tool_name, dump=observation_json)
                            + _L2_USER_TEXT["tool_error_tail"])
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": observation})

        return None

    def _record_tool_observation(self, call, result):
        """Separate the bounded model view from complete per-call checkpoint data."""
        preview = bounded_json_preview(result)
        event = next((row for row in reversed(self._tool_events)
            if row['call_id'] == call['id'] and row['tool'] == call['name']), {})
        observation = {'contract_version': 'karail_l2_tool_observation_v1',
            'tool': call['name'], 'call_id': call['id'], 'success': result['success'],
            'actor': event.get('actor'), 'execution_id': event.get('execution_id'),
            'read_provenance': copy.deepcopy(result.get('read_provenance')), 'result': preview}
        self._tool_observations.append({'tool': call['name'], 'call_id': call['id'],
            'arguments': copy.deepcopy(call['arguments']), 'result': copy.deepcopy(result),
            'model_observation': copy.deepcopy(observation),
            'presentation': '有省略的结构化预览' if preview['truncated'] else '完整工具结果'})
        return observation

    def _call_llm(self, llm, messages) -> Optional[Dict]:
        try:
            max_tokens = DispatchEnvConfig.get("llm_params.agent_max_tokens", 512)
            temperature = DispatchEnvConfig.get("llm_params.agent_temperature", 0.1)
            resp = llm.call_with_tools(messages=messages, tools=TOOLS,
                                       max_tokens=max_tokens, temperature=temperature)
        except TimeoutError:
            raise
        except Exception as e: logger.error(f"LLM: {e}"); return None
        try:
            resp = normalize_tool_response(resp if isinstance(resp, dict) else {"content": str(resp)})
        except (ValueError, TypeError) as exc:
            logger.warning("[L2 Planner] 无效工具响应: %s", exc)
            return None
        if resp["tool_calls"]:
            tc = resp["tool_calls"][0]
            return {**resp, "tool_called": tc["name"], "solver_names": [],
                    "tool_args": tc["arguments"]}
        parsed = self._parse_output(resp.get("content") or "")
        if parsed and parsed.get('solver_names'):
            return parsed
        return {**resp, 'solver_names': [], 'format_error': True}

    def _execute_tool(self, tool_name: str, card, tool_args: Dict, *,call_id=None,actor='program') -> Dict:
        """工具执行的唯一扇入点：按 _TOOL_BACKENDS 查表分派。"""
        from harness.tool_runtime import ToolRuntime
        schema = next((tool["function"]["parameters"] for tool in TOOLS
                      if tool["function"]["name"] == tool_name),{})
        # L2 retains its accident-card defaults for omitted required fields.
        cached = getattr(self, '_required_tool_results', {}).get(tool_name)
        source=next((event['call_id'] for event in reversed(self._tool_events)
            if event['tool']==tool_name and not event['cache_hit'] and event['status'] in ('completed','failed')),None)
        def execute():
            if cached is not None:return copy.deepcopy(cached)
            kind,target=_TOOL_BACKENDS[tool_name]
            return getattr(self,target)(card) if kind=='inline' else self._exec_awareness_tool(target,card,tool_args)
        runtime=ToolRuntime(_TOOL_BACKENDS,argument_validator=validate_tool_arguments,budget_check=check_budget,
            observer=self._tool_events.append)
        try:
            return runtime.invoke(tool_name,tool_args,execute,schema={**schema,'required':[]},
                result_validator=lambda payload:self._validate_tool_result(tool_name,payload),
                call_id=call_id,actor=actor,access='planning_reference',result_contract='karail_l2_reference_v1',
                cache_hit=cached is not None,source_call_id=source if cached is not None else None)
        except (ValueError,PermissionError) as error:return {'success':False,'error':str(error)}

    @staticmethod
    def _validate_tool_result(name,payload):
        if name in _AWARENESS_TOOLS:
            if not isinstance(payload.get('success'),bool):raise ValueError('态势工具缺少布尔success')
            if payload['success'] and not isinstance(payload.get('data'),dict):raise ValueError('态势工具data须为对象')
        elif name=='query_portfolio':
            if not isinstance(payload.get('available'),bool) or not isinstance(payload.get('matched'),bool):raise ValueError('Portfolio结果缺少可用性或匹配标记')
        elif name=='query_similar_cases':
            if not isinstance(payload.get('available'),bool):raise ValueError('案例结果缺少可用性标记')

    def _exec_awareness_tool(self, tool_name: str, card, tool_args: Dict) -> Dict:
        """执行态势感知工具 — 经自持技能注册表（技能实例只构造一次，不再按调用重建）"""
        try:
            arguments = dict(tool_args)
            if tool_name in ("get_train_status", "check_impact_cascade"):
                arguments.setdefault("train_id", (card.affected_train_ids or [None])[0])
                if not arguments["train_id"]:
                    return {"success": False, "error": "缺少train_id参数"}
            if tool_name == "check_impact_cascade":
                arguments.setdefault("station_code", card.location_code or "")
                arguments.setdefault("delay_minutes", card.expected_duration or 0)
            if tool_name == "query_timetable":
                arguments.setdefault("train_id", "")
                arguments.setdefault("station_code", "")
            result = self._registry.execute(tool_name, arguments, accident_card=card)

            return {"success": result.success,
                    "data": result.delay_statistics if result.success else {},
                    "read_provenance": result.solver_metadata.get('read_provenance'),
                    "message": result.message}

        except TimeoutError:
            raise
        except Exception as e:
            logger.error(f"[L2 Planner] 态势感知工具 {tool_name} 执行失败: {e}")
            return {"success": False, "error": str(e)}

    def _format_feedback(self, fb: Dict) -> str:
        """格式化结构化ARDO反馈"""
        reason = fb.get("rollback_reason", "")
        ftype = fb.get("failure_type", "")
        fsolver = fb.get("failed_solver", "")
        fmetric = fb.get("failed_metric", "")
        actual = fb.get("actual_value", ""); threshold = fb.get("threshold", "")
        fixes = fb.get("suggested_fixes", [])
        if isinstance(fixes, str):
            fixes = [fixes]
        if not isinstance(fixes, list):
            fixes = []
        fixes = [str(fix) for fix in fixes]

        parts = [_L2_FEEDBACK_TEXT["feedback_head"].format(reason=reason)]
        if ftype: parts.append(_L2_FEEDBACK_TEXT["feedback_type_line"].format(ftype=ftype))
        if fsolver: parts.append(_L2_FEEDBACK_TEXT["feedback_solver_line"].format(fsolver=fsolver))
        if fmetric and actual != "" and threshold != "" and actual is not None and threshold is not None:
            parts.append(_L2_FEEDBACK_TEXT["feedback_metric_line"].format(
                fmetric=fmetric, actual=actual, threshold=threshold))
        if fixes: parts.append(_L2_FEEDBACK_TEXT["feedback_fixes_line"].format(fixes="; ".join(fixes)))
        parts.append(_L2_USER_TEXT["self_refine_instruction"])
        return "\n".join(parts)

    def _exec_query_portfolio(self, card) -> Dict:
        """Portfolio v2 在线 KNN（真实验编译链路：card→编译DelayInjection→在线FCFS→族内KNN+OOD）。

        边界承诺：越族/站点或区间不可解析/列车不在canonical经停/无时长/编译失败/OOD/异常
        → matched=False(reason 透出)，不抛异常；matched=True 时缓存参数建议供 _build_output。
        """
        try:
            from railway_agent.portfolio.bridge import query_portfolio
            tr = query_portfolio(card, planner_ctx=None,
                                 trains=self.trains, stations=self.stations)
            if tr.get("matched"):
                # 缓存 Portfolio 参数建议，供 _build_output 使用（审计项5整改语义保留）
                self._portfolio_params = {
                    "suggested_time_limit": tr.get("suggested_time_limit"),
                    "suggested_optimality_gap": tr.get("suggested_optimality_gap", 0.05),
                }
            else:
                # 降级：清空可能残留的上一轮参数建议，避免跨轮错配
                self._portfolio_params = {}
            return tr
        except TimeoutError:
            raise
        except Exception as e:
            logger.error(f"[L2 Planner] query_portfolio(v2) 执行失败: {e}")
            self._portfolio_params = {}
            return {"available": True, "matched": False, "reason": "internal",
                    "detail": f"{type(e).__name__}: {e}"}

    def _exec_query_cases(self, card) -> Dict:
        """查询历史成功案例 (v5.1: 案例闭环)"""
        try:
            from railway_agent.case_retriever import CaseRetriever
            retriever = CaseRetriever()
            fp = {
                "scene_category": card.scene_category or "",
                "fault_type": card.fault_type or "",
                "location_code": card.location_code or "",
                "expected_duration": card.expected_duration or 0,
                "affected_train_ids": card.affected_train_ids or [],
            }
            matches = retriever.retrieve_similar_cases(fp, top_k=3)
            if matches:
                top = matches[0]
                case_data = top.get("case", {})
                decision = case_data.get("decision_trace", {})
                outcome = case_data.get("outcome", {})
                return {"available": True, "matched": len(matches),
                        "top_solver": decision.get("selected_solver", "unknown"),
                        "top_objective": decision.get("optimization_objective", ""),
                        "top_metrics": outcome.get("metrics", {}),
                        "similarity": top.get("similarity", 0),
                        "reasoning": decision.get("l2_reasoning", "")[:300]}
            return {"available": True, "matched": 0}
        except TimeoutError:
            raise
        except Exception as e:
            return {"available": False, "error": str(e)}

    def _parse_output(self, raw: str) -> Optional[Dict]:
        if not isinstance(raw, str):
            return None
        raw = raw.strip()
        if raw.startswith("```"):
            lines = raw.split("\n")
            # Remove opening fence line (e.g. ```json)
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            # Remove closing fence line (handle trailing newline)
            if lines and lines[-1].strip() in ("```",):
                lines = lines[:-1]
            raw = "\n".join(lines).strip()
        try: data = json.loads(raw)
        except json.JSONDecodeError:
            m = re.search(r'\{[^{}]*"solver_names"[^{}]*\}', raw)
            if m:
                try: data = json.loads(m.group())
                except json.JSONDecodeError: return None
            else: return None
        if not isinstance(data, dict) or "solver_names" not in data:
            return None
        if not isinstance(data["solver_names"], list):
            return None
        data.setdefault("tier","medium"); data.setdefault("optimization_objective","min_total_delay")
        data.setdefault("reasoning",""); data.setdefault("confidence",0.7)
        data.setdefault("solver_roles",{}); data.setdefault("fallback_plan","")
        data.setdefault("objective_reasoning","")
        if not isinstance(data["solver_roles"], dict):
            data["solver_roles"] = {}
        for key in ("reasoning", "fallback_plan", "objective_reasoning"):
            if not isinstance(data[key], str):
                data[key] = ""
        confidence = data["confidence"]
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            data["confidence"] = 0.7
        if data["optimization_objective"] not in ("min_total_delay", "min_max_delay", "min_avg_delay"):
            data["optimization_objective"] = DispatchEnvConfig.get("agent_workflow.default_objective", "min_total_delay")
        from scheduler_comparison.scheduler_interface import SchedulerRegistry
        valid = set(SchedulerRegistry.list_available())
        data["solver_names"] = list(dict.fromkeys(s for s in data["solver_names"]
                                 if isinstance(s, str) and s in valid))
        if not data["solver_names"]:
            # 当前项目策略将封锁候选限制为FCFS，不等同于物理可行性证明。
            if self._accident_card and self._accident_card.scene_category == "区间封锁":
                data["solver_names"] = ["fcfs"]
            else:
                data["solver_names"] = ["fcfs", "hierarchical"]
        # 非封锁场景: 若仅推荐fcfs单一求解器, 追加hierarchical作为优化基线对比
        # (单一fcfs导致L3无优化执行, L4无法评估改善量)
        elif (len(data["solver_names"]) == 1
              and data["solver_names"][0] == "fcfs"
              and not (self._accident_card and self._accident_card.scene_category == "区间封锁")):
            data["solver_names"].append("hierarchical")
            data.setdefault("solver_roles", {})
            data["solver_roles"]["hierarchical"] = "优化基线(fcfs无改善空间时至少有一个优化求解器对比)"
        if data["tier"] not in ("high","medium","low","accept_best"): data["tier"] = "medium"
        return data

    def _build_output(self, o: Dict, *, solver_scope=None) -> Dict[str, Any]:
        card = self._accident_card
        sn = o["solver_names"]
        # P0既有规则：安全基线始终第一；模型已返回FCFS也需校正顺序。
        sn = ['fcfs'] + [solver for solver in sn if solver != 'fcfs']
        if self._banned_solvers:
            sn = [s for s in sn if s not in self._banned_solvers or s == "fcfs"]
        scope = _solver_scope(None) if solver_scope is None else solver_scope
        # Apply after parser defaults/FCFS insertion, so neither can reintroduce
        # a solver incompatible with this task's input scope.
        sn = [name for name in sn if name in scope['allowed_solvers']]
        tier = o["tier"]; delay = card.expected_duration or 0
        affected = len(card.affected_train_ids or [])

        # Portfolio 参数建议（审计项5整改：Portfolio time_limit/gap → L2 输出）
        pf_time = self._portfolio_params.get("suggested_time_limit")
        pf_gap = self._portfolio_params.get("suggested_optimality_gap")
        default_time = DispatchEnvConfig.get("agent_workflow.l2_time_limit_default", 120)
        default_gap = DispatchEnvConfig.get("agent_workflow.l2_optimality_gap_default", 0.05)

        recs = [{"solver":s, "priority":i+1,
                 "time_limit": pf_time if (pf_time and i == 0) else default_time,
                 "optimality_gap": pf_gap if (pf_gap and s == "mip") else default_gap,
                 "role": o.get("solver_roles", {}).get(s, ""),
                 "reasoning": o.get("reasoning", "")}
                for i, s in enumerate(sn)]

        planner_decision = {
            "recommended_solvers": recs,
            "solver_scope": copy.deepcopy(scope),
            "optimization_objective": o.get("optimization_objective", "min_total_delay"),
            "objective_reasoning": o.get("objective_reasoning", ""),
            "fallback_plan": o.get("fallback_plan", ""),
            "agent_reasoning": o.get("reasoning", ""),
            "decision_tier": tier,
            "agent_confidence": o.get("confidence", 0.7),
            # 态势感知结果 (供L4评估参考, L3不消费)
            "awareness_data": self._awareness_cache if self._awareness_cache else None,
        }
        return {"planner_decision": planner_decision,
                "agent_trace": [{"tier": tier, "confidence": o.get("confidence", 0.7),
                                 "delay": delay, "affected": affected}],
                "response_source": "Planner v5.0 (DPER + Info Priority)"}

