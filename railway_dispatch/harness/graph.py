"""Build a stage graph without importing Web, models, solvers, or domain rules."""
import re
from contextlib import nullcontext
from typing import Sequence

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .contracts import Stage, StageState, portable_copy


def _execute_stage(stage: Stage,stage_scope=None):
    def execute(state: StageState) -> dict:
        # A failing adapter must not mutate previously checkpointed stage data.
        with stage_scope(stage.name) if stage_scope else nullcontext():
            output = stage.execute(portable_copy(state))
            if not isinstance(output, dict):
                raise TypeError(f"Stage {stage.name} must return a dictionary")
            return {"outputs": {**state["outputs"], stage.name: portable_copy(output)}}
    return execute


def _review_stage(name: str):
    def review(state: StageState) -> dict:
        response = interrupt({"kind": "stage_review", "after_stage": name,
                              "identity": state["identity"]})
        return {"reviews": {**state["reviews"], name: portable_copy(response)}}
    return review


def build_stage_graph(stages: Sequence[Stage], checkpointer, review_after=(),*,stage_scope=None):
    """Sequential foundation. Domain feedback routes belong in domain adapters."""
    names = [stage.name for stage in stages]
    if not names or len(names) != len(set(names)):
        raise ValueError("Stage names must be non-empty and unique")
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) for name in names):
        raise ValueError("Stage names must start with a letter and use letters, digits or underscores")
    if not set(review_after).issubset(names):
        raise ValueError("Review boundaries must refer to existing stages")
    graph = StateGraph(StageState)
    previous = START
    for stage in stages:
        graph.add_node(stage.name, _execute_stage(stage,stage_scope))
        graph.add_edge(previous, stage.name)
        previous = stage.name
        if stage.name in review_after:
            gate = f"_review_{stage.name}"
            graph.add_node(gate, _review_stage(stage.name))
            graph.add_edge(previous, gate)
            previous = gate
    graph.add_edge(previous, END)
    return graph.compile(checkpointer=checkpointer)
