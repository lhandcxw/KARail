# -*- coding: utf-8 -*-
"""
铁路调度系统 - 约束规则验证模块
用于验证调度方案是否满足所有约束条件
"""

from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

# 导入配置
from config import DispatchEnvConfig
from solver.contract import time_seconds, dwell_lower, section_lower, departure_interval


# ============================================
# 常量定义（从配置文件读取）
# ============================================

class DelayLevel(str, Enum):
    """延误等级"""
    MICRO = "0"    # [0, 5) 分钟
    SMALL = "5"    # [5, 30) 分钟
    MEDIUM = "30"  # [30, 100) 分钟
    LARGE = "100"  # [100, +∞) 分钟


class ScenarioType(str, Enum):
    """场景类型"""
    TEMPORARY_SPEED_LIMIT = "temporary_speed_limit"
    SUDDEN_FAILURE = "sudden_failure"
    SECTION_INTERRUPT = "section_interrupt"


# 追踪间隔时间（秒）- 从配置读取
HEADWAY_TIME = DispatchEnvConfig.headway_time()

# 站台占用时间（秒）- 从配置读取
PLATFORM_OCCUPANCY_TIME = DispatchEnvConfig.get("station_defaults.platform_occupancy_time", 300)

# 冗余时间约束（秒）- 从配置读取
MAX_STATION_SLACK = DispatchEnvConfig.get("station_defaults.max_station_slack", 300)
MAX_SECTION_SLACK = DispatchEnvConfig.get("station_defaults.max_section_slack", 180)
TOTAL_SLACK = MAX_STATION_SLACK + MAX_SECTION_SLACK

# 标准区间运行时间（秒）- 从配置读取
_standard_times = DispatchEnvConfig.standard_section_times()
STANDARD_SECTION_TIMES = {}
for item in _standard_times:
    from_station = item.get("from")
    to_station = item.get("to")
    time_val = item.get("time", 600)
    if from_station and to_station:
        STANDARD_SECTION_TIMES[(from_station, to_station)] = time_val

# 系统规模约束 - 从配置读取
MAX_STATIONS = DispatchEnvConfig.max_stations()
MAX_TRAINS = DispatchEnvConfig.max_trains()


# ============================================
# 数据类定义
# ============================================

@dataclass
class ValidationResult:
    """验证结果"""
    is_valid: bool
    errors: List[str]
    warnings: List[str]
    metrics: Dict[str, Any]

    def __bool__(self):
        return self.is_valid


@dataclass
class DelayInfo:
    """延误信息"""
    train_id: str
    station_code: str
    delay_seconds: int

    @property
    def delay_minutes(self) -> float:
        return self.delay_seconds / 60

    @property
    def level(self) -> DelayLevel:
        mins = self.delay_minutes
        if mins < 5:
            return DelayLevel.MICRO
        elif mins < 30:
            return DelayLevel.SMALL
        elif mins < 100:
            return DelayLevel.MEDIUM
        else:
            return DelayLevel.LARGE


# ============================================
# 验证函数
# ============================================

def time_to_seconds(time_str: str) -> int:
    """时间字符串转秒数（支持 HH:MM 和 HH:MM:SS）"""
    return time_seconds(time_str)


def seconds_to_time(seconds: int) -> str:
    """秒数转时间字符串"""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def calculate_delay_level(delay_seconds: int) -> DelayLevel:
    """计算延误等级"""
    delay_mins = delay_seconds / 60
    if delay_mins < 5:
        return DelayLevel.MICRO
    elif delay_mins < 30:
        return DelayLevel.SMALL
    elif delay_mins < 100:
        return DelayLevel.MEDIUM
    else:
        return DelayLevel.LARGE


def get_min_section_time(from_station: str, to_station: str) -> int:
    """获取最小区间运行时间（标准时间乘以配置系数）"""
    standard = STANDARD_SECTION_TIMES.get((from_station, to_station), 1800)
    ratio = DispatchEnvConfig.get("constraints.min_section_time_ratio", 0.9)
    return int(standard * ratio)


