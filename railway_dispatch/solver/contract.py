"""Project simulation constraints, shared by solvers and result validation.

These timetable-derived bounds are not a certified railway infrastructure model.
All times are integer seconds on an extended service-day axis (24:xx allowed).
"""
import math
from functools import lru_cache
from config import DispatchEnvConfig

OBJECTIVES = ('min_total_delay', 'min_max_delay', 'min_avg_delay')
SOLVER_CONTRACT_VERSION = 'ttr_macroscopic_constraints_20261013_v1'


def parse_injection_floors(spec, records):
    """Validate published lower bounds before converting them to an event map."""
    if not isinstance(records, list):
        raise ValueError("invalid_injection_record")
    events = spec.event_map() if records else {}
    floors = {}
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("invalid_injection_record")
        key = row["train_id"], row["station_code"]
        value = row["seconds"]
        if key not in events or key in floors or type(value) is not int or value < 0:
            raise ValueError("invalid_injection_record")
        floors[key] = value
    return floors


def time_seconds(text):
    if not isinstance(text, str):
        raise ValueError('时间必须为HH:MM或HH:MM:SS字符串')
    return _parsed_time_seconds(text)

@lru_cache(maxsize=8192)
def _parsed_time_seconds(text):
    """Bounded cache of valid timetable strings; invalid values still raise."""
    parts = text.split(':')
    if len(parts) not in (2, 3) or any(not p.isdigit() for p in parts):
        raise ValueError(f'非法时间格式: {text!r}')
    h, m = map(int, parts[:2]); s = int(parts[2]) if len(parts) == 3 else 0
    if not 0 <= m < 60 or not 0 <= s < 60:
        raise ValueError(f'非法时间范围: {text!r}')
    return h * 3600 + m * 60 + s


def snapshot_dwell_seconds(schedule, routes):
    """Check complete train/stop alignment before using committed clocks.

    routes maps each train ID to its ordered baseline station codes. Partial
    display overlays are separate from snapshots used to freeze past events.
    """
    if not isinstance(schedule, dict) or schedule.keys() != routes.keys():
        raise ValueError('有效图车次集合与基准不一致')
    durations = {}
    for tid, codes in routes.items():
        rows = schedule[tid]
        if not isinstance(rows, list) or len(rows) != len(codes):
            raise ValueError('有效图停站数量与基准不一致')
        durations[tid] = []
        for code, row in zip(codes, rows):
            if not isinstance(row, dict) or row.get('station_code') != code:
                raise ValueError('有效图站序与基准不一致')
            dwell = time_seconds(row.get('departure_time')) - time_seconds(row.get('arrival_time'))
            if dwell < 0:
                raise ValueError('有效图发车早于到达')
            durations[tid].append(dwell)
    return durations


def ratio(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f'{name}必须是[0,1]内有限数值')
    return value

def dwell_lower(original, minimum=None, compression=None):
    minimum = DispatchEnvConfig.min_stop_time() if minimum is None else minimum
    compression = DispatchEnvConfig.stop_time_redundancy_ratio() if compression is None else compression
    ratio(compression, 'stop_time_redundancy_ratio')
    theoretical = min(original, max(minimum, int(original * ratio(DispatchEnvConfig.get('constraints.min_stop_ratio', .5), 'min_stop_ratio'))))
    return original - int(max(0, original - theoretical) * compression)

def section_lower(original, compression=None):
    compression = DispatchEnvConfig.running_time_redundancy_ratio() if compression is None else compression
    ratio(compression, 'running_time_redundancy_ratio')
    theoretical = int(original * ratio(DispatchEnvConfig.min_section_time_ratio(), 'min_section_time_ratio'))
    return original - int((original - theoretical) * compression)

def departure_interval(track_count, configured=None):
    """Use existing validator station thresholds for the project throat proxy."""
    interval = DispatchEnvConfig.min_departure_interval() if configured is None else configured
    if configured is not None:
        return interval
    thresholds = DispatchEnvConfig.get('validator.large_station_thresholds', {})
    for level in ('mega_station', 'large_station', 'normal_station'):
        cfg = thresholds.get(level, {})
        if track_count >= cfg.get('min_track_count', 9999):
            return cfg.get('min_departure_interval', interval)
    return interval

def objective_value(delays_by_train, objective):
    if objective not in OBJECTIVES:
        raise ValueError(f'不支持的优化目标: {objective}')
    values = [d for row in delays_by_train.values() for d in row]
    if objective == 'min_total_delay':
        return sum(values)
    if objective == 'min_max_delay':
        return max(values, default=0)
    return sum(max(row, default=0) for row in delays_by_train.values()) / len(delays_by_train) if delays_by_train else 0.0
