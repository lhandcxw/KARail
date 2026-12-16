"""Bind native dispatch stages to the timetable version carried by a task lease."""
from dataclasses import dataclass, replace
from typing import Any

from .services import DispatchServices


@dataclass(frozen=True)
class DispatchStages:
    layer1: Any
    layer3: Any
    layer4: Any

    @classmethod
    def create(cls):
        from railway_agent.workflow import Layer1DataModeling, Layer3Scheduler, Layer4Evaluation

        return cls(Layer1DataModeling(), Layer3Scheduler(), Layer4Evaluation())

    def bind(self, workspace, version, *, memory_provider=None):
        from models.data_models import Station, Train
        from railway_agent.workflow import Layer2Planner
        from railway_agent.workflow.dispatch_rules import (
            build_canonical_request, build_feedback, iteration_is_valid_feasible,
            iteration_policy_decision, select_best_iteration,
        )

        view = workspace.read(version)
        incident_model, timetable, registry = _bind_inputs(self.layer1, view)
        planner = Layer2Planner(timetable.trains, timetable.stations, registry=registry)
        model_incident, plan = _observed_calls(incident_model, planner, timetable, memory_provider)
        build_snapshot = workspace.snapshot_builder(version)
        baseline_trains = [Train.model_validate(row) for row in view['baseline']['trains']]
        baseline_stations = [Station.model_validate(row) for row in view['baseline']['stations']]

        def snapshot(card, user_input):
            request = build_canonical_request(card, user_input)
            return request, build_snapshot(request)

        def schedule(**kwargs):
            return self.layer3.execute(trains=baseline_trains, stations=baseline_stations, **kwargs)

        return DispatchServices(model_incident, snapshot, plan, schedule, self.layer4.execute,
                                build_feedback, iteration_policy_decision,
                                iteration_is_valid_feasible, select_best_iteration)


def bind_legacy_stages(engine, workspace, version, *, memory_provider=None):
    """Adapt the explicit synchronous-engine interface for existing library callers."""
    view = workspace.read(version)
    incident_model, timetable, registry = _bind_inputs(engine.layer1, view)
    planner = engine.layer2.for_timetable(timetable.trains, timetable.stations, registry=registry)
    model_incident, plan = _observed_calls(incident_model, planner, timetable, memory_provider)
    services = DispatchServices.from_engine(engine, snapshot_builder=workspace.snapshot_builder(version))
    return replace(services, model_incident=model_incident, plan=plan)


def _bind_inputs(layer1, view):
    from railway_agent.adapters.skill_registry import SkillRegistry
    from railway_agent.network_state import NetworkStateProvider
    from .timetable_projection import stage_timetable

    baseline = view['baseline']
    timetable, trains = stage_timetable(view)
    stations = [dict(station_id=index, **station) for index, station in enumerate(baseline['stations'], 1)]
    incident_model = layer1.for_timetable(trains, stations)
    registry = SkillRegistry(timetable.trains, timetable.stations, read_provenance=timetable.provenance,
                             network_state=NetworkStateProvider.from_timetable(timetable.trains, timetable.stations))
    return incident_model, timetable, registry


def _observed_calls(incident_model, planner, timetable, memory_provider):
    provenance = timetable.provenance
    version = provenance['workspace_version']

    def model_incident(**kwargs):
        result = incident_model.execute(**kwargs)
        result['workspace_input_version'] = version
        if isinstance(result.get('knowledge_trace'), dict):
            trace = dict(result['knowledge_trace'], workspace_version=version, reference_basis='committed_workspace')
            trace['evidence_ids'] = [entry.replace('plan_timetable.csv:', f'workspace:{version}:', 1)
                if entry.startswith('plan_timetable.csv:') else entry for entry in trace.get('evidence_ids', [])]
            result['knowledge_trace'] = trace
        return result

    def plan(**kwargs):
        if memory_provider is not None:
            kwargs['memory_context'] = memory_provider()
        result = planner.execute(**kwargs)
        result['tool_evidence'] = dict(result.get('tool_evidence', {}), workspace_input=provenance)
        return result

    return model_incident, plan
