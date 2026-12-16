"""KARail public facade; resolve domain components only when requested.

Public export names are preserved. Importing a leaf grounding or utility module
must not initialize the complete orchestration, skill and inference dependency tree.
"""
from importlib import import_module

_EXPORTS = {
    'LLMWorkflowEngine': 'railway_agent.llm_workflow_engine',
    'create_workflow_engine': 'railway_agent.llm_workflow_engine',
    'LLMAgent': 'railway_agent.agents',
    'create_llm_agent': 'railway_agent.agents',
    'AgentResult': 'railway_agent.agents',
    'Layer1DataModeling': 'railway_agent.workflow',
    'Layer2Planner': 'railway_agent.workflow',
    'Layer3Scheduler': 'railway_agent.workflow',
    'Layer4Evaluation': 'railway_agent.workflow',
    'SnapshotBuilder': 'railway_agent.snapshot_builder',
    'get_snapshot_builder': 'railway_agent.snapshot_builder',
    'SessionManager': 'railway_agent.session_manager',
    'get_session_manager': 'railway_agent.session_manager',
    'get_llm_caller': 'railway_agent.adapters.llm_adapter',
    'LLMPromptAdapter': 'railway_agent.adapters.llm_prompt_adapter',
    'get_llm_prompt_adapter': 'railway_agent.adapters.llm_prompt_adapter',
    'BaseDispatchSkill': 'railway_agent.adapters.skills',
    'AssessImpactSkill': 'railway_agent.adapters.skills',
    'DispatchSolveSkill': 'railway_agent.adapters.skills',
    'GetTrainStatusSkill': 'railway_agent.adapters.skills',
    'QueryTimetableSkill': 'railway_agent.adapters.skills',
    'create_skills': 'railway_agent.adapters.skills',
    'execute_skill': 'railway_agent.adapters.skills',
    'DispatchSkillOutput': 'railway_agent.adapters.skills',
    'SkillRegistry': 'railway_agent.adapters.skill_registry',
    'get_skill_registry': 'railway_agent.adapters.skill_registry',
}

__all__ = list(_EXPORTS)

def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
