# -*- coding: utf-8 -*-
"""
离线基准场景生成器
==================
一次性/增量工具：生成覆盖京广高铁调度场景空间的基准场景集。

采样策略：
  - 延误类型 (3): 临时限速 / 突发故障 / 区间封锁
  - 中心车站 (12): 京广高铁沿线各站（排除线路所 DJK）
  - 延误时长 (5): 5 / 10 / 20 / 30 / 60 分钟
  - 初始延误列车数 (3): 1 / 3 / 5 列

说明：
  - 高铁不存在地铁式的"早高峰/平峰"概念，因此用「初始延误列车数」
    代替时间维度——这直接决定了延误规模和传播复杂度。
  - 区间封锁场景不做 FCFS 预筛选跳过，全部保留。

理论组合数: 3 x 12 x 5 x 3 = 540
FCFS 预筛选后预计保留 350-450 个有效场景

用法:
  python scenario_generator.py            # 生成 scenarios.json
  python scenario_generator.py --count     # 仅统计不生成
"""

import json
import sys
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(levelname)s: %(message)s')
logger = logging.getLogger("ScenarioGen")

# 确保项目根在 path 中
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


# ============================================================
# 场景参数定义
# ============================================================

DELAY_TYPES = ["临时限速", "突发故障", "区间封锁"]

DELAY_DURATIONS_MINUTES = [5, 10, 20, 30, 60]

# 初始延误列车数：模拟不同规模的事故影响
#   1 列 = 单点故障（如列车自身故障）
#   3 列 = 中等影响（如道岔故障影响连续通过的列车）
#   5 列 = 广泛影响（如信号故障、接触网故障影响多趟列车）
INITIAL_DELAY_TRAIN_COUNTS = [1, 3, 5]

# FCFS 预筛选阈值：FCFS 最大延误 < 此值 → 跳过（改善空间微乎其微）
FCFS_SKIP_THRESHOLD_MINUTES = 2.0


# ============================================================
# 场景特征提取（求解器无关，基于 FCFS 快速评估）
# ============================================================

def _compute_station_centrality(station_code: str, all_station_codes: List[str]) -> float:
    """计算车站在线路中的中心度 (0=端点, 1=正中心)"""
    if station_code not in all_station_codes:
        return 0.5
    idx = all_station_codes.index(station_code)
    n = len(all_station_codes)
    if n <= 1:
        return 0.5
    center = (n - 1) / 2
    return 1.0 - abs(idx - center) / center


def _compute_traffic_density(station_code: str, trains_data: List[Dict]) -> float:
    """计算车站的列车通过密度"""
    total = len(trains_data)
    if total == 0:
        return 0.0
    count = sum(1 for t in trains_data
                if any(s.get("station_code") == station_code
                       for s in t.get("schedule", {}).get("stops", [])))
    return count / total


def extract_features(
    station_code: str,
    all_station_codes: List[str],
    trains_data: List[Dict],
    fcfs_max_delay_min: float,
    fcfs_total_delay_min: float,
    affected_count: int,
    propagation_depth: int,
) -> Dict[str, float]:
    """从 FCFS 快速评估结果中提取 7 维特征向量"""
    return {
        "affected_trains": affected_count,
        "total_delay_fcfs_min": round(fcfs_total_delay_min, 1),
        "max_delay_fcfs_min": round(fcfs_max_delay_min, 1),
        "propagation_depth": propagation_depth,
        "station_centrality": round(_compute_station_centrality(station_code, all_station_codes), 3),
        "traffic_density": round(_compute_traffic_density(station_code, trains_data), 3),
        "network_scope": round(affected_count / max(len(trains_data), 1), 3),
    }


def _normalize_scenario_type(type_label: str) -> str:
    """将场景类型标签映射为 DelayInjection 支持的英文枚举值.

    Raises:
        ValueError: 未知场景类型 — 不得静默回退。
    """
    mapping = {
        "临时限速": "temporary_speed_limit",
        "突发故障": "sudden_failure",
        "区间封锁": "section_interrupt",
        "区间中断": "section_interrupt",
        "temporary_speed_limit": "temporary_speed_limit",
        "sudden_failure": "sudden_failure",
        "section_interrupt": "section_interrupt",
    }
    if type_label in mapping:
        return mapping[type_label]
    raise ValueError(
        f"未知场景类型: '{type_label}'。"
        f"允许值: {sorted(set(mapping.keys()))}"
    )


# ============================================================
# 快速 FCFS 评估（不依赖 LLM，纯计算）
# ============================================================

