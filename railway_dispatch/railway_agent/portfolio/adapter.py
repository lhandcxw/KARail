# -*- coding: utf-8 -*-
"""
portfolio_v2_online_fcfs_adapter_v1 — 在线 FCFS→Portfolio v2 薄适配器（产品单源）
=================================================================================
实验 `experiments/portfolio_adapter/src/adapter.py` 的产品化镜像：公开签名与返回
schema 逐字段不变，逻辑逐行保留。仅移除 (a) sys.path hack (b) importlib 按文件路径
加载冻结编译器（改为产品 constraint_compiler 直接导入）(c) 常量内联（改为产品
contracts 单源导入）。行为由 M3 等价门（G3）守护。

职责：当前任务实例 → 在线真实 FCFS → 七维族别特征 → train-only 族别索引
KNN 邻居证据（含 OOD）→ 返回 schema + raw 轨迹。fail-closed。

不承担：M3 计划组装、M4 LLM 规划、求解器执行、评价。
不修改 `knowledge/portfolio/published/v2/`。
"""

import json
import math
import time
import hashlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from railway_agent.portfolio.contracts import (
    FEATURE_KEYS, WEIGHTS, STATION_ORDER, FAMILIES,
    FAMILY_TO_SCENARIO_TYPE, SCENARIO_TYPE_TO_FAMILY, OFFICIAL_SOLVERS,
    EQUIV_TOLERANCE, K, OOD_PERCENTILE, FCFS_TIMEOUT_S, FCFS_STATUS_MISSING,
)
from railway_agent.portfolio.constraint_compiler import compile_to_delay_injection

# ─────────────────────────────────────────────────────────────────────────────
# 冻结数据路径（published/v2 为只读事实源；adapter_manifest.json 为事实源）
# ─────────────────────────────────────────────────────────────────────────────
_RAILWAY_ROOT = Path(__file__).resolve().parents[2]
PUBLISHED_DIR = _RAILWAY_ROOT / "knowledge" / "portfolio" / "published" / "v2"
PORTFOLIO_PATH = PUBLISHED_DIR / "portfolio_v2.json"
SCALERS_PATH = PUBLISHED_DIR / "feature_scalers_v2.json"


