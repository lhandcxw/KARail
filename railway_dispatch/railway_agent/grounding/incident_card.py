"""Deterministic incident-card grounding over an explicit reference snapshot.

Product extraction of the previously imported benchmark adapter. Only the field
contract, time parsing, knowledge queries and grounding are retained. Benchmark
sampling, dataset generation and evaluation entry points are excluded.
"""
from __future__ import annotations

import copy
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

FIELDS = [
    "task_type", "scene_category", "fault_type", "expected_duration",
    "duration_unit", "affected_section", "location_type", "location_code",
    "location_name", "station_name", "station_code", "affected_train_ids",
    "is_in_scope", "is_complete", "missing_fields", "ambiguity_flags",
    "rescheduling_ready", "clarification_question"
]

def hm_to_min(v: str) -> int:
    # Occupancy lookup retains its existing minute resolution for HH:MM:SS.
    h, m, *_ = map(int, v.split(":"))
    return h * 60 + m

class Knowledge:
    def __init__(self, stations: List[Dict[str, Any]], aliases: List[Dict[str, Any]],
                 trains: List[Dict[str, Any]], mapping_rows: List[Dict[str, str]], timetable_rows: List[Dict[str, str]]):
        self.stations = sorted(stations, key=lambda x: int(x["station_id"]))
        self.aliases = sorted(aliases, key=lambda x: int(x["station_idx"]))
        self.trains = trains
        self.mapping_rows = mapping_rows
        self.timetable_rows = timetable_rows
        self.codes = [x["station_code"] for x in self.stations]
        self.name_by_code = {x["station_code"]: x["station_name"] for x in self.stations}
        self.code_by_name = {x["station_name"]: x["station_code"] for x in self.stations}
        self.station_by_code = {x["station_code"]: x for x in self.stations}
        self.registry = {x["train_id"] for x in self.trains}
        self.train_by_id = {x["train_id"]: x for x in self.trains}
        self.valid_edges = set()
        for a, b in zip(self.codes, self.codes[1:]):
            self.valid_edges.add(f"{a}-{b}")
            self.valid_edges.add(f"{b}-{a}")
        self.section_name_by_code = {}
        self.section_code_by_name = {}
        for sec in self.valid_edges:
            a, b = sec.split("-")
            name = f"{self.name_by_code[a]}—{self.name_by_code[b]}区间"
            self.section_name_by_code[sec] = name
            self.section_code_by_name[name] = sec
        self.route_stations: Dict[str, Set[str]] = {}
        self.route_sections: Dict[str, Set[str]] = {}
        self.station_occ: Dict[Tuple[str, int], List[str]] = defaultdict(list)
        self.section_occ: Dict[Tuple[str, int], List[str]] = defaultdict(list)
        for train in self.trains:
            tid = train["train_id"]
            stops = train["schedule"]["stops"]
            stop_codes = [s["station_code"] for s in stops]
            self.route_stations[tid] = set(stop_codes)
            secs = set()
            for s in stops:
                a, d = hm_to_min(s["arrival_time"]), hm_to_min(s["departure_time"])
                for minute in range(a, d + 1):
                    self.station_occ[(s["station_code"], minute)].append(tid)
            for left, right in zip(stops, stops[1:]):
                sec = f"{left['station_code']}-{right['station_code']}"
                secs.add(sec)
                d, a = hm_to_min(left["departure_time"]), hm_to_min(right["arrival_time"])
                for minute in range(d + 1, a):
                    self.section_occ[(sec, minute)].append(tid)
            self.route_sections[tid] = secs

    def canonical_station_name(self, value: str) -> Optional[str]:
        v = value.strip()
        for suffix in ("站区", "车站", "站"):
            if v.endswith(suffix):
                base = v[:-len(suffix)]
                if base in self.code_by_name:
                    v = base
                    break
        return v if v in self.code_by_name else None

    def derive_location_code(self, card: Dict[str, Any]) -> Optional[str]:
        for key in ("location_code", "station_code", "affected_section"):
            value = card.get(key)
            if isinstance(value, str) and value:
                return value.upper()
        if card.get("location_type") == "station":
            value = card.get("station_name") or card.get("location_name")
            if isinstance(value, str):
                name = self.canonical_station_name(value)
                return self.code_by_name.get(name) if name else None
        if card.get("location_type") == "section":
            value = card.get("location_name")
            if isinstance(value, str):
                direct = self.section_code_by_name.get(value)
                if direct:
                    return direct
                # Resolve a section surface formed by two known corridor nodes even
                # when the pair is non-adjacent; topology validation is separate.
                m = re.fullmatch(r"(.+?)[—－-](.+?)区间", value.strip())
                if m:
                    left = self.canonical_station_name(m.group(1))
                    right = self.canonical_station_name(m.group(2))
                    if left in self.code_by_name and right in self.code_by_name:
                        return f"{self.code_by_name[left]}-{self.code_by_name[right]}"
        return None

    def occupancy_candidates(self, loc_code: str, event_time: str) -> List[str]:
        minute = hm_to_min(event_time)
        if "-" in loc_code:
            return sorted(set(self.section_occ.get((loc_code, minute), [])))
        return sorted(set(self.station_occ.get((loc_code, minute), [])))

    def route_consistent(self, train_id: str, loc_code: str) -> Optional[bool]:
        if train_id not in self.registry:
            return None
        if "-" in loc_code:
            return loc_code in self.route_sections.get(train_id, set())
        return loc_code in self.route_stations.get(train_id, set())

    def timetable_consistent(self, train_id: str, loc_code: str, event_time: str) -> Optional[bool]:
        route_ok = self.route_consistent(train_id, loc_code)
        if route_ok is not True:
            return None if route_ok is None else False
        return train_id in self.occupancy_candidates(loc_code, event_time)

    def valid_topology(self, loc_code: str) -> bool:
        return loc_code in self.valid_edges if "-" in loc_code else loc_code in self.station_by_code