def validate_schedule(
    schedule: Dict[str, List[Dict]],
    station_codes: List[str],
    train_data: Optional[List[Dict]] = None,
    *, problem_spec=None, injection_floors=None, resource_orders=None
) -> ValidationResult:
    """
    验证调度方案是否满足所有约束

    Args:
        schedule: 调度方案 {train_id: [{station_code, arrival_time, departure_time, ...}]}
        station_codes: 车站编码列表
        train_data: 原始列车数据（可选，用于对比）

    Returns:
        ValidationResult: 验证结果
    """
    # A timetable alone cannot define physical resources or authoritative minima.
    # Keep the legacy signature but reject incomplete certification explicitly.
    if problem_spec is None:
        return ValidationResult(False, ['NEED_MORE_DATA: 缺少共同ProblemSpec，无法验证完整TTR合同'], [],
                                {'validation_status': 'NEED_MORE_DATA'})
    try:
        from solver.problem import ProblemSpec
        from rules.ttr_validator import validate_ttr
        import json
        spec = ProblemSpec.from_dict(problem_spec) if isinstance(problem_spec, dict) else problem_spec
        candidate = {(tid, row['station_code']): [time_seconds(row['arrival_time']), time_seconds(row['departure_time'])]
                     for tid, rows in schedule.items() for row in rows}
        checked = validate_ttr(spec, candidate, injection_floors, resource_orders)
        return ValidationResult(checked.valid, [json.dumps(v,ensure_ascii=False) for v in checked.violations], [],
                                {'validation_status': checked.status, **checked.objectives})
    except Exception as exc:
        return ValidationResult(False, [f'INVALID: 独立验证失败: {type(exc).__name__}: {exc}'], [],
                                {'validation_status': 'INVALID'})



def validate_time_monotonicity(schedule: Dict[str, List[Dict]]) -> List[str]:
    """验证时间单调性：同一列车的到达时间 <= 发车时间，后续车站到达时间 >= 前一站发车时间"""
    errors = []

    for train_id, stops in schedule.items():
        for i, stop in enumerate(stops):
            # 检查到达时间 <= 发车时间
            arr = time_to_seconds(stop["arrival_time"])
            dep = time_to_seconds(stop["departure_time"])

            if arr > dep:
                errors.append(
                    f"列车 {train_id} 在车站 {stop['station_code']}: "
                    f"到达时间 {stop['arrival_time']} 晚于发车时间 {stop['departure_time']}"
                )

            # 检查后续车站
            if i < len(stops) - 1:
                next_stop = stops[i + 1]
                next_arr = time_to_seconds(next_stop["arrival_time"])

                if dep > next_arr:
                    errors.append(
                        f"列车 {train_id}: 从 {stop['station_code']} 发车时间 {stop['departure_time']} "
                        f"晚于下一站 {next_stop['station_code']} 到达时间 {next_stop['arrival_time']}"
                    )

    return errors


