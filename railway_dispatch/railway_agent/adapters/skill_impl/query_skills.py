# -*- coding: utf-8 -*-
"""查询与静态分析技能（第二十四迭代自 adapters/skills.py 拆出，行为零变）

GetTrainStatusSkill / QueryTimetableSkill / QuickLineOverviewSkill /
CheckImpactCascadeSkill / NetworkStatusSkill。只读现存状态，不跑求解器。"""
from typing import Dict, List, Any
import time

from .contracts import DispatchSkillOutput, BaseDispatchSkill, logger


def resolve_station_code(value, stations):
    """只解析数据中唯一匹配的站码、站名或站名加“站”；不猜测未知站码。"""
    if not isinstance(value, str):
        return value
    token = value.strip()
    matches = {
        station.station_code for station in (stations or [])
        if token in (station.station_code, station.station_name, station.station_name + '站')
    }
    return next(iter(matches)) if len(matches) == 1 else token


class GetTrainStatusSkill(BaseDispatchSkill):
    """列车状态查询技能"""

    name = "get_train_status"

    def execute(
        self,
        train_ids: List[str],
        station_codes: List[str],
        delay_injection: Dict[str, Any],
        optimization_objective: str = "min_total_delay",
        **kwargs
    ) -> DispatchSkillOutput:
        start_time = time.time()
        train_id = kwargs.get("train_id", train_ids[0] if train_ids else None)

        if not train_id:
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={},
                computation_time=0.0, success=False,
                message="请提供列车ID", skill_name=self.name
            )

        train_info = None
        if self.trains:
            for t in self.trains:
                if hasattr(t, 'train_id') and t.train_id == train_id:
                    train_info = {
                        "train_id": t.train_id,
                        "train_type": getattr(t, 'train_type', '未知'),
                        "train_id_mapped": getattr(t, 'train_id_mapped', '')
                    }
                    if hasattr(t, 'schedule') and hasattr(t.schedule, 'stops'):
                        stops = t.schedule.stops
                        if isinstance(stops, (list, tuple)):
                            train_info["total_stops"] = len(stops)
                            # 返回全部站点，同时提供前3站摘要供快速预览
                            all_stops = [
                                {
                                    "station_code": s.station_code,
                                    "station_name": s.station_name,
                                    "arrival_time": s.arrival_time,
                                    "departure_time": s.departure_time,
                                    "is_stopped": s.is_stopped
                                }
                                for s in stops
                            ]
                            train_info["stops"] = all_stops
                            train_info["stops_preview"] = all_stops[:3]
                    break

        computation_time = time.time() - start_time
        if not train_info:
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={},
                computation_time=computation_time, success=False,
                message=f"未找到列车 {train_id}", skill_name=self.name
            )

        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=train_info,
            computation_time=computation_time, success=True,
            message=f"列车 {train_id} 状态查询完成", skill_name=self.name
        )


