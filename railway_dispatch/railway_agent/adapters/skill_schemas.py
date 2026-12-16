"""Ordered tool contracts shared by Agent, LangChain and MCP adapters."""
import logging

from railway_agent.prompts.prompt_loader import PromptLoader

logger = logging.getLogger(__name__)

READ_ONLY_TOOL_NAMES = frozenset({"get_train_status", "query_timetable", "quick_line_overview",
                                 "check_impact_cascade", "network_status"})

# Light Mode 工具 schema 文本单一权威源 templates.yaml light_mode.tool_descriptions；
# 缺名降级空串+告警（该顶层键在 PromptManager 的 _PROMPT_LOADER_ONLY_IDS 中被整段跳过）
_LIGHT_MODE_TEXTS = PromptLoader.get_prompt("light_mode")
_LIGHT_TOOL_DESCRIPTIONS = {k: v for k, v in
                            (_LIGHT_MODE_TEXTS.get("tool_descriptions") or {}).items()
                            if isinstance(v, str)}
for _k in sorted(READ_ONLY_TOOL_NAMES):
    if _k not in _LIGHT_TOOL_DESCRIPTIONS:
        logger.warning(f"[SkillRegistry] 模板缺 tool_descriptions: {_k}")
        _LIGHT_TOOL_DESCRIPTIONS[_k] = ""

# 工具参数 property-description 单一权威源 templates.yaml light_mode.tool_param_descriptions；
# 归一为内部扁平键（f"{tool}.{prop}"，仅供本模块索引，非 YAML 路径），缺名降级空串+告警
_LIGHT_TOOL_PARAM_DESCRIPTIONS = {}
for _tool, _props in (_LIGHT_MODE_TEXTS.get("tool_param_descriptions") or {}).items():
    if not isinstance(_props, dict):
        continue
    for _prop, _desc in _props.items():
        if isinstance(_desc, str):
            _LIGHT_TOOL_PARAM_DESCRIPTIONS[f"{_tool}.{_prop}"] = _desc
for _k in ("get_train_status.train_id", "query_timetable.train_id",
           "query_timetable.station_code", "network_status.query_type",
           "network_status.station_code", "network_status.train_id",
           "network_status.delay_minutes"):
    if _k not in _LIGHT_TOOL_PARAM_DESCRIPTIONS:
        logger.warning(f"[SkillRegistry] 模板缺 tool_param_descriptions: {_k}")
        _LIGHT_TOOL_PARAM_DESCRIPTIONS[_k] = ""


def _tool(name, description, properties, required=None):
    parameters = {"type": "object", "properties": properties}
    if required is not None:
        parameters["required"] = required
    parameters["additionalProperties"] = False
    return {"name": name, "description": description, "parameters": parameters}


def _solver_options(schedulers, *, describe=False):
    solver = {"type": "string", "enum": list(schedulers)}
    if describe:
        solver["description"] = "求解器类型"
    return {
        "solver": solver,
        "optimization_objective": {"type": "string", "enum": ["min_max_delay", "min_total_delay", "min_avg_delay"]},
        "time_limit": {"type": "integer", "minimum": 1},
        "optimality_gap": {"type": "number", "minimum": 0, "maximum": 1},
    }


def _dispatch_tools(schedulers):
    return [
        _tool(
            'dispatch_solve_skill',
            (
                "通用调度求解技能。支持参数化选择求解器（mip/fcfs/max-delay-first/hierarchical/ils/alns/ga/pso）"
                "和配置参数（优化目标、时间限制、最优性间隙）。"
            ),
            {
                "train_ids": {"type": "array", "items": {"type": "string"}, "description": "受影响的列车ID列表"},
                "station_codes": {"type": "array", "items": {"type": "string"}, "description": "相关车站编码列表"},
                "delay_injection": {
                    "type": "object",
                    "description": "延误注入数据",
                    "properties": {
                        "scenario_type": {"type": "string"},
                        "injected_delays": {"type": "array"},
                        "solver_config": {
                            "type": "object",
                            "properties": _solver_options(schedulers)
                        }
                    }
                }
            },
            ["train_ids", "station_codes", "delay_injection"],
        ),
        _tool(
            'compare_strategies_skill',
            "运行多个求解策略并对比结果，自动选出最优方案。适用于需要在速度和最优性之间权衡的场景。",
            {
                "train_ids": {"type": "array", "items": {"type": "string"}},
                "station_codes": {"type": "array", "items": {"type": "string"}},
                "delay_injection": {"type": "object"},
                "strategies": {"type": "array", "items": {"type": "string"}, "description": "要求对比的求解器列表，如 ['fcfs', 'mip']"},
                "time_budget": {"type": "integer", "description": "对比总时间预算（秒），默认300"}
            },
            ["train_ids", "station_codes", "delay_injection"],
        ),
    ]