def validate_headway(
    schedule: Dict[str, List[Dict]],
    station_codes: List[str],
    headway_time: int = HEADWAY_TIME,
    station_track_counts: Optional[Dict[str, int]] = None
) -> List[str]:
    """
    验证追踪间隔约束：在同一车站，同股道后车必须晚于前车发车
    【修复】考虑多股道能力：不同股道列车不受追踪间隔约束，只受最小发车间隔约束
    """
    errors = []

    # 加载车站股道数据（如果未提供）
    if station_track_counts is None:
        try:
            from models.data_loader import load_stations
            stations_data = load_stations()
            station_track_counts = {
                s["station_code"]: s.get("track_count", 1)
                for s in stations_data
            }
        except Exception:
            station_track_counts = {}

    # 最小发车间隔（多股道车站不同股道之间的最小间隔）
    min_departure_interval = DispatchEnvConfig.get("constraints.min_departure_interval", 120)

    for station in station_codes:
        train_departures = []

        for train_id, stops in schedule.items():
            for stop in stops:
                if stop["station_code"] == station:
                    dep_time = time_to_seconds(stop["departure_time"])
                    arr_time = time_to_seconds(stop["arrival_time"])
                    # 【修复】跳过通过站（arrival == departure），不占站台，不纳入发车间隔检查
                    if time_seconds(stop.get("original_arrival", stop["arrival_time"])) == time_seconds(stop.get("original_departure", stop["departure_time"])):
                        continue
                    train_departures.append((train_id, dep_time))
                    break

        # 按发车时间排序
        train_departures.sort(key=lambda x: x[1])

        track_count = station_track_counts.get(station, 1)

        if track_count <= 1:
            # 单股道车站：所有列车必须满足追踪间隔
            for i in range(1, len(train_departures)):
                prev_train, prev_time = train_departures[i - 1]
                curr_train, curr_time = train_departures[i]

                if curr_time - prev_time < headway_time:
                    errors.append(
                        f"车站 {station} (单股道): 列车 {prev_train} 和 {curr_train} "
                        f"追踪间隔 {curr_time - prev_time}秒 少于要求的 {headway_time}秒"
                    )
        else:
            # 多股道车站：使用轮询分配股道，同股道检查追踪间隔，不同股道检查最小发车间隔
            last_departures_per_track = [0] * track_count

            for idx, (train_id, dep_time) in enumerate(train_departures):
                assigned_track = idx % track_count
                last_dep = last_departures_per_track[assigned_track]

                if last_dep > 0:
                    # 同股道需满足追踪间隔
                    if dep_time - last_dep < headway_time:
                        errors.append(
                            f"车站 {station} (股道{assigned_track+1}): 列车 {train_id} "
                            f"追踪间隔 {dep_time - last_dep}秒 少于要求的 {headway_time}秒"
                        )

                # 【公平性修复】大站发车间隔阈值从配置文件读取，不再硬编码
                other_track_deps = [last_departures_per_track[i] for i in range(track_count) if i != assigned_track and last_departures_per_track[i] > 0]
                if other_track_deps:
                    most_recent = max(other_track_deps)
                    effective_min_interval = departure_interval(track_count)
                    if dep_time - most_recent < effective_min_interval:
                        errors.append(
                            f"车站 {station}: 列车 {train_id} 发车间隔 {dep_time - most_recent}秒 "
                            f"少于最小发车间隔 {effective_min_interval}秒（咽喉区约束）"
                        )

                last_departures_per_track[assigned_track] = dep_time

    return errors


def _compute_min_section_times_from_schedule(schedule: Dict[str, List[Dict]]) -> Dict[Tuple[str, str], int]:
    """
    【公平性修复】从实际时刻表数据计算最小区间运行时间，与求解器口径对齐。
    求解器使用 BaseSolver._load_min_running_times() 取所有列车最小值，
    验证器也应基于相同数据源，避免 YAML 标准时间与实际数据不一致导致误判。
    """
    section_times: Dict[Tuple[str, str], List[int]] = {}
    for train_id, stops in schedule.items():
        for i in range(len(stops) - 1):
            curr = stops[i]
            nxt = stops[i + 1]
            from_s = curr["station_code"]
            to_s = nxt["station_code"]
            # 优先使用原始时刻表计算；若无原始时间，使用优化后时刻表作为回退
            orig_dep = curr.get("original_departure")
            orig_arr = nxt.get("original_arrival")
            if orig_dep and orig_arr:
                running = time_to_seconds(orig_arr) - time_to_seconds(orig_dep)
            else:
                running = time_to_seconds(nxt["arrival_time"]) - time_to_seconds(curr["departure_time"])
            if running > 0:
                section_times.setdefault((from_s, to_s), []).append(running)

    min_times = {}
    ratio = DispatchEnvConfig.get("constraints.min_section_time_ratio", 0.9)
    for key, values in section_times.items():
        min_orig = min(values)
        min_times[key] = int(min_orig * ratio)
    # 对于未出现的区间，回退到 YAML 标准时间
    for key, val in STANDARD_SECTION_TIMES.items():
        if key not in min_times:
            min_times[key] = int(val * ratio)
    return min_times


