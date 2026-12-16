"""Public workflow exports, resolved only when requested."""

from importlib import import_module

_EXPORTS = {
    'Layer1DataModeling': 'railway_agent.workflow.layer1_data_modeling',
    'Layer2Planner': 'railway_agent.workflow.layer2_planner',
    'Layer3Scheduler': 'railway_agent.workflow.layer3_scheduler',
    'Layer4Evaluation': 'railway_agent.workflow.layer4_evaluation',
    'IntentRouter': 'railway_agent.workflow.intent_router',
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