def _awareness_tools():
    return [
        _tool(
            'get_train_status',
            _LIGHT_TOOL_DESCRIPTIONS["get_train_status"],
            {
                "train_id": {"type": "string",
                             "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["get_train_status.train_id"]}
            },
            ["train_id"],
        ),
        _tool(
            'query_timetable',
            _LIGHT_TOOL_DESCRIPTIONS["query_timetable"],
            {
                "train_id": {"type": "string",
                             "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["query_timetable.train_id"]},
                "station_code": {"type": "string",
                                 "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["query_timetable.station_code"]}
            },
        ),
        _tool(
            'network_status',
            _LIGHT_TOOL_DESCRIPTIONS["network_status"],
            {
                "query_type": {"type": "string",
                               "enum": ["overview", "station", "train", "location", "impact"],
                               "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["network_status.query_type"]},
                "station_code": {"type": "string",
                                 "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["network_status.station_code"]},
                "train_id": {"type": "string",
                             "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["network_status.train_id"]},
                "delay_minutes": {"type": "number", "minimum": 0,
                                  "description": _LIGHT_TOOL_PARAM_DESCRIPTIONS["network_status.delay_minutes"]}
            },
        ),
        _tool(
            'assess_impact',
            (
                "评估事故的全局影响。分析直接影响列车数、延误传播风险、"
                "即将到达的列车数，返回量化的紧急程度和策略建议。"
                "建议在决策前首先调用此工具获取数据支撑。"
            ),
            {},
            [],
        ),
        _tool(
            'quick_line_overview',
            _LIGHT_TOOL_DESCRIPTIONS["quick_line_overview"],
            {},
            [],
        ),
        _tool(
            'check_impact_cascade',
            _LIGHT_TOOL_DESCRIPTIONS["check_impact_cascade"],
            {
                "train_id": {"type": "string"},
                "station_code": {"type": "string"},
                "delay_minutes": {"type": "number", "minimum": 0}
            },
            ["train_id", "station_code"],
        ),
    ]


def _planning_tools(schedulers):
    return [
        _tool(
            'generate_dispatch_notice',
            "根据事故卡生成需人工复核的事故信息告知草稿，不生成调度指令。",
            {
                "audience": {
                    "type": "string",
                    "enum": ["station", "driver", "control_center"],
                    "description": "通知受众：station(车站值班员), driver(列车司机), control_center(行车调度台)"
                }
            },
            [],
        ),
        _tool(
            'run_solver',
            (
                "执行单个求解器进行调度优化。可精确控制求解器类型、优化目标和参数。"
                "MIP适合小规模非紧急场景（全局最优但慢），FCFS适合紧急响应（秒级）。"
            ),
            _solver_options(schedulers, describe=True),
            ["solver"],
        ),
        _tool(
            'compare_strategies',
            (
                "基于场景特征和优化目标推荐求解器及参数配置。"
                "按规模和时间预算，执行小规模比较或规则推荐；不返回最终调度运行图。"
                "适用于需要快速确定求解策略的场景。"
            ),
            {
                "strategies": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "小规模实测时的候选求解器，空列表采用默认候选。规则推荐和兜底不受该列表限制。"
                },
                "optimization_objective": {
                    "type": "string",
                    "enum": ["min_max_delay", "min_total_delay", "min_avg_delay"]
                },
                "time_budget": {"type": "integer", "minimum": 1}
            },
            [],
        ),
    ]


def build_skill_definitions(schedulers):
    """Keep the original publication order, including optional vs empty required lists."""
    functions = [*_dispatch_tools(schedulers), *_awareness_tools(), *_planning_tools(schedulers)]
    definitions = {item["name"]: item for item in functions}
    if len(definitions) != len(functions):
        raise ValueError("工具名称重复")
    return definitions
