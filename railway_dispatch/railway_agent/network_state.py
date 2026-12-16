# -*- coding: utf-8 -*-
"""
路网感知模块 (NetworkStateProvider)
提供实时的铁路网络状态感知能力：图定时刻表查询、列车位置推断、延误感知、影响分析
"""

import logging
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta
from collections import defaultdict

from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class NetworkStateProvider:
    """
    路网状态感知器
    基于图定时刻表数据，提供实时路网状态查询和延误感知
    服务于 L2 态势感知（assess_impact）和调度员决策支持
    """

    def __init__(self):
        self._trains: Dict[str, dict] = {}       # train_id → train data
        self._stations: Dict[str, dict] = {}     # station_code → station data
        self._station_order: List[str] = []      # ordered station codes
        self._loaded = False

    # ── 数据加载 ──────────────────────────────────────────────

    @classmethod
    def from_timetable(cls, trains, stations):
        """Build a detached network view; never replace the global L2 cache."""
        provider = cls()
        provider._trains = {train.train_id: train.model_dump(mode='json') for train in trains}
        provider._stations = {station.station_code: station.model_dump(mode='json') for station in stations}
        provider._station_order = [station.station_code for station in stations]
        provider._loaded = True
        return provider

    def load(self) -> bool:
        """加载时刻表和车站数据。成功返回 True。"""
        try:
            from models.data_loader import load_trains, load_stations, get_station_codes, get_trains_pydantic
            raw_trains = load_trains()
            normalized_stops = {
                (train.train_id, index): stop
                for train in get_trains_pydantic() for index, stop in enumerate(train.schedule.stops)
            }
            raw_stations = load_stations()
            station_codes = get_station_codes()

            self._station_order = station_codes

            for t in raw_trains:
                tid = t.get("train_id", "")
                if tid:
                    # 原始记录可能没有停站标记；沿用统一数据模型的计算结果。
                    # 复制嵌套对象，避免修改数据加载器的共享缓存。
                    schedule = dict(t.get("schedule", {}))
                    stops = []
                    for index, source_stop in enumerate(schedule.get("stops", [])):
                        stop = dict(source_stop)
                        normalized = normalized_stops.get((tid, index))
                        if normalized is not None and normalized.station_code == stop.get("station_code"):
                            stop["is_stopped"] = normalized.is_stopped
                            stop["stop_duration"] = normalized.stop_duration
                        stops.append(stop)
                    schedule["stops"] = stops
                    self._trains[tid] = {**t, "schedule": schedule}

            for s in raw_stations:
                sc = s.get("station_code", "")
                if sc:
                    self._stations[sc] = s

            self._loaded = True
            logger.info(f"[路网感知] 已加载 {len(self._trains)} 列列车, {len(self._stations)} 个车站")
            return True
        except Exception as e:
            logger.error(f"[路网感知] 数据加载失败: {e}")
            return False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    # ── 基础查询 ──────────────────────────────────────────────

    def get_train_schedule(self, train_id: str) -> Optional[dict]:
        """获取列车的完整时刻表（所有停站及到发时间）"""
        train = self._trains.get(train_id)
        if not train:
            return None
        stops = train.get("schedule", {}).get("stops", [])
        return {
            "train_id": train_id,
            "train_type": train.get("train_type", "高速动车组"),
            "total_stops": len(stops),
            "stops": stops,
            "origin": stops[0].get("station_name", "") if stops else "",
            "terminal": stops[-1].get("station_name", "") if stops else "",
            "departure_time": stops[0].get("departure_time", "") if stops else "",
            "arrival_time": stops[-1].get("arrival_time", "") if stops else "",
        }

    def get_station_timetable(self, station_code: str) -> dict:
        """获取某车站所有经过列车的时刻表"""
        trains_at_station = []
        for tid, train in self._trains.items():
            stops = train.get("schedule", {}).get("stops", [])
            for stop in stops:
                if stop.get("station_code") == station_code:
                    trains_at_station.append({
                        "train_id": tid,
                        "arrival_time": stop.get("arrival_time", ""),
                        "departure_time": stop.get("departure_time", ""),
                        "is_stopped": stop.get("is_stopped", True),
                    })
                    break

        trains_at_station.sort(key=lambda x: x.get("arrival_time", "99:99"))
        station_info = self._stations.get(station_code, {})
        return {
            "station_code": station_code,
            "station_name": station_info.get("station_name", station_code),
            "track_count": station_info.get("track_count", 0),
            "total_trains": len(trains_at_station),
            "trains": trains_at_station[:50],
        }

    def get_train_current_location(self, train_id: str,
                                    reference_time: Optional[str] = None) -> dict:
        """
        根据图定时刻表推断列车当前应处位置和状态。
        reference_time: HH:MM 格式，默认当前系统时间。
        """
        train = self._trains.get(train_id)
        if not train:
            return {"error": f"未找到列车 {train_id}"}

        if reference_time is None:
            now = datetime.now()
            reference_time = f"{now.hour:02d}:{now.minute:02d}"

        stops = train.get("schedule", {}).get("stops", [])
        if not stops:
            return {"train_id": train_id, "status": "无时刻表数据"}

        prev_stop = None
        next_stop = None
        current_location = None
        status = "unknown"

        for i, stop in enumerate(stops):
            arr = stop.get("arrival_time", "99:99")
            dep = stop.get("departure_time", "99:99")

            if reference_time < arr:
                # 尚未到达此站
                next_stop = stop
                if i == 0:
                    status = "未发车"
                    current_location = f"{stop.get('station_name', '')}始发站"
                else:
                    status = "区间运行"
                    prev = stops[i - 1]
                    current_location = f"{prev.get('station_name', '')} → {stop.get('station_name', '')}"
                break
            elif arr <= reference_time < dep:
                # 正在本站停靠
                current_location = stop.get("station_name", "")
                status = "站内停靠"
                next_stop = stops[i + 1] if i + 1 < len(stops) else None
                prev_stop = stop
                break
            elif i == len(stops) - 1:
                # 已到达终点
                status = "已到达终点"
                current_location = stop.get("station_name", "")
                prev_stop = stop

        return {
            "train_id": train_id,
            "reference_time": reference_time,
            "status": status,
            "current_location": current_location,
            "prev_stop": {"station": prev_stop.get("station_name", ""), "time": prev_stop.get("departure_time", "")} if prev_stop else None,
            "next_stop": {"station": next_stop.get("station_name", ""), "time": next_stop.get("arrival_time", "")} if next_stop else None,
        }

    def find_delayed_trains(self, delay_info: dict) -> List[dict]:
        """
        基于延误信息，找出所有受影响的列车。
        delay_info: {"station_code": "SJP", "delay_minutes": 15, "reference_time": "14:00"}

        返回：受影响列车列表，每列车包含预计延误和受影响的后续车站。
        """
        station_code = delay_info.get("station_code", "")
        delay_minutes = delay_info.get("delay_minutes", 0)
        ref_time = delay_info.get("reference_time", "")

        if not station_code or delay_minutes <= 0:
            return []

        station_idx = self._station_order.index(station_code) if station_code in self._station_order else -1
        if station_idx < 0:
            return []

        affected = []
        downstream_stations = self._station_order[station_idx:]

        for tid, train in self._trains.items():
            stops = train.get("schedule", {}).get("stops", [])
            train_affected = False
            first_affected_stop = None

            for stop in stops:
                sc = stop.get("station_code", "")
                if sc not in downstream_stations:
                    continue

                arr = stop.get("arrival_time", "")
                if ref_time and arr and arr >= ref_time:
                    if not train_affected:
                        train_affected = True
                        first_affected_stop = stop
                    break

            if train_affected and first_affected_stop:
                affected.append({
                    "train_id": tid,
                    "first_affected_station": first_affected_stop.get("station_name", ""),
                    "first_affected_time": first_affected_stop.get("arrival_time", ""),
                    "estimated_delay_minutes": delay_minutes,
                })

        # 按受影响时间排序
        affected.sort(key=lambda x: x.get("first_affected_time", "99:99"))
        return affected

    def get_line_overview(self) -> dict:
        """获取全线网络概览"""
        total_trains = len(self._trains)
        station_density = {}
        for sc in self._station_order:
            station_info = self._stations.get(sc, {})
            count = 0
            for tid, train in self._trains.items():
                stops = train.get("schedule", {}).get("stops", [])
                if any(s.get("station_code") == sc for s in stops):
                    count += 1
            station_density[sc] = {
                "name": station_info.get("station_name", sc),
                "train_count": count,
                "track_count": station_info.get("track_count", 0),
                "load_ratio": round(count / max(station_info.get("track_count", 1), 1), 1),
            }

        # 找出密度最高和最低的车站
        densest = max(station_density.items(), key=lambda x: x[1]["load_ratio"]) if station_density else (None, {})
        sparsest = min(station_density.items(), key=lambda x: x[1]["load_ratio"]) if station_density else (None, {})

        now = datetime.now()
        hour = now.hour
        if 0 <= hour < 6:
            period, period_note = "天窗期", "线路维护时段，列车极少运行"
        elif 6 <= hour < 7:
            period, period_note = "早高峰前", "首班车集中发车时段"
        elif 7 <= hour < 10:
            period, period_note = "早高峰", "高密度运营，设备满负荷"
        elif 10 <= hour < 14:
            period, period_note = "日间运营", "正常运营，偶有晚点传播"
        elif 14 <= hour < 17:
            period, period_note = "下午高峰", "逐步加密，注意追踪间隔"
        elif 17 <= hour < 20:
            period, period_note = "晚高峰", "高密度运营，晚点易传播"
        elif 20 <= hour < 24:
            period, period_note = "晚间运营", "密度下降，晚点较易恢复"
        else:
            period, period_note = "未知", ""

        return {
            "total_trains": total_trains,
            "total_stations": len(self._station_order),
            "corridor": f"{self._station_order[0] if self._station_order else '?'} → {self._station_order[-1] if self._station_order else '?'}",
            "period": period,
            "period_note": period_note,
            "densest_station": densest[1] if densest[0] else {},
            "sparsest_station": sparsest[1] if sparsest[0] else {},
            "station_density": station_density,
        }

    def assess_network_impact(self, accident_location: str,
                               delay_minutes: int,
                               affected_train_ids: Optional[List[str]] = None) -> dict:
        """
        综合评估事故对路网的影响。
        返回：影响范围、受影响列车、传播预估、建议关注点。
        """
        overview = self.get_line_overview()
        delayed = self.find_delayed_trains({
            "station_code": accident_location,
            "delay_minutes": delay_minutes,
            "reference_time": f"{datetime.now().hour:02d}:{datetime.now().minute:02d}",
        })

        # 按延误等级分桶
        immediate = [d for d in delayed if d.get("estimated_delay_minutes", 0) >= delay_minutes * 0.8]
        cascading = [d for d in delayed if d not in immediate]

        # 评估传播范围
        station_idx = self._station_order.index(accident_location) if accident_location in self._station_order else 0
        downstream_count = len(self._station_order) - station_idx - 1

        # 影响等级（阈值来自统一配置）
        crit = DispatchEnvConfig.get("severity_thresholds.critical", {"delay_minutes":60,"train_count":30})
        high = DispatchEnvConfig.get("severity_thresholds.high", {"delay_minutes":30,"train_count":15})
        med  = DispatchEnvConfig.get("severity_thresholds.medium", {"delay_minutes":15,"train_count":5})
        if delay_minutes >= crit["delay_minutes"] or len(delayed) >= crit["train_count"]:
            severity = "critical"
            severity_label = "严重"
        elif delay_minutes >= high["delay_minutes"] or len(delayed) >= high["train_count"]:
            severity = "high"
            severity_label = "较高"
        elif delay_minutes >= med["delay_minutes"] or len(delayed) >= med["train_count"]:
            severity = "medium"
            severity_label = "中等"
        else:
            severity = "low"
            severity_label = "较低"

        return {
            "accident_location": accident_location,
            "delay_minutes": delay_minutes,
            "downstream_stations": downstream_count,
            "severity": severity,
            "severity_label": severity_label,
            "directly_affected_count": len(immediate),
            "cascading_affected_count": len(cascading),
            "total_affected_trains": len(delayed),
            "affected_train_ids": [d["train_id"] for d in delayed[:30]],
            "affected_trains_detail": delayed[:20],
            "line_overview": {
                "period": overview["period"],
                "period_note": overview["period_note"],
                "densest_station": overview.get("densest_station", {}).get("name", ""),
            },
            "recommendations": self._generate_recommendations(
                severity, delay_minutes, len(delayed), affected_train_ids or []
            ),
        }

    def _generate_recommendations(self, severity: str, delay_minutes: int,
                                   affected_count: int, train_ids: List[str]) -> List[str]:
        """根据影响评估生成调度建议"""
        recs = []
        if severity in ("critical", "high"):
            recs.append(f"⚠️ 事故影响严重（{delay_minutes}分钟/{affected_count}列车），建议立即启动应急响应")
            recs.append("优先保障追踪间隔≥180秒，必要时组织列车待避")
        if affected_count >= 10:
            recs.append(f"📊 波及范围广（≥{affected_count}列），建议使用Hierarchical分层求解器")
        elif affected_count >= 3:
            recs.append("📊 中等影响范围，推荐MIP求解器求全局最优")
        else:
            recs.append("📊 影响范围较小，FCFS快速求解即可")
        if severity != "low":
            recs.append("📋 建议准备事故信息告知草稿，供受影响车站值班员人工复核")
        recs.append("🔍 后续需持续监控延误传播，关注下游车站接发能力")
        return recs


# ── 全局单例 ──────────────────────────────────────────────────

_network_state: Optional[NetworkStateProvider] = None


def get_network_state() -> NetworkStateProvider:
    """获取全局路网感知器实例（懒加载）"""
    global _network_state
    if _network_state is None:
        _network_state = NetworkStateProvider()
        _network_state.load()
    return _network_state