def validate_section_times(
    schedule: Dict[str, List[Dict]],
    min_section_times: Optional[Dict[Tuple[str, str], int]] = None
) -> List[str]:
    """验证区间运行时间约束"""
    errors = []

    for train_id, stops in schedule.items():
        for i in range(len(stops) - 1):
            curr_station = stops[i]["station_code"]
            next_station = stops[i + 1]["station_code"]

            curr_dep = time_to_seconds(stops[i]["departure_time"])
            next_arr = time_to_seconds(stops[i + 1]["arrival_time"])

            section_time = next_arr - curr_dep
            if min_section_times is not None:
                min_time = min_section_times.get((curr_station, next_station), 0)
            elif stops[i].get('original_departure') and stops[i+1].get('original_arrival'):
                original = time_seconds(stops[i+1]['original_arrival']) - time_seconds(stops[i]['original_departure'])
                min_time = section_lower(original)
            else:
                min_time = get_min_section_time(curr_station, next_station)

            if section_time < min_time:
                errors.append(
                    f"列车 {train_id}: 区间 {curr_station}->{next_station} "
                    f"运行时间 {section_time}秒 少于最低要求 {min_time}秒"
                )

    return errors

def validate_stop_times(
        schedule: dict,
        min_stop_time = None
) -> list:
    """验证停站时间约束：departure - arrival >= effective_min_stop

    有原始元数据时使用共享dwell_lower；原始短停站不强制拉长。
    零实际停站也须与原始停站下限比较；缺原始元数据时采用配置下限。
    """
    errors = []
    if min_stop_time is None:
        min_stop_time = DispatchEnvConfig.get("constraints.min_stop_time", 120)
    for train_id, stops in schedule.items():
        for stop in stops:
            arr = time_to_seconds(stop["arrival_time"])
            dep = time_to_seconds(stop["departure_time"])
            stop_duration = dep - arr
            # 有效最小停站时间：不超过原始时刻表停站（不强制拉长已有短停站）
            orig_arr = stop.get("original_arrival")
            orig_dep = stop.get("original_departure")
            if orig_arr and orig_dep:
                original_duration = time_to_seconds(orig_dep) - time_to_seconds(orig_arr)
                effective_min = dwell_lower(original_duration, min_stop_time)
            else:
                effective_min = min_stop_time
            if stop_duration < effective_min:
                errors.append(
                    f"列车 {train_id} 在车站 {stop['station_code']}: "
                    f"停站时间 {stop_duration}秒 少于最低要求 {effective_min}秒"
                )
    return errors


def validate_no_early_departure_arrival(
        schedule: dict
) -> list:
    """验证禁止提前发车/到站：arrival >= original_arrival, departure >= original_departure
    【P0修复】确保调度方案不会让列车提前于原始计划运行。
    """
    errors = []
    for train_id, stops in schedule.items():
        for stop in stops:
            orig_arr = stop.get("original_arrival")
            orig_dep = stop.get("original_departure")
            if orig_arr:
                arr = time_to_seconds(stop["arrival_time"])
                orig_arr_sec = time_to_seconds(orig_arr)
                if arr < orig_arr_sec:
                    errors.append(
                        f"列车 {train_id} 在车站 {stop['station_code']}: "
                        f"到达时间 {stop['arrival_time']} 早于原始到达时间 {orig_arr}"
                    )
            if orig_dep:
                dep = time_to_seconds(stop["departure_time"])
                orig_dep_sec = time_to_seconds(orig_dep)
                if dep < orig_dep_sec:
                    errors.append(
                        f"列车 {train_id} 在车站 {stop['station_code']}: "
                        f"发车时间 {stop['departure_time']} 早于原始发车时间 {orig_dep}"
                    )
    return errors