def _run_fcfs_quick(
    trains_data: List[Dict],
    stations_data: List[Dict],
    train_ids: List[str],
    station_code: str,
    delay_minutes: int,
    scenario_type: str = "temporary_speed_limit",
) -> Optional[Dict[str, Any]]:
    """
    对单个场景运行 FCFS 快速评估（支持多列车初始延误）。
    返回简化的指标字典，失败返回 None。
    """
    try:
        from models.data_models import (
            Train, TrainSchedule, TrainStop, Station,
            DelayInjection, InjectedDelay, DelayLocation,
        )
        from solver.fcfs_scheduler import FCFSScheduler

        station_codes_set = {s["station_code"] for s in stations_data}
        if station_code not in station_codes_set:
            return None

        # 转换 trains → Pydantic
        pydantic_trains = []
        for td in trains_data:
            stops = []
            for s in td.get("schedule", {}).get("stops", []):
                if s.get("station_code") in station_codes_set:
                    stops.append(TrainStop(
                        station_code=s["station_code"],
                        station_name=s.get("station_name", ""),
                        arrival_time=s.get("arrival_time", "00:00:00"),
                        departure_time=s.get("departure_time", "00:00:00"),
                    ))
            if stops:
                pydantic_trains.append(Train(
                    train_id=td["train_id"],
                    train_type=td.get("train_type", "高速动车组"),
                    schedule=TrainSchedule(stops=stops),
                ))

        # 验证所有列车存在
        valid_ids = [tid for tid in train_ids if any(t.train_id == tid for t in pydantic_trains)]
        if not valid_ids:
            return None

        pydantic_stations = [
            Station(
                station_code=s["station_code"],
                station_name=s.get("station_name", ""),
                track_count=s.get("track_count", 1),
            )
            for s in stations_data
        ]

        delay_injection = DelayInjection(
            scenario_type=_normalize_scenario_type(scenario_type),
            scenario_id="quick_assess",
            injected_delays=[
                InjectedDelay(
                    train_id=tid,
                    location=DelayLocation(location_type="station", station_code=station_code),
                    initial_delay_seconds=delay_minutes * 60,
                    timestamp="",
                )
                for tid in valid_ids
            ],
            affected_trains=valid_ids,
        )

        scheduler = FCFSScheduler(pydantic_trains, pydantic_stations)
        result = scheduler.solve(delay_injection)

        if not result.success:
            return None

        # 统计传播指标
        affected = set()
        max_d = 0
        total_d = 0
        max_propagation = 0
        for tid, stops in result.optimized_schedule.items():
            train_delays = [s.get("delay_seconds", 0) for s in stops]
            train_max = max(train_delays) if train_delays else 0
            if train_max > 0:
                affected.add(tid)
                max_d = max(max_d, train_max)
                total_d += sum(train_delays)
                delay_sites = sum(1 for d in train_delays if d > 0)
                max_propagation = max(max_propagation, delay_sites)

        return {
            "affected_trains": len(affected),
            "max_delay_min": max_d / 60,
            "total_delay_min": total_d / 60,
            "propagation_depth": max_propagation,
        }
    except Exception as e:
        logger.warning(f"FCFS评估异常 trains={train_ids}@{station_code} delay={delay_minutes}min: "
                       f"{type(e).__name__}: {e}")
        return None


# ============================================================
# 场景生成主流程
# ============================================================

def _find_trains_at_station(
    trains_data: List[Dict], station_code: str, count: int
) -> List[str]:
    """
    找到经过指定车站的前 count 趟列车（按发车时间排序）。
    返回列车 ID 列表，可能少于 count（如果该站经停列车不足）。
    """
    candidates = []
    for td in trains_data:
        stops = td.get("schedule", {}).get("stops", [])
        for s in stops:
            if s.get("station_code") == station_code:
                dep_time = s.get("departure_time", "00:00")
                candidates.append((dep_time, td["train_id"]))
                break
    candidates.sort(key=lambda x: x[0])
    return [t[1] for t in candidates[:count]]


