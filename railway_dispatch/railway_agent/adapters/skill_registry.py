# -*- coding: utf-8 -*-
"""
技能注册表（Agent 框架版）

管理可用的 Skills 工具，提供执行接口和 JSON Schema。
"""

from copy import deepcopy
from functools import cached_property
from typing import Dict, List, Any, Optional
import logging

from .skills import (
    create_skills,
    execute_skill,
    DispatchSkillOutput,
    BaseDispatchSkill
)
from .skill_schemas import READ_ONLY_TOOL_NAMES, build_skill_definitions
from railway_agent.adapters.tool_protocol import validate_tool_arguments

try:
    from scheduler_comparison.scheduler_interface import SchedulerRegistry
    _SCHEDULER_REGISTRY_AVAILABLE = True
except ImportError:
    _SCHEDULER_REGISTRY_AVAILABLE = False
    SchedulerRegistry = None

logger = logging.getLogger(__name__)


class SkillRegistry:
    """
    技能注册表（Agent 框架版）

    管理所有可用 Skills，提供 JSON Schema 和执行接口。
    """

    def __init__(self, trains=None, stations=None, *, read_provider=None, read_provenance=None, network_state=None):
        self.trains = trains
        self.stations = stations
        self.read_provider = read_provider
        self.read_provenance, self.network_state = read_provenance, network_state
        self.skills: Dict[str, BaseDispatchSkill] = create_skills(trains, stations)
        self._available_schedulers = self._discover_schedulers()
        logger.info(f"技能注册表初始化完成，共 {len(self.skills)} 个技能，可用调度器: {self._available_schedulers}")

    def _discover_schedulers(self) -> List[str]:
        """动态发现可用调度器列表"""
        if _SCHEDULER_REGISTRY_AVAILABLE and SchedulerRegistry is not None:
            try:
                schedulers = SchedulerRegistry.list_available()
                # 去重并过滤掉不可用的
                unique = sorted(set(schedulers))
                # 排除已废弃或暂不可用的
                excluded = {"rl", "reinforcement_learning", "spt", "srpt", "fsfs", "custom",
                            "baseline", "no-op"}
                return [s for s in unique if s not in excluded]
            except Exception as e:
                logger.warning(f"从 SchedulerRegistry 发现调度器失败: {e}")
        # 兜底：仅返回实际部署的调度器
        return ["fcfs", "hierarchical", "max-delay-first", "mip"]

    @cached_property
    def _definitions(self):
        return build_skill_definitions(self._available_schedulers)

    def get_tools_schema(self, *, read_only=False) -> List[Dict[str, Any]]:
        """Return isolated tool descriptions. The registry owns its validation schemas."""
        return [{"type": "function", "function": deepcopy(definition)}
                for name, definition in self._definitions.items()
                if not read_only or name in READ_ONLY_TOOL_NAMES]

    def execute(self, tool_name: str, arguments: Dict[str, Any], *, tool_call_id=None, **kwargs) -> DispatchSkillOutput:
        """执行指定的工具"""
        if tool_name in READ_ONLY_TOOL_NAMES and not kwargs:
            from .langchain_tools import LangChainReadTools
            from pydantic import TypeAdapter
            if not hasattr(self,'_langchain_read_tools'):
                self._langchain_read_tools=LangChainReadTools(
                    [item['function'] for item in self.get_tools_schema(read_only=True)],
                    self._execute_direct)
            message=self._langchain_read_tools.invoke(tool_name,arguments,call_id=tool_call_id)
            return TypeAdapter(DispatchSkillOutput).validate_python(message.artifact)
        return self._execute_direct(tool_name,arguments,**kwargs)

    def _execute_direct(self, tool_name: str, arguments: Dict[str, Any], **kwargs) -> DispatchSkillOutput:
        schema = self._definitions.get(tool_name, {}).get("parameters", {})
        try:
            validate_tool_arguments(arguments, schema)
        except ValueError as exc:
            return DispatchSkillOutput({}, {}, 0.0, False, f"工具参数无效: {exc}", tool_name)
        train_ids = arguments.get("train_ids", [])
        station_codes = arguments.get("station_codes", [])
        delay_injection = arguments.get("delay_injection", {})
        optimization_objective = arguments.get("optimization_objective", "min_max_delay")

        # 自动收集所有非标准参数作为 extra_kwargs
        known_keys = {"train_ids", "station_codes", "delay_injection", "optimization_objective"}
        extra_kwargs = {k: v for k, v in arguments.items() if k not in known_keys}
        # 合并外部传入的 kwargs（如 accident_card、network_snapshot）
        extra_kwargs.update(kwargs)

        skills = self.skills
        provenance = self.read_provenance if tool_name in READ_ONLY_TOOL_NAMES or tool_name=='assess_impact' else None
        if self.network_state is not None and tool_name in ('network_status','assess_impact'):
            extra_kwargs['network_state'] = self.network_state
        if tool_name in READ_ONLY_TOOL_NAMES and self.read_provider is not None and not kwargs:
            from .skill_impl.factory import create_read_skills
            from railway_agent.network_state import NetworkStateProvider
            from railway_agent.orchestration.workspace_queries import scoped_read_view
            view = scoped_read_view(self.read_provider)
            skills = create_read_skills(view.trains, view.stations)
            provenance = view.provenance
            extra_kwargs['network_state'] = NetworkStateProvider.from_timetable(view.trains, view.stations)
            if tool_name == 'query_timetable':
                extra_kwargs['timetable_type'] = 'effective'

        result = execute_skill(
            skill_name=tool_name,
            skills=skills,
            train_ids=train_ids,
            station_codes=station_codes,
            delay_injection=delay_injection,
            optimization_objective=optimization_objective,
            **extra_kwargs
        )
        if provenance is not None:
            result.solver_metadata = dict(result.solver_metadata, read_provenance=provenance)
        return result


# ============================================
# 全局实例
# ============================================

_skill_registry: Optional[SkillRegistry] = None


def get_skill_registry(trains=None, stations=None) -> SkillRegistry:
    """获取技能注册表实例（单例模式）

    数据补全：单例一旦以空数据建成，后续调用即便带真实数据也取不回（先构造者定终身）。
    故本次调用带真实 trains 而现存单例缺数据时，补齐并重建技能表。
    """
    global _skill_registry
    if _skill_registry is None:
        from railway_agent.orchestration.workspace_queries import product_timetable_view
        _skill_registry = SkillRegistry(trains, stations, read_provider=product_timetable_view)
    elif trains is not None and _skill_registry.trains is None:
        _skill_registry.trains = trains
        _skill_registry.stations = stations
        _skill_registry.skills = create_skills(trains, stations)
    return _skill_registry
