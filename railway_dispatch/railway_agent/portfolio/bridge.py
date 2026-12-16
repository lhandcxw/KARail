# -*- coding: utf-8 -*-
"""
Portfolio v2 — L2 在线查询桥（真实验编译链路，运行模式 A）
===========================================================
把实时 AccidentCard 编译为 v2 frozen 口径的 `compiled_delay_injection`，走产品
OnlineFcfsAdapter（在线真实 FCFS → 七维族别特征 → train-only 族内 KNN + OOD →
确定性求解器排序证据）。进程级懒加载单例（adapter init 需在线重派生 TSL train
特征，耗时取决于环境；仅首次承担）。

降级承诺（fail-closed，绝不伪造、绝不抛异常）：族别不可判定 / 站点或区间不可解析 /
受影响列车不在 canonical 时刻表或不经停目标站 / 无时长 / 编译或往返校验失败 /
adapter 查询失败 / OOD / 空邻居 / 其它异常 → `matched=False`（reason 透出），
由 L2 走既有无 portfolio 分支。

OOD 语义与论文 M3/M4 不同：本产品在线路径对越分布样本**不背书**（论文实验对
OOD 仍给结果；此处 matched=False，仅透出邻居/阈值供 LLM 文本说明）。写入 docs。

场景编译口径与实验 `constraint_builders.py` 冻结模板逐族对齐（scenario_type /
station 注入 / delay=duration 秒）；FCFS 求解链不读取 InjectedDelay.timestamp
（solver/base 仅依赖 train_id/station_code/initial_delay_seconds），故 timestamp
置空与冻结存档一致，链路对时间戳不敏感。
"""
import logging
from typing import Any, Dict, List, Optional

from railway_agent.portfolio.adapter import (
    OnlineFcfsAdapter, AdapterError, load_published_records, load_scalers,
)
from railway_agent.portfolio.contracts import (
    STATION_ORDER, FAMILY_TO_SCENE_CATEGORY, SCENE_CATEGORY_TO_FAMILY,
    FAMILY_TO_SCENARIO_TYPE, ScenarioFamily, FAMILY_CODE,
)
from railway_agent.portfolio.constraint_compiler import validate_roundtrip
from railway_agent.portfolio.fingerprints import semantic_sha256
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)

# 区间按 STATION_ORDER 相邻配对（11 条实测区间 + 北京西起）。section = up-down 序号对
_SECTIONS = [(STATION_ORDER[i], STATION_ORDER[i + 1])
             for i in range(len(STATION_ORDER) - 1)]
_SECTION_KEYS = {f"{u}-{d}" for u, d in _SECTIONS}

# solver 族短码（供 instance_id 前缀）
_FAMILY_CODE = {f.value if hasattr(f, "value") else f: c
                for f, c in FAMILY_CODE.items()}