def derive_event_time(user: str) -> Optional[str]:
    m = re.search(r"(?<!\d)([01]?\d|2[0-3]):[0-5]\d(?!\d)", user)
    if not m:
        return None
    h, minute = m.group(0).split(":")
    return f"{int(h):02d}:{minute}"

def apply_grounding(raw: Dict[str, Any], user: str, k: Knowledge) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    g = copy.deepcopy(raw)
    evidence: List[str] = []
    event_time = derive_event_time(user)
    loc_code = k.derive_location_code(g)
    if loc_code:
        if g.get("location_type") == "station" and loc_code in k.station_by_code:
            g["location_code"] = loc_code
            g["station_code"] = loc_code
            canonical = k.name_by_code[loc_code]
            if not g.get("station_name"):
                g["station_name"] = canonical
            if not g.get("location_name"):
                g["location_name"] = canonical
            evidence.append(f"stations.json:station_map:{loc_code}")
        elif g.get("location_type") == "section":
            g["location_code"] = loc_code
            g["affected_section"] = loc_code
            evidence.append(f"stations.json:section_map:{loc_code}")

    recovery_candidates: List[str] = []
    if not g.get("affected_train_ids") and loc_code and event_time:
        recovery_candidates = k.occupancy_candidates(loc_code, event_time)
        evidence.append(f"trains.json:timetable_candidates:{loc_code}:{event_time}")
        if len(recovery_candidates) == 1:
            g["affected_train_ids"] = recovery_candidates
            g["missing_fields"] = [x for x in g.get("missing_fields", []) if x != "affected_train_ids"]

    required_ok = (
        bool(g.get("affected_train_ids")) and g.get("location_type") in {"station", "section"}
        and bool(g.get("fault_type")) and bool(g.get("scene_category"))
        and g.get("expected_duration") is not None
    )
    g["is_complete"] = bool(required_ok and not g.get("missing_fields") and not g.get("ambiguity_flags"))
    g["task_type"] = "incident_extraction" if g["is_complete"] else "clarification_required"
    if g["is_complete"]:
        g["clarification_question"] = None

    ids = g.get("affected_train_ids") or []
    scope: Optional[bool] = all(t in k.registry for t in ids) if ids else None
    g["is_in_scope"] = scope
    if ids:
        evidence.append("trains.json:train_registry")

    topology: Optional[bool] = k.valid_topology(loc_code) if loc_code else None
    if loc_code:
        evidence.append(f"stations.json:topology:{loc_code}")

    route_consistency: Optional[bool] = None
    if ids and loc_code and scope is True and topology is True:
        vals = [k.route_consistent(t, loc_code) for t in ids]
        route_consistency = all(v is True for v in vals)
        evidence.append(f"trains.json:route_consistency:{loc_code}")

    tt_consistency: Optional[bool] = None
    if ids and loc_code and event_time and scope is True and topology is True:
        vals = [k.timetable_consistent(t, loc_code, event_time) for t in ids]
        tt_consistency = all(v is True for v in vals)
        evidence.append(f"plan_timetable.csv:timetable_consistency:{loc_code}:{event_time}")

    ready = bool(g["is_complete"] and scope is True and topology is True
                 and route_consistency is True and tt_consistency is True)
    g["rescheduling_ready"] = ready
    trace = {
        "event_time": event_time,
        "resolved_location_code": loc_code,
        "scope_valid": scope,
        "topology_valid": topology,
        "train_location_consistent": route_consistency,
        "timetable_consistent": tt_consistency,
        "recovery_candidates": recovery_candidates,
        "recovery_status": "unique" if len(recovery_candidates) == 1 else "ambiguous" if len(recovery_candidates) > 1 else "none",
        "scheduler_admission": ready,
        "evidence_ids": evidence,
    }
    return g, trace