class QueryTimetableSkill(BaseDispatchSkill):
    """时刻表查询技能"""

    name = "query_timetable"

    def execute(
        self,
        train_ids: List[str],
        station_codes: List[str],
        delay_injection: Dict[str, Any],
        optimization_objective: str = "min_total_delay",
        **kwargs
    ) -> DispatchSkillOutput:
        start_time = time.time()
        train_id = kwargs.get("train_id")
        station_code = kwargs.get("station_code")

        station_code = resolve_station_code(station_code, self.stations)

        results = {"query_type": None, "timetable_type": kwargs.get("timetable_type", "plan"), "trains": []}

        if train_id and self.trains:
            results["query_type"] = "train"
            results["train_id"] = train_id
            for train in self.trains:
                if hasattr(train, 'train_id') and train.train_id == train_id:
                    results["train_type"] = getattr(train, 'train_type', '未知')
                    if hasattr(train, 'schedule') and hasattr(train.schedule, 'stops'):
                        stops_list = train.schedule.stops if isinstance(train.schedule.stops, (list, tuple)) else []
                        results["total_stops"] = len(stops_list)
                        results["stops"] = [
                            {
                                "station_code": s.station_code,
                                "station_name": s.station_name,
                                "arrival_time": s.arrival_time,
                                "departure_time": s.departure_time,
                                "is_stopped": s.is_stopped,
                                "stop_duration_seconds": s.stop_duration
                            }
                            for s in stops_list
                        ]
                    break

        elif station_code and self.trains:
            results["query_type"] = "station"
            results["station_code"] = station_code
            station_name = station_code
            if self.stations:
                for s in self.stations:
                    if hasattr(s, 'station_code') and s.station_code == station_code:
                        station_name = s.station_name
                        break
            results["station_name"] = station_name

            trains_at_station = []
            for train in self.trains:
                if hasattr(train, 'schedule') and hasattr(train.schedule, 'stops'):
                    stops = train.schedule.stops
                    if isinstance(stops, (list, tuple)):
                        for stop in train.schedule.stops:
                            if stop.station_code == station_code:
                                trains_at_station.append({
                                    "train_id": train.train_id,
                                    "arrival_time": stop.arrival_time,
                                    "departure_time": stop.departure_time,
                                    "is_stopped": stop.is_stopped
                                })
                                break
            results["trains"] = trains_at_station[:20]
            results["total_trains"] = len(trains_at_station)

        computation_time = time.time() - start_time

        if train_id and not results.get("stops"):
            return DispatchSkillOutput({}, {}, computation_time, False,
                                       f"未找到列车 {train_id} 的时刻表", self.name)
        if station_code and results.get("query_type") == "station" and not results.get("total_trains"):
            return DispatchSkillOutput({}, {}, computation_time, False,
                                       f"未找到车站 {station_code} 的时刻表", self.name)
        if train_id:
            message = f"列车 {train_id} 时刻表查询完成"
        elif station_code:
            message = f"车站 {station_code} 时刻表查询完成"
        else:
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={},
                computation_time=computation_time, success=False,
                message="请提供列车ID或车站编码", skill_name=self.name
            )

        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=results,
            computation_time=computation_time, success=True,
            message=message, skill_name=self.name
        )


class QuickLineOverviewSkill(BaseDispatchSkill):
    """线路快速概览技能"""
    name = "quick_line_overview"

    def execute(self, train_ids, station_codes, delay_injection, optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        from datetime import datetime

        total = len(self.trains) if self.trains else 0
        station_counts = {}
        for t in self.trains:
            if hasattr(t, 'schedule') and t.schedule and hasattr(t.schedule, 'stops'):
                for s in t.schedule.stops:
                    code = getattr(s, 'station_code', None)
                    if code:
                        station_counts[code] = station_counts.get(code, 0) + 1

        densest = max(station_counts.items(), key=lambda x: x[1]) if station_counts else ("", 0)
        hour = datetime.now().hour
        if 0 <= hour < 6:
            period, period_note = "天窗期", "列车稀疏，适合维修作业"
        elif 6 <= hour < 9:
            period, period_note = "早高峰前", "密度逐步增加"
        elif 9 <= hour < 14:
            period, period_note = "日间运营", "密度较高"
        elif 14 <= hour < 18:
            period, period_note = "下午高峰", "全天密度最高"
        elif 18 <= hour < 22:
            period, period_note = "晚间运营", "密度逐步下降"
        else:
            period, period_note = "深夜", "即将进入天窗期"

        result = {
            "success": True,
            "total_trains": total,
            "period": period,
            "period_note": period_note,
            "densest_station_code": densest[0],
            "densest_station_trains": densest[1],
            "station_count": len(station_counts),
            "summary": f"当前{period}，全线共{total}列运行图，{densest[0]}站密度最高({densest[1]}列停靠)"
        }
        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=result,
            computation_time=time.time() - start_time, success=True,
            message="线路概览完成", skill_name=self.name
        )


