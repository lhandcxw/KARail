"""Rolling timetable state and public scheduling API.

State loading requires only the clock helpers and data classes. Orchestration,
diagram storage and day scenarios are resolved when explicitly requested.
"""
from importlib import import_module

from ._core import _time_str_to_seconds, _sec_to_time_str, logger
from .state import DispatchOrderType, DispatchOrder, ScheduleState

_EXPORTS = {
    "RollingHorizonScheduler": ".scheduler",
    "DiagramStore": ".diagram_store",
    "DayScenarioEvent": ".day_scenario",
    "DayScenario": ".day_scenario",
    "DayScenarioRunner": ".day_scenario",
    "create_beijing_guangzhou_day_scenarios": ".day_scenario",
}

__all__ = [
    "RollingHorizonScheduler",
    "ScheduleState",
    "DiagramStore",
    "DispatchOrderType",
    "DispatchOrder",
    "DayScenarioEvent",
    "DayScenario",
    "DayScenarioRunner",
    "create_beijing_guangzhou_day_scenarios",
]


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
