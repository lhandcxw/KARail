"""Deterministic L1 fact retrieval for train, topology, and timetable evidence."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


from config import DispatchEnvConfig

FACT_ROOT = Path(__file__).resolve().parents[2] / DispatchEnvConfig.get("rag.facts.root")
TRAIN_PATTERN = re.compile(r"(?<![A-Z0-9])([GCDZ]\d+)(?![A-Z0-9])", re.IGNORECASE)
CODE_PATTERN = re.compile(r"(?<![A-Z])([A-Z]{3})(?![A-Z])")


@dataclass(frozen=True)
class L1FactEvidence:
    lines: list[str]
    has_train_scope: bool
    has_topology: bool
    has_timetable: bool
    source_files: dict[str, str] = field(default_factory=dict)


class L1FactRetriever:
    """Read only the structured L1 fact package and emit compact evidence lines."""

    def __init__(self, fact_root: Path = FACT_ROOT) -> None:
        self.fact_root = Path(fact_root)
        self.source_files = {}
        self._load()

    def _load_json(self, name: str) -> dict[str, Any]:
        path = self.fact_root / name
        raw = path.read_bytes()
        self.source_files[path.name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw.decode("utf-8-sig"))

    def _load(self) -> None:
        topology = self._load_json("topology.json")
        stations = self._load_json("station_code_map.json")["stations"]
        registry = self._load_json("train_registry.json")
        timetable = self._load_json("timetable.json")
        self.nodes_by_code = {
            row["code"]: {"station_code": row["code"], "station_name": row["name"],
                          "aliases": [row["name"]] + row.get("aliases", [])}
            for row in stations}
        self.nodes_by_alias = {alias: node for node in self.nodes_by_code.values()
                               for alias in node["aliases"] if alias}
        self.sections = {}
        for left, right in topology["adjacent_pairs"]:
            section_code = f"{left}-{right}"
            for first, second in ((left, right), (right, left)):
                self.sections[f"{first}-{second}"] = {
                    "section_code": section_code,
                    "from_station_name": self.nodes_by_code[first]["station_name"],
                    "to_station_name": self.nodes_by_code[second]["station_name"]}
        self.valid_trains = {row["train_id"] for row in registry["trains"]}
        self.train_to_stations = {}
        self.section_to_trains = {}
        for row in timetable["trains_schedule"]:
            sequence = [stop["station_code"] for stop in row["stops"]]
            self.train_to_stations[row["train_id"]] = set(sequence)
            for first, second in zip(sequence, sequence[1:]):
                section = self.sections.get(f"{first}-{second}")
                if section:
                    self.section_to_trains.setdefault(section["section_code"], set()).add(row["train_id"])

    def retrieve(self, raw_user_input: str) -> L1FactEvidence:
        trains = self._extract_trains(raw_user_input)
        nodes = self._extract_nodes(raw_user_input)
        section = self._extract_section(raw_user_input, nodes)
        lines = []

        for train_id in trains:
            lines.append(f"train_check: {train_id} -> in_scope={'true' if train_id in self.valid_trains else 'false'}")

        if section is not None:
            lines.append(
                "topology_check: "
                f"{section['from_station_name']}-{section['to_station_name']} -> "
                f"valid=true, location_type=section, section_code={section['section_code']}"
            )
            for train_id in trains:
                relation = "passes" if train_id in self.section_to_trains.get(section["section_code"], set()) else "does_not_pass"
                lines.append(f"timetable_check: {train_id} {relation} section {section['section_code']}")
        elif len(nodes) == 1:
            node = nodes[0]
            code = node["station_code"]
            lines.append(
                f"topology_check: {node['station_name']} -> valid=true, location_type=station, "
                f"station_code={code}, affected_section={code}-{code}"
            )
            for train_id in trains:
                relation = "stops_at" if code in self.train_to_stations.get(train_id, set()) else "does_not_stop_at"
                lines.append(f"timetable_check: {train_id} {relation} station {code}")

        return L1FactEvidence(
            lines=lines,
            has_train_scope=bool(trains) and all(train_id in self.valid_trains for train_id in trains),
            has_topology=section is not None or len(nodes) == 1,
            has_timetable=bool(trains) and (
                all(train_id in self.section_to_trains.get(section["section_code"], set()) for train_id in trains)
                if section is not None else len(nodes) == 1 and all(
                    nodes[0]["station_code"] in self.train_to_stations.get(train_id, set()) for train_id in trains)),
            source_files=dict(self.source_files),
        )

    @staticmethod
    def render_user_context(raw_user_input: str, evidence_lines: list[str]) -> str:
        if not evidence_lines:
            return f"调度员原始输入：{raw_user_input}"
        return (
            f"调度员原始输入：{raw_user_input}\n\n"
            "系统外部证据（由结构化事实检索/RAG提供，不是调度员输入）：\n"
            + "\n".join(f"- {line}" for line in evidence_lines)
        )

    @staticmethod
    def _extract_trains(text: str) -> list[str]:
        return list(dict.fromkeys(match.upper() for match in TRAIN_PATTERN.findall(text)))

    def _extract_nodes(self, text: str) -> list[dict[str, Any]]:
        matches: list[tuple[int, dict[str, Any]]] = []
        for code_match in CODE_PATTERN.finditer(text.upper()):
            node = self.nodes_by_code.get(code_match.group(1))
            if node:
                matches.append((code_match.start(), node))
        for alias, node in self.nodes_by_alias.items():
            start = text.find(alias)
            if start >= 0:
                matches.append((start, node))
        ordered = []
        seen = set()
        for _, node in sorted(matches, key=lambda item: item[0]):
            code = node["station_code"]
            if code not in seen:
                seen.add(code)
                ordered.append(node)
        return ordered

    def _extract_section(self, text: str, nodes: list[dict[str, Any]]) -> dict[str, Any] | None:
        if len(nodes) != 2:
            return None
        candidate_code = f"{nodes[0]['station_code']}-{nodes[1]['station_code']}"
        return self.sections.get(candidate_code)


_instance: L1FactRetriever | None = None


def get_l1_fact_retriever() -> L1FactRetriever:
    global _instance
    if _instance is None:
        _instance = L1FactRetriever()
    return _instance