class CheckImpactCascadeSkill(BaseDispatchSkill):
    """延误传播快速检查技能"""
    name = "check_impact_cascade"

    def execute(self, train_ids, station_codes, delay_injection, optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        from datetime import datetime

        train_id = kwargs.get("train_id", "")
        station_code = kwargs.get("station_code", "")
        delay_mins = kwargs.get("delay_minutes", 0)

        if not train_id or not station_code:
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={"success": False, "error": "缺少train_id或station_code参数"},
                computation_time=0.0, success=False,
                message="缺少参数", skill_name=self.name
            )

        affected_stations = []
        for t in self.trains:
            if getattr(t, 'train_id', None) == train_id:
                found = False
                schedule = getattr(t, 'schedule', None)
                stops = getattr(schedule, 'stops', []) if schedule else []
                for s in stops:
                    code = getattr(s, 'station_code', None)
                    if found and code:
                        affected_stations.append(code)
                    if code == station_code:
                        found = True
                        affected_stations.append(code)
                break

        if not affected_stations:
            return DispatchSkillOutput({}, {}, time.time() - start_time, False,
                                       "列车不存在或不经过指定车站", self.name)
        impacted = []
        for t in self.trains:
            tid = getattr(t, 'train_id', None)
            if not tid or tid == train_id:
                continue
            schedule = getattr(t, 'schedule', None)
            stops = getattr(schedule, 'stops', []) if schedule else []
            for s in stops:
                code = getattr(s, 'station_code', None)
                if code in affected_stations:
                    impacted.append({"train_id": tid, "station": code})
                    break

        density_factor = 1.5 if 9 <= datetime.now().hour <= 18 else 1.0
        estimated_propagation = int((delay_mins / 10) * (len(impacted) / 5) * density_factor)
        estimated_propagation = min(estimated_propagation, len(impacted) * 2)
        estimated_propagation = max(0, estimated_propagation)

        result = {
            "success": True,
            "source_train": train_id,
            "source_station": station_code,
            "delay_minutes": delay_mins,
            "downstream_stations": len(affected_stations),
            "downstream_station_ids": affected_stations[:10],
            "potentially_impacted_trains": len(impacted),
            "impacted_trains_sample": [i["train_id"] for i in impacted[:15]],
            "estimated_propagation": estimated_propagation,
            "note": (
                f"静态分析：基于运行图前后顺序。"
                f"{train_id}在{station_code}及之后共经{len(affected_stations)}站，"
                f"这些站上有{len(impacted)}列其他列车可能受传播影响。"
            )
        }
        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=result,
            computation_time=time.time() - start_time, success=True,
            message="传播检查完成", skill_name=self.name
        )


class NetworkStatusSkill(BaseDispatchSkill):
    """路网感知技能 — 提供实时路网状态查询和态势感知"""
    name = "network_status"

    def execute(self, train_ids=None, station_codes=None, delay_injection=None,
                optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        try:
            from railway_agent.network_state import get_network_state
            ns = kwargs.get('network_state') or get_network_state()
            if not ns.is_loaded:
                return DispatchSkillOutput(
                    optimized_schedule={}, delay_statistics={},
                    computation_time=0.0, success=False,
                    message="路网感知数据未加载", skill_name=self.name
                )

            query_type = kwargs.get("query_type", "overview")
            sc = kwargs.get("station_code") or (station_codes[0] if station_codes else None)
            sc = resolve_station_code(sc, self.stations)
            tid = kwargs.get("train_id") or (train_ids[0] if train_ids else None)
            if query_type not in {"overview", "station", "train", "location", "impact"}:
                raise ValueError("不支持的路网查询类型")
            if query_type in {"station", "impact"} and not sc:
                raise ValueError("请提供车站编码")
            if query_type in {"train", "location"} and not tid:
                raise ValueError("请提供列车ID")
            if sc and ns.get_station_timetable(sc).get("total_trains", 0) == 0:
                raise ValueError(f"车站 {sc} 不存在或没有项目运行图记录")
            if tid and not ns.get_train_schedule(tid):
                raise ValueError("列车不存在或没有项目运行图记录")
            if query_type == "station":
                data = ns.get_station_timetable(sc)
            elif query_type == "train":
                data = ns.get_train_schedule(tid)
            elif query_type == "location":
                data = ns.get_train_current_location(tid)
            elif query_type == "impact":
                delay_mins = kwargs.get("delay_minutes", 0)
                data = ns.assess_network_impact(sc, delay_mins, [tid] if tid else (train_ids or []))
            else:
                data = ns.get_line_overview()

            return DispatchSkillOutput(
                optimized_schedule={},
                delay_statistics=data,
                computation_time=time.time() - start_time,
                success=True,
                message=f"路网状态查询完成 ({query_type})",
                skill_name=self.name
            )
        except Exception as e:
            logger.error(f"[NetworkStatus] 查询失败: {e}")
            return DispatchSkillOutput(
                optimized_schedule={}, delay_statistics={},
                computation_time=time.time() - start_time, success=False,
                message=f"路网查询失败: {e}", skill_name=self.name
            )