def calculate_delay_statistics(
    schedule: Dict[str, List[Dict]],
    original_schedule: Optional[Dict[str, List[Dict]]] = None
) -> Dict[str, Any]:
    """计算延误统计"""
    delays = []
    delay_by_train = {}
    delay_by_station = {}

    for train_id, stops in schedule.items():
        train_delays = []

        for stop in stops:
            delay = stop.get("delay_seconds", 0)
            if delay > 0:
                delays.append(delay)
                train_delays.append(delay)

                station = stop["station_code"]
                if station not in delay_by_station:
                    delay_by_station[station] = []
                delay_by_station[station].append(delay)

        if train_delays:
            delay_by_train[train_id] = {
                "max": max(train_delays),
                "avg": sum(train_delays) / len(train_delays),
                "total": sum(train_delays)
            }
        else:
            delay_by_train[train_id] = {"max": 0, "avg": 0, "total": 0}

    # 按等级统计
    # 【修复】使用 DelayLevel.name 作为键（MICRO/SMALL/MEDIUM/LARGE），与枚举定义一致
    level_counts = {
        "MICRO": 0,
        "SMALL": 0,
        "MEDIUM": 0,
        "LARGE": 0
    }

    for delay in delays:
        level = calculate_delay_level(delay)
        level_counts[level.name] += 1

    stats = {
        "total_delays": len(delays),
        "trains_with_delays": sum(1 for d in delay_by_train.values() if d["max"] > 0),
        "delay_by_train": delay_by_train,
        "delay_by_station": {
            s: {"max": max(d), "avg": sum(d) / len(d), "count": len(d)}
            for s, d in delay_by_station.items()
        },
        "delay_level_distribution": level_counts
    }

    if delays:
        stats["max_delay"] = max(delays)
        stats["avg_delay"] = sum(delays) / len(delays)
        stats["total_delay"] = sum(delays)
    else:
        stats["max_delay"] = 0
        stats["avg_delay"] = 0
        stats["total_delay"] = 0

    return stats


def validate_scenario_params(scenario: Dict[str, Any]) -> ValidationResult:
    """验证场景参数"""
    errors = []
    warnings = []

    scenario_type = scenario.get("scenario_type")

    if scenario_type == ScenarioType.TEMPORARY_SPEED_LIMIT:
        required_params = ["limit_speed_kmh", "duration_minutes", "affected_section"]
        for param in required_params:
            if param not in scenario.get("scenario_params", {}):
                errors.append(f"临时限速场景缺少必要参数: {param}")

        # 检查限速值合理性
        limit_speed = scenario.get("scenario_params", {}).get("limit_speed_kmh", 0)
        if limit_speed > 350:
            warnings.append(f"限速值 {limit_speed} km/h 超过高铁最大设计速度")

    elif scenario_type == ScenarioType.SUDDEN_FAILURE:
        required_params = ["failure_type", "estimated_repair_time"]
        for param in required_params:
            if param not in scenario.get("scenario_params", {}):
                errors.append(f"突发故障场景缺少必要参数: {param}")

    elif scenario_type == ScenarioType.SECTION_INTERRUPT:
        warnings.append("区间中断场景当前版本暂不支持")

    is_valid = len(errors) == 0

    return ValidationResult(
        is_valid=is_valid,
        errors=errors,
        warnings=warnings,
        metrics={}
    )


def check_constraint_satisfaction(
    schedule: Dict[str, List[Dict]],
    constraints: Dict[str, Any]
) -> Dict[str, bool]:
    """
    检查调度方案是否满足指定约束

    Args:
        schedule: 调度方案
        constraints: 约束字典，如 {"headway": 600, "min_section_time": True}

    Returns:
        约束满足情况字典
    """
    results = {}

    if "headway" in constraints:
        # 从 schedule 中提取所有车站编码（而非传入空列表导致校验永远通过）
        all_station_codes = list(dict.fromkeys(
            s["station_code"] for stops in schedule.values() for s in stops
        ))
        headway_errors = validate_headway(schedule, all_station_codes, constraints["headway"])
        results["headway"] = len(headway_errors) == 0

    if "min_section_time" in constraints:
        section_errors = validate_section_times(schedule)
        results["min_section_time"] = len(section_errors) == 0

    if "time_monotonicity" in constraints:
        monotonicity_errors = validate_time_monotonicity(schedule)
        results["time_monotonicity"] = len(monotonicity_errors) == 0

    if "stop_time" in constraints:
        stop_errors = validate_stop_times(schedule, constraints.get("min_stop_time"))
        results["stop_time"] = len(stop_errors) == 0

    if "no_early" in constraints:
        early_errors = validate_no_early_departure_arrival(schedule)
        results["no_early"] = len(early_errors) == 0

    return results


# ============================================
# 测试
# ============================================