def generate_scenarios(
    output_path: Optional[str] = None,
    dry_run: bool = False,
) -> List[Dict[str, Any]]:
    """
    生成基准场景集。

    Args:
        output_path: 输出 JSON 路径（None 则使用默认路径）
        dry_run: True 时仅统计不写入

    Returns:
        场景列表
    """
    from models.data_loader import load_trains, load_stations

    trains_data = load_trains()
    stations_data = load_stations()
    logger.info(f"加载数据: {len(trains_data)} 列车, {len(stations_data)} 车站")

    # 过滤出实际车站（排除线路所 track_count=0）
    real_stations = [s for s in stations_data if s.get("track_count", 0) > 0]
    all_station_codes = [s["station_code"] for s in real_stations]
    logger.info(f"有效车站: {len(real_stations)} (排除 {len(stations_data) - len(real_stations)} 个线路所)")

    scenarios = []
    total_combinations = 0
    skipped_fcfs = 0
    skipped_no_train = 0
    skipped_fcfs_error = 0
    degraded_train_count = 0  # 车站经停列车不足，使用少于预期的列车数
    kept = 0

    for delay_type in DELAY_TYPES:
        for station in real_stations:
            station_code = station["station_code"]
            station_name = station.get("station_name", station_code)

            for duration_min in DELAY_DURATIONS_MINUTES:
                for train_count in INITIAL_DELAY_TRAIN_COUNTS:
                    total_combinations += 1

                    # 找到经过该站的前 train_count 趟列车
                    train_ids = _find_trains_at_station(
                        trains_data, station_code, train_count
                    )

                    if not train_ids:
                        skipped_no_train += 1
                        continue

                    actual_count = len(train_ids)
                    if actual_count < train_count:
                        degraded_train_count += 1
                        # 少于预期但仍可生成场景（最少1列即可）

                    # FCFS 快速评估
                    fcfs = _run_fcfs_quick(
                        trains_data, stations_data,
                        train_ids, station_code, duration_min,
                        scenario_type=delay_type,
                    )
                    if fcfs is None:
                        skipped_fcfs_error += 1
                        if skipped_fcfs_error <= 3:
                            logger.warning(f"FCFS评估失败: trains={train_ids}@{station_code}, "
                                           f"duration={duration_min}min")
                        continue

                    # 区间封锁场景不做跳过，全部保留
                    is_block = (delay_type == "区间封锁")

                    # 智能跳过：FCFS 延误极小 → 改善空间近零
                    if not is_block and fcfs["max_delay_min"] < FCFS_SKIP_THRESHOLD_MINUTES:
                        skipped_fcfs += 1
                        continue

                    # 构建场景
                    scenario = {
                        "scene_id": f"{delay_type}_{station_code}_{duration_min}min_{actual_count}trains",
                        "scene_params": {
                            "type": delay_type,
                            "station_code": station_code,
                            "station_name": station_name,
                            "duration_minutes": duration_min,
                            "primary_trains": train_ids,
                            "initial_delay_train_count": actual_count,
                        },
                        "features": extract_features(
                            station_code=station_code,
                            all_station_codes=all_station_codes,
                            trains_data=trains_data,
                            fcfs_max_delay_min=fcfs["max_delay_min"],
                            fcfs_total_delay_min=fcfs["total_delay_min"],
                            affected_count=fcfs["affected_trains"],
                            propagation_depth=fcfs["propagation_depth"],
                        ),
                        "solver_results": {},
                        "pareto": [],
                        "mip_improvement_pct": None,
                        "mip_time_needed_s": None,
                    }
                    scenarios.append(scenario)
                    kept += 1

    logger.info("=" * 50)
    logger.info(f"场景生成完成:")
    logger.info(f"  理论组合数: {total_combinations}")
    logger.info(f"  无可用列车: {skipped_no_train}")
    logger.info(f"  车站列车不足(降级处理): {degraded_train_count}")
    logger.info(f"  FCFS评估失败: {skipped_fcfs_error}")
    logger.info(f"  FCFS预筛选跳过(最大延误<{FCFS_SKIP_THRESHOLD_MINUTES}min): {skipped_fcfs}")
    logger.info(f"  保留场景: {kept}")
    logger.info("=" * 50)

    # 诊断：全部失败时打印数据结构样本
    if kept == 0 and total_combinations > 0:
        logger.error("所有场景均失败! 诊断信息:")
        logger.error(f"  车站样本: {json.dumps(real_stations[:2], ensure_ascii=False)}")
        if trains_data:
            t0 = trains_data[0]
            logger.error(f"  列车样本(train_id={t0.get('train_id')}): "
                         f"stops={len(t0.get('schedule', {}).get('stops', []))}站, "
                         f"首站={t0.get('schedule', {}).get('stops', [{}])[0].get('station_code', 'N/A')}")
            test_station = real_stations[0]["station_code"] if real_stations else "BJX"
            test_trains = _find_trains_at_station(trains_data, test_station, 3)
            logger.error(f"  查找({test_station}, 3列): trains={test_trains}")

    if not dry_run and scenarios:
        out_path = output_path or str(
            Path(__file__).resolve().parent / "scenarios.json"
        )
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(scenarios, f, ensure_ascii=False, indent=2)
        logger.info(f"场景已保存到: {out_path}")

    return scenarios


if __name__ == "__main__":
    dry = "--count" in sys.argv
    generate_scenarios(dry_run=dry)
