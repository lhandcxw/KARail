"""Explicit domain dependencies; only this adapter knows the existing engine."""
from dataclasses import dataclass
from typing import Callable

from railway_agent.workflow.dispatch_rules import is_admitted


@dataclass(frozen=True)
class DispatchServices:
    model_incident: Callable
    build_snapshot: Callable
    plan: Callable
    schedule: Callable
    evaluate: Callable
    feedback: Callable
    policy_decision: Callable
    valid_candidate: Callable
    choose_best: Callable

    def admitted(self, candidate):
        return is_admitted(candidate, self.policy_decision, self.valid_candidate)

    @classmethod
    def from_engine(cls, engine, *, snapshot_builder=None):
        from railway_agent.snapshot_builder import SnapshotBuilder
        builder = snapshot_builder or SnapshotBuilder.build_with_fallback
        def snapshot(card, user_input):
            request = engine._build_canonical_request(card, user_input)
            return request, builder(request)
        def schedule(**kwargs):
            return engine.layer3.execute(trains=engine.trains_pydantic,
                                         stations=engine.stations_pydantic, **kwargs)
        return cls(engine.layer1.execute, snapshot, engine.layer2.execute, schedule,
                   engine.layer4.execute, engine._build_feedback_dict,
                   engine._iter_policy_decision, engine._iter_is_valid_feasible,
                   engine._select_best_iteration)