class AdapterError(Exception):
    """fail-closed 统一异常：携带 reason code。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


# ─────────────────────────────────────────────────────────────────────────────
# 数据加载
# ─────────────────────────────────────────────────────────────────────────────
def load_published_records() -> List[Dict]:
    with open(PORTFOLIO_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_scalers() -> Dict[str, Dict[str, Dict[str, float]]]:
    with open(SCALERS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_instance() -> Tuple[List[Dict], List[Dict]]:
    """加载与 v2 生产口径一致的实例（完整时刻表 + 车站拓扑）。"""
    from models.data_loader import load_trains, load_stations
    return load_trains(), load_stations()


# ─────────────────────────────────────────────────────────────────────────────
# 在线 FCFS
# ─────────────────────────────────────────────────────────────────────────────
def _hard_timeout_run(scheduler, delay_injection, timeout_s: int = FCFS_TIMEOUT_S):
    """支持 SIGALRM 的主线程启用超时；Windows 和非主线程不强制中断。"""
    import signal

    result = {}

    def _handler(signum, frame):
        raise TimeoutError(f"FCFS exceeded {timeout_s}s")

    old_handler = None
    use_alarm = False
    try:
        if signal.getsignal(signal.SIGALRM) is not None and threading_main():
            old_handler = signal.signal(signal.SIGALRM, _handler)
            signal.alarm(timeout_s)
            use_alarm = True
    except Exception:
        use_alarm = False
    try:
        result = scheduler.solve(delay_injection)
    except TimeoutError:
        raise AdapterError("FCFS_TIMEOUT", f"FCFS exceeded {timeout_s}s")
    finally:
        if use_alarm:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_handler)
    return result


def threading_main() -> bool:
    import threading
    return threading.current_thread() is threading.main_thread()


def run_fcfs(compiled_injection: Dict) -> Tuple[Dict, float]:
    """在线真实 FCFS：返回 (fcfs_dims, wall_clock_s)。失败抛 AdapterError。
    实例与 v2 基准同源（get_trains_pydantic/get_stations_pydantic），保证特征等价。"""
    from solver.fcfs_scheduler import FCFSScheduler
    from models.data_loader import get_trains_pydantic, get_stations_pydantic

    start = time.monotonic()
    try:
        di = compile_to_delay_injection(compiled_injection)
        pyd_trains = get_trains_pydantic()
        pyd_stations = get_stations_pydantic()
        scheduler = FCFSScheduler(pyd_trains, pyd_stations)
        res = _hard_timeout_run(scheduler, di)
    except AdapterError:
        raise
    except Exception as e:
        raise AdapterError("FCFS_INSTANCE_COMPILE_FAIL", f"{type(e).__name__}: {e}")
    wall_clock_s = round(time.monotonic() - start, 4)

    if not res.success or not res.optimized_schedule:
        raise AdapterError("FCFS_FAIL_OR_INCOMPLETE",
                           f"success={res.success} schedule_empty={not res.optimized_schedule}")

    affected = set()
    max_d = 0
    total_d = 0
    max_prop = 0
    for tid, stops in res.optimized_schedule.items():
        delays = [s.get("delay_seconds", 0) for s in stops]
        train_max = max(delays) if delays else 0
        if train_max > 0:
            affected.add(tid)
            max_d = max(max_d, train_max)
            total_d += sum(delays)
            delay_sites = sum(1 for d in delays if d > 0)
            max_prop = max(max_prop, delay_sites)

    fcfs_dims = {
        "affected_trains": len(affected),
        "total_delay_fcfs_min": round(total_d / 60, 1),
        "max_delay_fcfs_min": round(max_d / 60, 1),
        "schedule_hash": hashlib.sha256(
            json.dumps(res.optimized_schedule, sort_keys=True).encode()).hexdigest(),
        "propagation_depth_schedule": max_prop,  # TSL 派生源
        "delay_sites_by_train": max_prop,
    }
    return fcfs_dims, wall_clock_s


# ─────────────────────────────────────────────────────────────────────────────
# 七维族别特征
# ─────────────────────────────────────────────────────────────────────────────
def compute_features(family: str, trains_data: List[Dict], stations_data: List[Dict],
                     fcfs_dims: Dict, compiled_injection: Dict,
                     scene_params: Dict) -> Dict:
    """按族别语义计算 7 维特征（spec §5.2）。任何缺失/不可计算 → AdapterError。"""
    if family not in FAMILIES:
        raise AdapterError("UNKNOWN_OR_AMBIGUOUS_FAMILY", family)

    affected = fcfs_dims["affected_trains"]
    total_trains_full = len(trains_data)
    station_code = scene_params.get("station_code", "")

    if family == "temporary_speed_limit_abstract_v0":
        # 站序索引中心度（仅 track_count>0 站）
        all_station_codes = [s["station_code"] for s in stations_data if s.get("track_count", 0) > 0]
        station_centrality = 0.5
        if station_code in all_station_codes:
            idx = all_station_codes.index(station_code)
            n = len(all_station_codes)
            if n > 1:
                center = (n - 1) / 2
                station_centrality = round(1.0 - abs(idx - center) / center, 3)
        count_at_station = sum(
            1 for td in trains_data
            if any(s.get("station_code") == station_code
                   for s in td.get("schedule", {}).get("stops", []))
        )
        traffic_density = round(count_at_station / total_trains_full, 3) if total_trains_full > 0 else 0.0
        propagation_depth = fcfs_dims["propagation_depth_schedule"]
        network_scope = round(affected / total_trains_full, 3) if total_trains_full > 0 else 0.0
        return {
            "affected_trains": affected,
            "total_delay_fcfs_min": fcfs_dims["total_delay_fcfs_min"],
            "max_delay_fcfs_min": fcfs_dims["max_delay_fcfs_min"],
            "propagation_depth": propagation_depth,
            "station_centrality": station_centrality,
            "traffic_density": traffic_density,
            "network_scope": network_scope,
        }

    # SF / SB
    injected = compiled_injection.get("injected_delays", [])
    propagation_depth = len(set(inj.get("train_id", "") for inj in injected if inj.get("train_id")))
    pos = STATION_ORDER.index(station_code) if station_code in STATION_ORDER else 6
    station_centrality = round(1.0 - abs(pos - 6) / 12, 3)
    primary_trains = scene_params.get("primary_trains", [])
    total_trains = len(primary_trains) if primary_trains else 1
    initial_delay_count = scene_params.get("initial_delay_train_count", 1)
    traffic_density = round(initial_delay_count / total_trains, 3)
    network_scope = round(affected / total_trains, 3)
    return {
        "affected_trains": affected,
        "total_delay_fcfs_min": fcfs_dims["total_delay_fcfs_min"],
        "max_delay_fcfs_min": fcfs_dims["max_delay_fcfs_min"],
        "propagation_depth": propagation_depth,
        "station_centrality": station_centrality,
        "traffic_density": traffic_density,
        "network_scope": network_scope,
    }


# ─────────────────────────────────────────────────────────────────────────────
# train-only 索引 + 距离/OOD
# ─────────────────────────────────────────────────────────────────────────────
def _vector(features: Dict) -> List[float]:
    return [float(features.get(k, 0)) for k in FEATURE_KEYS]


class OnlineFcfsAdapter:
    def __init__(self, records: List[Dict], scalers: Dict,
                 recompute_tsl_features: bool = True):
        from solver.contract import SOLVER_CONTRACT_VERSION
        if not records or any(r.get('model_contract_version') != SOLVER_CONTRACT_VERSION for r in records):
            raise AdapterError('PORTFOLIO_CONTRACT_MISMATCH',
                '冻结Portfolio未声明当前TTR合同；禁止混合新FCFS特征与旧目标标签。需在独立版本重建。')
        self.model_contract_version = SOLVER_CONTRACT_VERSION
        self.records = records
        self.published_scalers = scalers
        self.scalers: Dict[str, Dict[str, Dict[str, float]]] = {}
        self.index: Dict[str, List[Dict]] = {}
        self.ood_thresholds: Dict[str, float] = {}
        self.recompute_tsl_features = recompute_tsl_features
        self._build_index()
        self._fit_effective_scalers()
        self._compute_ood_thresholds()

    def _build_index(self):
        for fam in FAMILIES:
            train_recs = [r for r in self.records
                          if r["scenario_family"] == fam and r["split"] == "train"]
            index = []
            for r in train_recs:
                feats = r.get("features", {})
                # DP6-resolution: TSL 索引特征用当前在线 FCFS 口径重派生（与查询同源），
                # 消除 legacy_salvaged_median_of_3 特征分布漂移；published/v2/ 不修改。
                if fam.startswith("temporary") and self.recompute_tsl_features:
                    feats = self._recompute_tsl_features(r)
                if not feats or all(v == 0 and k != "station_centrality" for k, v in feats.items()):
                    raise AdapterError("INDEX_FEATURE_MISSING", f"{r['scenario_id']} features empty")
                index.append({
                    "scenario_id": r["scenario_id"],
                    "features": feats,
                    "vector": _vector(feats),
                    "base_condition_fingerprint": r["base_condition_fingerprint"],
                    "perturbation_fingerprint": r["perturbation_fingerprint"],
                    "split": r["split"],
                    "feature_source": "online_fcfs" if fam.startswith("temporary") else "published",
                    "solver_results": r.get("solver_results", {}),
                })
            if len(index) != 120:
                raise AdapterError("INDEX_SPLIT_VIOLATION",
                                   f"{fam} train index={len(index)}, expected 120")
            self.index[fam] = index

    def _recompute_tsl_features(self, record: Dict) -> Dict:
        """对 TSL train 记录用当前在线 FCFS 重派生 7 维特征（TSL 族别语义）。"""
        trains_data, stations_data = load_instance()
        fcfs_dims, _ = run_fcfs(record["compiled_delay_injection"])
        return compute_features("temporary_speed_limit_abstract_v0", trains_data,
                                stations_data, fcfs_dims,
                                record["compiled_delay_injection"],
                                record["scene_params"])

    def _fit_effective_scalers(self):
        """有效 scaler：SF/SB 用发布 scaler（等价已验证）；TSL 用重派生 train 特征重拟合。"""
        for fam in FAMILIES:
            if fam.startswith("temporary"):
                values = {k: [r["features"].get(k, 0) for r in self.index[fam]] for k in FEATURE_KEYS}
                self.scalers[fam] = {
                    k: {"mean": sum(v) / len(v),
                        "std": (sum((x - sum(v) / len(v)) ** 2 for x in v) / len(v)) ** 0.5
                        if (sum((x - sum(v) / len(v)) ** 2 for x in v) / len(v)) > 1e-10 else 1.0}
                    for k, v in values.items()
                }
            else:
                self.scalers[fam] = self.published_scalers.get(fam, {})

    def _distance(self, q_vec: List[float], x_vec: List[float], fam: str) -> float:
        scaler = self.scalers.get(fam, {})
        sum_sq = 0.0
        for i, key in enumerate(FEATURE_KEYS):
            sc = scaler.get(key, {})
            mean = sc.get("mean", 0.0)
            std = sc.get("std", 1.0)
            if not std or std <= 1e-10:
                std = 1.0
            za = (q_vec[i] - mean) / std
            zb = (x_vec[i] - mean) / std
            w = WEIGHTS.get(key, 1.0)
            sum_sq += w * (za - zb) ** 2
        return math.sqrt(sum_sq)

    def _compute_ood_thresholds(self):
        for fam in FAMILIES:
            recs = self.index[fam]
            nearest_dists = []
            for r in recs:
                best = None
                for o in recs:
                    if o["scenario_id"] == r["scenario_id"]:
                        continue
                    if o["base_condition_fingerprint"] == r["base_condition_fingerprint"]:
                        continue
                    d = self._distance(r["vector"], o["vector"], fam)
                    if best is None or d < best:
                        best = d
                if best is not None:
                    nearest_dists.append(best)
            if not nearest_dists:
                raise AdapterError("OOD_COMPUTE_FAIL", f"{fam} no train nearest distances")
            nearest_dists.sort()
            p95_idx = max(0, min(len(nearest_dists) - 1,
                                 int(math.ceil(OOD_PERCENTILE / 100.0 * len(nearest_dists))) - 1))
            self.ood_thresholds[fam] = round(nearest_dists[p95_idx], 6)

    # ─────────────────────────────────────────────────────────────────────
    def query(self, family: str, compiled_injection: Dict, scene_params: Dict,
              instance_id: str, fcfs_config: str = None) -> Dict:
        """唯一查询入口。返回 spec §7 schema；失败抛 AdapterError（fail-closed）。"""
        fcfs_config = fcfs_config or self.model_contract_version
        if fcfs_config != self.model_contract_version:
            raise AdapterError('PORTFOLIO_CONTRACT_MISMATCH', '查询FCFS版本与Portfolio版本不同')
        if family not in FAMILIES:
            raise AdapterError("UNKNOWN_OR_AMBIGUOUS_FAMILY", family)
        stype = compiled_injection.get("scenario_type", "")
        if FAMILY_TO_SCENARIO_TYPE[family] != stype:
            raise AdapterError("FAMILY_SCENARIO_TYPE_MISMATCH",
                               f"{family} vs {stype}")

        # 1. 在线 FCFS
        trains_data, stations_data = load_instance()
        fcfs_dims, wall_clock_s = run_fcfs(compiled_injection)

        # 2. 七维特征（族别语义）
        features = compute_features(family, trains_data, stations_data, fcfs_dims,
                                    compiled_injection, scene_params)

        # 3. KNN（train-only 索引，base 去重，LOO 排除）
        q_vec = _vector(features)
        scored = []
        for rec in self.index[family]:
            if rec["scenario_id"] == instance_id:
                continue
            if rec["base_condition_fingerprint"] == scene_params.get("base_condition_fingerprint"):
                continue
            d = self._distance(q_vec, rec["vector"], family)
            scored.append((d, 1.0 / (1.0 + d), rec))
        scored.sort(key=lambda x: x[1], reverse=True)

        seen_bases = set()
        neighbors = []
        for d, sim, rec in scored:
            base = rec["base_condition_fingerprint"]
            if base in seen_bases:
                continue
            seen_bases.add(base)
            neighbors.append({
                "scenario_id": rec["scenario_id"],
                "base_condition_fingerprint": base,
                "distance": round(d, 6),
                "similarity": round(sim, 6),
                "solver_profiles": {
                    s: {
                        "success": rec["solver_results"].get(s, {}).get("success"),
                        "total_delay_min": rec["solver_results"].get(s, {}).get("total_delay_min"),
                        "max_delay_min": rec["solver_results"].get(s, {}).get("max_delay_min"),
                        "time_s": rec["solver_results"].get(s, {}).get("time_s"),
                        "n_valid_runs": rec["solver_results"].get(s, {}).get("n_valid_runs"),
                    } for s in OFFICIAL_SOLVERS
                },
            })
            if len(neighbors) >= K:
                break

        # 4. OOD
        is_ood = False
        ood_reason = None
        if neighbors:
            nearest_dist = neighbors[0]["distance"]
            if nearest_dist > self.ood_thresholds[family]:
                is_ood = True
                ood_reason = (f"nearest_distance={nearest_dist:.4f} > "
                              f"threshold={self.ood_thresholds[family]:.4f}")

        # 5. solver_rankings（确定性聚合，决策记录 DP4；M3 计划组装在 Exp2）
        rankings = self._deterministic_rankings(neighbors, "Q")

        # 6. raw 轨迹
        raw_record = {
            "instance_id": instance_id,
            "scenario_family": family,
            "fcfs_version": fcfs_config,
            "fcfs_status": "success",
            "fcfs_wall_clock_s": wall_clock_s,
            "fcfs_source_dims": {
                "total_delay_min": fcfs_dims["total_delay_fcfs_min"],
                "max_delay_min": fcfs_dims["max_delay_fcfs_min"],
                "affected_trains": fcfs_dims["affected_trains"],
            },
            "fcfs_schedule_hash": fcfs_dims["schedule_hash"],
            "query_features": features,
            "neighbors": [
                {"scenario_id": n["scenario_id"], "base_condition_fingerprint": n["base_condition_fingerprint"],
                 "distance": n["distance"], "similarity": n["similarity"]} for n in neighbors
            ],
            "is_ood": is_ood,
            "ood_reason": ood_reason,
            "ood_threshold": self.ood_thresholds[family],
            "computed_reuse": True,  # 同实例同配置时该次在线 FCFS 兼作强制 FCFS 候选（物理一次）
        }

        return {
            "adapter_release": "portfolio_v2_online_fcfs_adapter_v1",
            "instance_id": instance_id,
            "scenario_family": family,
            "fcfs": {
                "status": "success",
                "solver_version": fcfs_config,
                "config": self.model_contract_version,
                "total_delay_min": fcfs_dims["total_delay_fcfs_min"],
                "max_delay_min": fcfs_dims["max_delay_fcfs_min"],
                "affected_trains": fcfs_dims["affected_trains"],
                "wall_clock_s": wall_clock_s,
            },
            "query_features": features,
            "retrieval": {
                "index_family": family,
                "index_split": "train",
                "n_indexed": len(self.index[family]),
                "neighbors": neighbors,
                "is_ood": is_ood,
                "ood_reason": ood_reason,
                "ood_threshold": self.ood_thresholds[family],
            },
            "solver_rankings": rankings,
            "status": "SUCCESS",
            "raw_path": f"results/raw/{instance_id}",
        }, raw_record

    def _deterministic_rankings(self, neighbors: List[Dict], objective: str) -> List[Dict]:
        """确定性聚合排序（Q）：对每个官方求解器，取 top-k 邻居中 eligible 的平均 total_delay_min 升序。
        eligible = success=true 且 total_delay_min 为有限非负数（18 号 §3.11.2 白名单/成功/有限约束）。"""
        scores = {}
        for s in OFFICIAL_SOLVERS:
            vals = []
            for n in neighbors:
                p = n["solver_profiles"].get(s, {})
                if p.get("success") and isinstance(p.get("total_delay_min"), (int, float)) \
                        and p["total_delay_min"] >= 0 and math.isfinite(p["total_delay_min"]):
                    vals.append(p["total_delay_min"])
            if vals:
                scores[s] = round(sum(vals) / len(vals), 4)
        ranking = [{"solver": s, "aggregate_cost_min": scores[s], "basis": "mean_topk_eligible_q"}
                   for s in sorted(scores, key=lambda x: (scores[x], OFFICIAL_SOLVERS.index(x)))]
        return ranking


# ─────────────────────────────────────────────────────────────────────────────
# raw 持久化（append-only）
# ─────────────────────────────────────────────────────────────────────────────
def append_raw(run_dir: Path, record: Dict):
    run_dir.mkdir(parents=True, exist_ok=True)
    with open(run_dir / "adapter_raw.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
