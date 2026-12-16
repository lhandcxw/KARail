# -*- coding: utf-8 -*-
"""
离线基准运行器
==============
一次性/增量工具：在所有基准场景上运行全部求解器，记录对比结果。

特性:
  - 智能跳过: FCFS 最大延误 < 1min → 跳过重型求解器
  - 增量追加: --solver rl_solver --append 只跑新求解器
  - 并行执行: 场景间并行 + 场景内求解器并行
  - MIP 收敛时间记录: 用于后续参数推荐

用法:
  python benchmark_runner.py                        # 全量运行
  python benchmark_runner.py --solver rl_v1 --append  # 新求解器增量追加
  python benchmark_runner.py --dry-run               # 仅统计不运行
"""

import json
import os
import sys
import time
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── 跨平台文件锁（支持多终端并行运行）──
if os.name == 'nt':
    import msvcrt
    def _lock_file(f):
        """Windows 文件锁：尝试非阻塞锁定，失败则轮询"""
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except (IOError, OSError):
                time.sleep(0.1)
    def _unlock_file(f):
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except (IOError, OSError):
            pass
else:
    import fcntl
    def _lock_file(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
    def _unlock_file(f):
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(levelname)s: %(message)s')
logger = logging.getLogger("Benchmark")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# 智能跳过的 FCFS 阈值（分钟）— 最大延误低于此值则跳过重型求解器
SMART_SKIP_DELAY_MINUTES = 1.0

# 默认优化目标
DEFAULT_OBJECTIVE = "min_total_delay"


def _load_scenarios(scenarios_path: str) -> List[Dict]:
    with open(scenarios_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _build_pydantic_data(trains_data: List[Dict], stations_data: List[Dict], station_codes_set: set):
    """转换 trains/stations 为 Pydantic 模型"""
    from models.data_models import Train, TrainSchedule, TrainStop, Station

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

    pydantic_stations = [
        Station(
            station_code=s["station_code"],
            station_name=s.get("station_name", ""),
            track_count=s.get("track_count", 1),
        )
        for s in stations_data
    ]

    return pydantic_trains, pydantic_stations


def _normalize_scenario_type(type_label: str) -> str:
    """将中文场景类型标签映射为 DelayInjection 支持的英文枚举值.

    Raises:
        ValueError: 未知场景类型 — 不得静默回退为 temporary_speed_limit。
    """
    mapping = {
        "临时限速": "temporary_speed_limit",
        "突发故障": "sudden_failure",
        "区间封锁": "section_interrupt",
        "区间中断": "section_interrupt",
        # 英文直传（兼容 scenarios.json 格式）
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


def _build_delay_injection(scene_params: Dict, delay_type: str) -> Any:
    """从场景参数构建 DelayInjection（支持单列车和多列车）"""
    from models.data_models import DelayInjection, InjectedDelay, DelayLocation

    # 兼容新旧场景格式
    train_ids = scene_params.get("primary_trains")
    if not train_ids:
        train_ids = [scene_params.get("primary_train")]

    normalized_type = _normalize_scenario_type(delay_type)
    return DelayInjection(
        scenario_type=normalized_type,
        scenario_id=scene_params["scene_id"],
        injected_delays=[
            InjectedDelay(
                train_id=tid,
                location=DelayLocation(
                    location_type="station",
                    station_code=scene_params["station_code"],
                ),
                initial_delay_seconds=scene_params["duration_minutes"] * 60,
                timestamp="",
            )
            for tid in train_ids
        ],
        affected_trains=train_ids,
    )


def _run_single_solver(
    solver_name: str,
    trains: List,
    stations: List,
    delay_injection,
    objective: str,
    solver_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """运行单个求解器，返回标准化结果"""
    from scheduler_comparison.scheduler_interface import SchedulerRegistry
    from knowledge.portfolio.parameter_grids import get_variant_config

    solver_params = solver_params or {}

    # 若 solver_name 是变体名（如 ils_fast），解析为基础求解器 + 参数
    variant_config = get_variant_config(solver_name)
    base_solver = solver_name
    if variant_config:
        base_solver = variant_config.get("base_solver", solver_name)
        # 合并变体参数
        variant_params = variant_config.get("params", {})
        solver_params = {**variant_params, **solver_params}

    t_start = time.time()
    try:
        solver = SchedulerRegistry.create(base_solver, trains, stations, **solver_params)
        if solver is None:
            return {"solver": solver_name, "success": False, "error": "注册失败"}

        result = solver.solve(delay_injection, objective=objective)
        elapsed = time.time() - t_start

        if not result.success:
            return {"solver": solver_name, "success": False, "error": result.message, "time_s": round(elapsed, 2)}

        metrics = result.metrics
        return {
            "solver": solver_name,
            "base_solver": base_solver,
            "success": True,
            "total_delay_min": round(getattr(metrics, 'total_delay_seconds', 0) / 60, 1),
            "max_delay_min": round(getattr(metrics, 'max_delay_seconds', 0) / 60, 1),
            "avg_delay_min": round(getattr(metrics, 'avg_delay_seconds', 0) / 60, 1),
            "affected_trains": getattr(metrics, 'affected_trains_count', 0),
            "time_s": round(elapsed, 2),
            "on_time_rate": round(getattr(metrics, 'on_time_rate', 1.0), 3),
            "params": solver_params,
        }
    except Exception as e:
        return {"solver": solver_name, "success": False, "error": str(e), "time_s": round(time.time() - t_start, 2)}


def _run_one_scenario(
    scenario: Dict,
    trains_data: List[Dict],
    stations_data: List[Dict],
    station_codes_set: set,
    solver_names: List[str],
    append_mode: bool,
) -> Dict[str, Any]:
    """运行单个场景的全部求解器"""
    scene_id = scenario["scene_id"]
    scene_params = scenario["scene_params"]
    features = scenario.get("features", {})

    logger.info(f"[{scene_id}] 开始...")

    # 构建数据
    pydantic_trains, pydantic_stations = _build_pydantic_data(trains_data, stations_data, station_codes_set)
    delay_injection = _build_delay_injection(
        {**scene_params, "scene_id": scene_id},
        scene_params["type"],
    )

    # 智能跳过：FCFS 最大延误 < 阈值 → 轻量场景，FCFS已足够
    should_skip_heavy = (
        features.get("max_delay_fcfs_min", 999) < SMART_SKIP_DELAY_MINUTES
    )

    results = {}
    if not append_mode:
        # FCFS 始终运行（验证 features 中的预估值）
        fcfs_result = _run_single_solver(
            "fcfs", pydantic_trains, pydantic_stations, delay_injection, DEFAULT_OBJECTIVE
        )
        results["fcfs"] = fcfs_result

    # 其余求解器并行
    heavy_solvers = [n for n in solver_names if n != "fcfs"]
    if append_mode:
        heavy_solvers = solver_names  # append 模式只跑指定的求解器

    if should_skip_heavy:
        logger.info(f"[{scene_id}] 智能跳过: FCFS 最大延误 < {SMART_SKIP_DELAY_MINUTES}min, 跳过重型求解器")
        for name in heavy_solvers:
            results[name] = {"solver": name, "success": True, "skipped": True,
                             "reason": f"FCFS max_delay < {SMART_SKIP_DELAY_MINUTES}min"}
    else:
        with ThreadPoolExecutor(max_workers=min(len(heavy_solvers), 4)) as executor:
            futures = {
                executor.submit(
                    _run_single_solver, name,
                    pydantic_trains, pydantic_stations, delay_injection, DEFAULT_OBJECTIVE
                ): name
                for name in heavy_solvers
            }
            for future in as_completed(futures):
                name = futures[future]
                try:
                    results[name] = future.result()
                except Exception as e:
                    results[name] = {"solver": name, "success": False, "error": str(e)}

    # 计算 Pareto 前沿
    successful = []
    for name, r in results.items():
        if r.get("success") and not r.get("skipped"):
            successful.append(r)
    pareto = _find_pareto(successful)

    # MIP 改善百分比
    mip_improvement = None
    mip_time = None
    fcfs_r = results.get("fcfs", {})
    mip_r = results.get("mip", {})
    if fcfs_r.get("success") and mip_r.get("success"):
        fcfs_total = fcfs_r.get("total_delay_min", 0)
        mip_total = mip_r.get("total_delay_min", 0)
        if fcfs_total > 0:
            mip_improvement = round((fcfs_total - mip_total) / fcfs_total * 100, 1)
        mip_time = mip_r.get("time_s")

    if append_mode:
        # 增量模式：只返回新求解器的结果，用于合并
        return {"scene_id": scene_id, "new_results": results, "pareto": pareto,
                "mip_improvement_pct": mip_improvement, "mip_time_needed_s": mip_time}

    return {
        "scene_id": scene_id,
        "solver_results": results,
        "pareto": pareto,
        "mip_improvement_pct": mip_improvement,
        "mip_time_needed_s": mip_time,
    }


def _find_pareto(successful: List[Dict]) -> List[str]:
    """在成功的求解器结果中找 Pareto 前沿"""
    if not successful:
        return []
    pareto = []
    for i, a in enumerate(successful):
        dominated = False
        for j, b in enumerate(successful):
            if i == j:
                continue
            if (b["total_delay_min"] <= a["total_delay_min"]
                and b["max_delay_min"] <= a["max_delay_min"]
                and b["time_s"] <= a["time_s"]
                and (b["total_delay_min"] < a["total_delay_min"]
                     or b["max_delay_min"] < a["max_delay_min"]
                     or b["time_s"] < a["time_s"])):
                dominated = True
                break
        if not dominated:
            pareto.append(a["solver"])
    return pareto


def run_benchmark(
    scenarios_path: Optional[str] = None,
    output_path: Optional[str] = None,
    solver_filter: Optional[str] = None,
    append_mode: bool = False,
    dry_run: bool = False,
    max_scenarios: Optional[int] = None,
    sweep_mode: bool = False,
) -> Dict[str, Any]:
    """运行全部基准场景"""

    from models.data_loader import load_trains, load_stations
    from scheduler_comparison.scheduler_interface import SchedulerRegistry
    from knowledge.portfolio.parameter_grids import ALL_VARIANTS, get_all_literature_variants

    base_dir = Path(__file__).resolve().parent
    scenarios_path = scenarios_path or str(base_dir / "scenarios.json")
    output_path = output_path or str(base_dir / "benchmark_results.json")

    scenarios = _load_scenarios(scenarios_path)
    total_available = len(scenarios)

    # append 模式：从已有输出文件中加载 solver_results，实现真正的断点续跑
    if append_mode and os.path.exists(output_path):
        existing_scenarios = _load_scenarios(output_path)
        existing_index = {s["scene_id"]: s for s in existing_scenarios}
        for scenario in scenarios:
            sid = scenario["scene_id"]
            if sid in existing_index:
                scenario["solver_results"] = existing_index[sid].get("solver_results", {})
                scenario["pareto"] = existing_index[sid].get("pareto", [])
                scenario["mip_improvement_pct"] = existing_index[sid].get("mip_improvement_pct")
                scenario["mip_time_needed_s"] = existing_index[sid].get("mip_time_needed_s")
        logger.info(f"[append] 已从 {output_path} 加载已有求解器数据")

    if max_scenarios:
        # 仅处理前 N 个场景，但不截断列表（保存时仍写入完整列表）
        scenarios_to_run = scenarios[:max_scenarios]
        # 若输出路径与场景路径相同，自动添加 _partial 后缀避免覆盖完整文件
        if output_path == scenarios_path:
            base, ext = os.path.splitext(output_path)
            output_path = f"{base}_partial{ext}"
            logger.info(f"--max 模式：结果保存到独立文件 {output_path}（避免覆盖 {total_available} 场景完整文件）")
        scenarios = scenarios_to_run

    trains_data = load_trains()
    stations_data = load_stations()
    station_codes_set = {s["station_code"] for s in stations_data}

    # 确定求解器列表
    if sweep_mode:
        # 参数扫描模式：使用所有变体（含 fast/default/deep）
        if solver_filter:
            from knowledge.portfolio.parameter_grids import get_solver_variants
            variant_map = get_solver_variants(solver_filter)
            solver_names = list(variant_map.keys())
        else:
            solver_names = list(ALL_VARIANTS.keys())
    else:
        all_solver_names = SchedulerRegistry.list_available()
        solver_names = [solver_filter] if solver_filter else all_solver_names

    logger.info(f"求解器: {solver_names}")
    logger.info(f"场景数: {len(scenarios)}")
    mode_str = "参数扫描" if sweep_mode else ("增量追加" if append_mode else "全量运行")
    logger.info(f"模式: {mode_str}")
    if dry_run:
        logger.info("[DRY RUN] 仅统计，不实际运行")
        return {"scenarios": len(scenarios), "solvers": solver_names}

    results = {}
    total = len(scenarios)
    completed = 0
    skipped = 0

    t_total_start = time.time()

    # 并发安全保存函数：逐场景加锁写入，支持多终端并行
    def _safe_save_scenario(scenario_dict: Dict, out_path: str):
        """文件锁保护的单场景保存，多终端并行安全"""
        with open(out_path, "r+", encoding="utf-8") as f:
            _lock_file(f)
            try:
                all_scenarios = json.load(f)
                # 查找并更新对应场景
                for i, s in enumerate(all_scenarios):
                    if s.get("scene_id") == scenario_dict.get("scene_id"):
                        all_scenarios[i] = scenario_dict
                        break
                f.seek(0)
                f.truncate()
                json.dump(all_scenarios, f, ensure_ascii=False, indent=2)
            finally:
                _unlock_file(f)

    for scenario in scenarios:
        scene_id = scenario["scene_id"]

        # 增量模式：跳过已有该求解器数据的场景
        if append_mode and solver_filter:
            existing = scenario.get("solver_results", {})
            if solver_filter in existing and existing[solver_filter].get("success"):
                skipped += 1
                continue

        result = _run_one_scenario(
            scenario, trains_data, stations_data, station_codes_set,
            solver_names, append_mode,
        )

        if append_mode:
            # 合并新结果到场景
            new_results = result.pop("new_results", {})
            for name, r in new_results.items():
                scenario["solver_results"][name] = r
            scenario["pareto"] = result["pareto"]
            scenario["mip_improvement_pct"] = result["mip_improvement_pct"]
            scenario["mip_time_needed_s"] = result["mip_time_needed_s"]
        else:
            scenario["solver_results"] = result["solver_results"]
            scenario["pareto"] = result["pareto"]
            scenario["mip_improvement_pct"] = result["mip_improvement_pct"]
            scenario["mip_time_needed_s"] = result["mip_time_needed_s"]

        results[scene_id] = result
        completed += 1

        # 每完成一个场景立即加锁保存（支持多终端并行）
        if not dry_run:
            _safe_save_scenario(scenario, output_path)

        if completed % 10 == 0:
            elapsed = time.time() - t_total_start
            eta = (elapsed / completed) * (total - completed) if completed > 0 else 0
            logger.info(f"进度: {completed}/{total} ({100*completed/total:.0f}%), "
                        f"耗时={elapsed:.0f}s, 预计剩余={eta:.0f}s")

    total_elapsed = time.time() - t_total_start
    logger.info(f"全部完成: {completed} 场景, {skipped} 跳过, 总耗时={total_elapsed:.0f}s")

    return {"completed": completed, "skipped": skipped, "total_time_s": total_elapsed}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="离线基准运行器")
    parser.add_argument("--solver", type=str, help="仅运行指定求解器")
    parser.add_argument("--append", action="store_true", help="增量追加模式")
    parser.add_argument("--dry-run", action="store_true", help="仅统计")
    parser.add_argument("--max", type=int, help="限制场景数")
    parser.add_argument("--sweep", action="store_true",
                        help="参数扫描模式：对文献求解器运行 fast/default/deep 变体")
    parser.add_argument("--output", type=str, default=None,
                        help="自定义输出路径（sweep模式默认 benchmark_sweep_results.json）")
    args = parser.parse_args()

    output_path = args.output
    if args.sweep and not output_path:
        base_dir = Path(__file__).resolve().parent
        output_path = str(base_dir / "benchmark_sweep_results.json")

    run_benchmark(
        solver_filter=args.solver,
        append_mode=args.append,
        dry_run=args.dry_run,
        max_scenarios=args.max,
        sweep_mode=args.sweep,
        output_path=output_path,
    )