class _NoMatch(Exception):
    """内部降级信号：reason = fail-closed 编码。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


# ─────────────────────────────────────────────────────────────────────────────
# 进程级懒加载单例
# ─────────────────────────────────────────────────────────────────────────────
_SINGLETON: Dict[str, Optional[OnlineFcfsAdapter]] = {"adapter": None}


def _get_adapter() -> Optional[OnlineFcfsAdapter]:
    """懒加载 OnlineFcfsAdapter；首次初始化在线重派生 TSL train 特征。"""
    if _SINGLETON["adapter"] is None:
        try:
            _SINGLETON["adapter"] = OnlineFcfsAdapter(
                load_published_records(), load_scalers())
        except Exception as e:  # fail-closed：索引构建失败 → 本轮不可用
            logger.error(f"[PortfolioBridge] adapter init 失败: {e}")
            _SINGLETON["adapter"] = False  # 哨兵：进程内不再重试
            return None
    return _SINGLETON["adapter"] if _SINGLETON["adapter"] is not False else None


# ─────────────────────────────────────────────────────────────────────────────
# 解析工具（纯 canonical 校验，不伪造）
# ─────────────────────────────────────────────────────────────────────────────

def _code_of_station_name(name: str, name_to_code: Dict[str, str]) -> Optional[str]:
    if not name:
        return None
    name = name.strip()
    if name in name_to_code:
        return name_to_code[name]
    if name + "站" in name_to_code:
        return name_to_code[name + "站"]
    return name if name in STATION_ORDER else None


def _name_to_code_map(stations) -> Dict[str, str]:
    """station dicts（{station_code, station_name}）→ 名称→编码别名表。"""
    m: Dict[str, str] = {}
    for s in stations or []:
        if isinstance(s, dict):
            code = s.get("station_code", "")
            nm = s.get("station_name", "")
        else:
            code = getattr(s, "station_code", "")
            nm = getattr(s, "station_name", "")
        if code:
            m[code] = code
            if nm:
                m[nm] = code
                m[nm + "站"] = code
    return m


def _resolve_station_code(card, stations) -> Optional[str]:
    """card 位置解析到走廊站码。不可解析返回 None（不猜测站外地点）。"""
    m = _name_to_code_map(stations)
    loc_code = getattr(card, "location_code", "") or ""
    if loc_code and "-" not in loc_code:
        c = _code_of_station_name(loc_code, m)
        if c:
            return c
    loc_name = getattr(card, "location_name", "") or ""
    return _code_of_station_name(loc_name, m)


def _resolve_section(card, stations) -> Optional[tuple]:
    """card 区间解析到走廊相邻站对 (up, down)。不可解析返回 None。"""
    m = _name_to_code_map(stations)
    raw = ""
    loc_code = getattr(card, "location_code", "") or ""
    if "-" in loc_code:
        raw = loc_code
    raw = raw or (getattr(card, "affected_section", "") or "")
    if not raw:
        # 位置本身就是站（如区间封锁落在站外下游区间），block 该站的下游区间
        st = _resolve_station_code(card, stations)
        if st:
            return _section_downstream(st)
        return None
    # 分隔符兼容 - / — / →
    for sep in ("-", "—", "~", "→", "-"):
        parts = [p.strip() for p in raw.split(sep) if p.strip()]
        if len(parts) == 2:
            a = _code_of_station_name(parts[0], m)
            b = _code_of_station_name(parts[1], m)
            if a and b and f"{a}-{b}" in _SECTION_KEYS:
                return (a, b)
    return None


def _section_downstream(station: str) -> Optional[tuple]:
    """该站的下游相邻区间；终点站（AYD）回退上游相邻区间。"""
    idx = STATION_ORDER.index(station) if station in STATION_ORDER else -1
    if idx < 0:
        return None
    if idx < len(STATION_ORDER) - 1:
        return (STATION_ORDER[idx], STATION_ORDER[idx + 1])
    # 终点站：封锁其上游区间（与实验 SBBuilder ENDPOINT 语义一致）
    return (STATION_ORDER[idx - 1], STATION_ORDER[idx])


def _trains_at(trains, station_code: str) -> set:
    """canonical 时刻表中确实经停 station_code 的列车 id 集合。"""
    out = set()
    for td in trains or []:
        if isinstance(td, dict):
            tid = td.get("train_id", "")
            stops = td.get("schedule", {}).get("stops", [])
        else:
            tid = getattr(td, "train_id", "")
            sched = getattr(td, "schedule", None)
            stops = list(getattr(sched, "stops", [])) if sched else []
        if not tid:
            continue
        for st in stops:
            sc = st.get("station_code") if isinstance(st, dict) else getattr(st, "station_code", "")
            if sc == station_code:
                out.add(tid)
                break
    return out


def _time_to_seconds(t: str) -> int:
    parts = str(t).strip().split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 3600 + int(parts[1]) * 60
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        pass
    return 0


def _arrival_seconds(trains, train_id: str, station_code: str) -> int:
    for td in trains or []:
        if isinstance(td, dict):
            tid = td.get("train_id", "")
            stops = td.get("schedule", {}).get("stops", [])
        else:
            tid = getattr(td, "train_id", "")
            sched = getattr(td, "schedule", None)
            stops = list(getattr(sched, "stops", [])) if sched else []
        if tid != train_id:
            continue
        for st in stops:
            sc = st.get("station_code") if isinstance(st, dict) else getattr(st, "station_code", "")
            if sc == station_code:
                arr = st.get("arrival_time") if isinstance(st, dict) else getattr(st, "arrival_time", "")
                dep = st.get("departure_time") if isinstance(st, dict) else getattr(st, "departure_time", "")
                return _time_to_seconds(arr or dep)
    return 0


def _valid_affected(card, trains, station_code: str) -> List[str]:
    """受影响列车 ∩ canonical 经停该站集合（不伪造，剔除则不延误）。"""
    at = _trains_at(trains, station_code)
    ids = list(getattr(card, "affected_train_ids", None) or [])
    return [tid for tid in ids if tid in at]


def _scene_base(card, station_code: str, valid: List[str],
                stations) -> Dict[str, Any]:
    nm = ""
    for s in stations or []:
        code = s.get("station_code") if isinstance(s, dict) else getattr(s, "station_code", "")
        if code == station_code:
            nm = s.get("station_name") if isinstance(s, dict) else getattr(s, "station_name", "")
            break
    return {
        "type": getattr(card, "scene_category", "") or "",
        "station_code": station_code,
        "station_name": nm,
        "duration_minutes": int(round(getattr(card, "expected_duration", None) or 0)),
        "primary_trains": sorted(valid),
        "initial_delay_train_count": len(valid),
    }


def _delay_seconds(card) -> int:
    return int(round((getattr(card, "expected_duration", None) or 0) * 60))


def _instance_id(family: str, payload: Dict) -> str:
    code = _FAMILY_CODE.get(family, family.split("_")[0])
    h = semantic_sha256(payload).split(":", 1)[1][:16]
    return f"live_{code}-{h}"


# ─────────────────────────────────────────────────────────────────────────────
# 族别编译
# ─────────────────────────────────────────────────────────────────────────────

def _build_compiled(card, family: str, trains, stations):
    """按族镜像实验 constraint_builders 冻结模板，返回 (compiled, scene)。"""
    duration_seconds = _delay_seconds(card)
    if duration_seconds <= 0:
        raise _NoMatch("no_duration",
                       f"expected_duration={getattr(card, 'expected_duration', None)}")

    if family == "temporary_speed_limit_abstract_v0":
        station = _resolve_station_code(card, stations)
        if not station:
            raise _NoMatch("station_unresolved",
                           f"location_code={getattr(card, 'location_code', '')} "
                           f"location_name={getattr(card, 'location_name', '')}")
        valid = _valid_affected(card, trains, station)
        if not valid:
            raise _NoMatch("no_valid_train", f"no affected train passes {station}")
        scene = _scene_base(card, station, valid, stations)
        compiled = {
            "scenario_type": FAMILY_TO_SCENARIO_TYPE[family],
            "scenario_id": "",
            "injected_delays": [
                {"train_id": tid,
                 "location": {"location_type": "station", "station_code": station},
                 "initial_delay_seconds": duration_seconds, "timestamp": ""}
                for tid in sorted(valid)
            ],
            "affected_trains": sorted(valid),
            "scenario_params": dict(scene),
        }
        return compiled, scene

    if family == "sudden_failure_abstract_v1":
        station = _resolve_station_code(card, stations)
        if not station:
            raise _NoMatch("station_unresolved",
                           f"location_code={getattr(card, 'location_code', '')}")
        candidates = _valid_affected(card, trains, station)
        if not candidates:
            raise _NoMatch("no_valid_train", f"no affected train passes {station}")
        # 镜像 SFBuilder：按到达时间升序取最先到达者作为故障列车
        candidates.sort(key=lambda tid: (_arrival_seconds(trains, tid, station), tid))
        failed = candidates[0]
        scene = _scene_base(card, station, candidates, stations)
        scene.update({
            "failed_train_id": failed,
            "repair_duration_seconds": duration_seconds,
        })
        compiled = {
            "scenario_type": FAMILY_TO_SCENARIO_TYPE[family],
            "scenario_id": "",
            "injected_delays": [
                {"train_id": failed,
                 "location": {"location_type": "station", "station_code": station},
                 "initial_delay_seconds": duration_seconds, "timestamp": ""}
            ],
            "affected_trains": [failed],
            "scenario_params": dict(scene),
        }
        return compiled, scene

    if family == "section_blockage_abstract_v1":
        sect = _resolve_section(card, stations)
        if not sect:
            raise _NoMatch("section_unresolved",
                           f"location_code={getattr(card, 'location_code', '')} "
                           f"affected_section={getattr(card, 'affected_section', '')}")
        up, down = sect
        hold = up
        valid = _valid_affected(card, trains, hold)
        if not valid:
            raise _NoMatch("no_valid_train", f"no affected train passes hold station {hold}")
        scene = _scene_base(card, hold, valid, stations)
        scene.update({
            "section_id": f"{up}-{down}",
            "upstream_station": up,
            "downstream_station": down,
            "hold_station": hold,
        })
        compiled = {
            "scenario_type": FAMILY_TO_SCENARIO_TYPE[family],
            "scenario_id": "",
            "injected_delays": [
                {"train_id": tid,
                 "location": {"location_type": "station", "station_code": hold},
                 "initial_delay_seconds": duration_seconds, "timestamp": ""}
                for tid in sorted(valid)
            ],
            "affected_trains": sorted(valid),
            "scenario_params": dict(scene),
        }
        return compiled, scene

    raise _NoMatch("unknown_family", family)


# ─────────────────────────────────────────────────────────────────────────────
# 结果组装（L2 工具契约对齐 + query_info 证据）
# ─────────────────────────────────────────────────────────────────────────────

def _matched_result(result: Dict, raw: Dict, family: str,
                    instance_id: str, compiled: Dict) -> Dict[str, Any]:
    neighbors = result["retrieval"]["neighbors"]
    rankings = result.get("solver_rankings", [])
    sims = [n["similarity"] for n in neighbors]
    confidence = round(sum(sims) / len(sims), 6) if sims else 0.0
    top_solvers = [x["solver"] for x in rankings[:5]]
    recommended = rankings[0]["solver"] if rankings else ""

    # suggested_time_limit：推荐求解器在邻居中的成功运行 time_s 均值 clamp [30,120]
    tl = _neighbor_time_limit(result, recommended)
    gap_default = DispatchEnvConfig.get("agent_workflow.l2_optimality_gap_default", 0.05)

    return {
        "available": True,
        "matched": True,
        "confidence": confidence,
        "top_solvers": top_solvers,
        "solver_rankings": rankings[:5],
        "recommended_solver": recommended,
        "recommended_combination": "+".join((top_solvers + ["fcfs"])[:3]),
        "combination_rationale": (
            f"族内训练库K近邻({len(neighbors)})确定性聚合，objective=Q(总延误最小)，"
            f"相似度均值 {confidence:.3f}"),
        "recommended_strategy": recommended,
        "mip_worth_it": _mip_worth_it(rankings),
        "suggested_time_limit": tl,
        "suggested_optimality_gap": gap_default,
        "query_info": {
            "adapter_release": result.get("adapter_release", ""),
            "instance_id": instance_id,
            "scenario_family": family,
            "n_indexed": result["retrieval"]["n_indexed"],
            "neighbors": [{"scenario_id": n["scenario_id"],
                           "distance": n["distance"], "similarity": n["similarity"]}
                          for n in neighbors],
            "is_ood": result["retrieval"]["is_ood"],
            "ood_reason": result["retrieval"]["ood_reason"],
            "ood_threshold": result["retrieval"]["ood_threshold"],
            "fcfs": result["fcfs"],
        },
    }


def _neighbor_time_limit(result: Dict, solver: str) -> Optional[int]:
    if not solver:
        return None
    vals = []
    for n in result["retrieval"]["neighbors"]:
        p = n["solver_profiles"].get(solver, {})
        t = p.get("time_s")
        if p.get("success") and isinstance(t, (int, float)) and t > 0 and float(t) == t:
            vals.append(float(t))
    if not vals:
        return None
    mean = sum(vals) / len(vals)
    return max(30, min(120, int(round(mean))))


def _mip_worth_it(rankings: List[Dict]) -> bool:
    idx = {r["solver"]: i for i, r in enumerate(rankings)}
    if "mip" not in idx:
        return False
    if "fcfs" not in idx:
        return True
    return idx["mip"] < idx["fcfs"]


def _failed(reason: str, detail: str = "", query_info: Optional[Dict] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"available": True, "matched": False,
                           "reason": reason}
    if detail:
        out["detail"] = detail
    if query_info:
        out["query_info"] = query_info
    return out


# ─────────────────────────────────────────────────────────────────────────────
# 顶层入口（L2 planner 唯一产品调用方）
# ─────────────────────────────────────────────────────────────────────────────
def query_portfolio(accident_card, planner_ctx=None, trains=None,
                    stations=None) -> Dict[str, Any]:
    """实时 AccidentCard → 族内 KNN 证据。永不抛异常；不可判→matched=False。

    planner_ctx：L2 持有对象，可含 trains/stations（dict 列表，canonical 全量）。
    """
    try:
        from solver.contract import SOLVER_CONTRACT_VERSION
        # Frozen rankings were measured under an earlier solver contract. They
        # must be requalified before being presented as current ranking evidence.
        records = load_published_records()
        if not records or any(record.get('solver_contract_version') != SOLVER_CONTRACT_VERSION for record in records):
            return _failed('solver_contract_requalification_required',
                           '历史Portfolio未标注当前求解约束契约；使用既有无Portfolio分支并实际求解，冻结研究记录保持。')
        trains = trains if trains is not None else getattr(planner_ctx, "trains", None)
        stations = stations if stations is not None else getattr(planner_ctx, "stations", None)
        if trains is None or stations is None:
            from models.data_loader import load_trains, load_stations
            trains = load_trains() if trains is None else trains
            stations = load_stations() if stations is None else stations

        category = getattr(accident_card, "scene_category", "") or ""
        family = SCENE_CATEGORY_TO_FAMILY.get(category)
        if not family:
            return _failed("unknown_family",
                           f"scene_category={category} (允许: "
                           f"{sorted(FAMILY_TO_SCENE_CATEGORY.keys())})")

        adapter = _get_adapter()
        if adapter is None:
            return _failed("adapter_unavailable",
                           "OnlineFcfsAdapter 单例初始化失败")

        compiled, scene = _build_compiled(accident_card, family, trains, stations)
        if not validate_roundtrip(compiled):
            return _failed("compile_failed", "compile/roundtrip 校验未通过")
        payload = {
            "scene_category": category,
            "location": str(getattr(accident_card, "location_code", "") or
                            getattr(accident_card, "location_name", "") or ""),
            "affected_section": getattr(accident_card, "affected_section", "") or "",
            "duration_seconds": _delay_seconds(accident_card),
            "affected": sorted(scene["primary_trains"]),
        }
        instance_id = _instance_id(family, payload)
        result, raw = adapter.query(family, compiled, scene,
                                    instance_id=instance_id, fcfs_config="frozen_v1")

        if not result["retrieval"]["neighbors"]:
            return _failed("no_neighbor", "族内训练库无可用邻居", _query_info_min(result))
        if result["retrieval"]["is_ood"]:
            return _failed("ood", result["retrieval"]["ood_reason"], _query_info_min(result))

        return _matched_result(result, raw, family, instance_id, compiled)
    except _NoMatch as e:
        return _failed(e.reason, e.detail)
    except AdapterError as e:
        logger.warning(f"[PortfolioBridge] AdapterError: {e.reason}: {e.detail}")
        return _failed("adapter_error", f"{e.reason}: {e.detail}")
    except Exception as e:  # 回退不抛：任意内部异常 → matched=False:internal
        logger.error(f"[PortfolioBridge] internal: {type(e).__name__}: {e}")
        return _failed("internal", f"{type(e).__name__}: {e}")


def _query_info_min(result: Dict) -> Dict[str, Any]:
    retrieval = result.get("retrieval", {})
    return {
        "scenario_family": result.get("scenario_family", ""),
        "n_indexed": retrieval.get("n_indexed"),
        "is_ood": retrieval.get("is_ood"),
        "ood_reason": retrieval.get("ood_reason"),
        "ood_threshold": retrieval.get("ood_threshold"),
        "fcfs": result.get("fcfs"),
    }
