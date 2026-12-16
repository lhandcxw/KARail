# -*- coding: utf-8 -*-
"""事故态势启发式引擎（第二十四迭代自 adapters/skills.py 拆出，行为零变）

AssessImpactSkill：基于运行图静态时间耦合分析，不调用求解器。"""
import time

from config import DispatchEnvConfig

from .contracts import DispatchSkillOutput, BaseDispatchSkill


# ============================================
# L2 Agent 工具类（迁入 SkillRegistry，统一工具层）
# ============================================

class AssessImpactSkill(BaseDispatchSkill):
    """
    事故态势感知技能（专家级重构版）

    基于高铁调度真实约束设计：
    1. 时间耦合分析：按0-30/30-90/90-180分钟窗口分层，区分不同时间到达的列车
    2. 运行图耦合模型：基于前后车图定间隔与最小追踪间隔的差值估算传播
    3. 列车等级加权：G/D/C等级不同权重
    4. 天窗期判断：距天窗开始时间，替代简单的高峰判断
    """
    name = "assess_impact"

    # 高铁最小追踪间隔（分钟）——从配置文件读取，支持不重启调整
    @property
    def MIN_HEADWAY_MINUTES(self):
        return DispatchEnvConfig.get("impact_assessment.min_headway_minutes", 3)

    # 列车等级权重——从配置文件读取
    @property
    def TRAIN_LEVEL_WEIGHTS(self):
        return DispatchEnvConfig.get("impact_assessment.train_level_weights", {"G": 3.0, "D": 2.0, "C": 1.5, "其他": 1.0})

    # 紧急度判定阈值——从配置文件读取（impact_assessment.urgency_thresholds 段为真相源；
    # 类字面量镜像已接入，行为不变；防 YAML 漂移锁见 itest_config_alignment）
    @property
    def URGENCY_THRESHOLDS(self):
        return DispatchEnvConfig.get("impact_assessment.urgency_thresholds", {
            "low_max_weighted_score": 5,
            "low_max_delay": 15,
            "low_max_immediate_count": 2,
            "medium_max_weighted_score": 15,
            "medium_max_delay": 30,
            "medium_max_immediate_count": 5,
            "high_max_weighted_score": 30,
            "high_max_delay": 45,
            "critical_min_delay": 45,
            "immediate_g_count_upgrade": 3,
            "immediate_count_upgrade": 8,
            "window_proximity_minutes": 120
        })

    def execute(self, train_ids, station_codes, delay_injection, optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        from datetime import datetime

        accident_card = kwargs.get("accident_card")
        if not accident_card:
            return self._missing_accident_card()

        user_mentioned = set(getattr(accident_card, 'affected_train_ids', None) or [])
        location = getattr(accident_card, 'location_code', None) or ""
        delay = getattr(accident_card, 'expected_duration', None)
        if not delay:
            raise ValueError("缺少延误时间信息，请补充预计延误时长（分钟）")
        network_snapshot = kwargs.get("network_snapshot")

        # 确定事故时间（优先使用start_time，否则当前时间）
        accident_time = self._get_accident_time(accident_card)

        search_scope = self.trains
        if network_snapshot and hasattr(network_snapshot, 'candidate_train_ids'):
            candidate_ids = set(network_snapshot.candidate_train_ids)
            search_scope = [
                t for t in self.trains
                if (hasattr(t, 'train_id') and t.train_id in candidate_ids)
                or (isinstance(t, dict) and t.get('train_id') in candidate_ids)
            ]

        # ========== 1. 识别经过事故位置的列车（基于运行图） ==========
        trains_at_location = []        # 所有时刻表包含事故位置的列车对象
        initially_delayed = []         # 用户明确注入延误的列车ID
        nearby_not_mentioned = []      # 会经过事故位置但用户未提到的列车ID

        if location and search_scope:
            for train in search_scope:
                train_id = getattr(train, 'train_id', None) if hasattr(train, 'train_id') else train.get('train_id')
                if not train_id:
                    continue
                passes_location = False
                schedule = getattr(train, 'schedule', None) if hasattr(train, 'schedule') else train.get('schedule')
                if schedule:
                    stops = getattr(schedule, 'stops', None) if hasattr(schedule, 'stops') else schedule.get('stops')
                    if stops:
                        for stop in stops:
                            station_code_val = getattr(stop, 'station_code', None) if hasattr(stop, 'station_code') else stop.get('station_code')
                            if station_code_val == location:
                                passes_location = True
                                break
                if passes_location:
                    trains_at_location.append(train)
                    if train_id in user_mentioned:
                        initially_delayed.append(train_id)
                    else:
                        nearby_not_mentioned.append(train_id)

        for tid in user_mentioned:
            if tid not in [self._get_train_id(t) for t in trains_at_location]:
                initially_delayed.append(tid)
                # 尝试从全量数据中找到该列车
                for t in (self.trains or []):
                    if self._get_train_id(t) == tid:
                        trains_at_location.append(t)
                        break

        initially_delayed_set = set(initially_delayed)
        exposed_count = len(trains_at_location)

        # ========== 2. 时间耦合分析（替代简单统计） ==========
        time_coupling = self._analyze_time_coupling(
            trains_at_location, location, accident_time
        )

        # ========== 3. 基于运行图的传播估算（替代经验公式） ==========
        propagation_count, propagation_detail = self._estimate_propagation_by_schedule(
            initially_delayed_set, trains_at_location, location, delay
        )

        # ========== 4. 加权影响分（考虑列车等级） ==========
        weighted_score = self._calculate_weighted_impact(
            initially_delayed, time_coupling, delay
        )

        # ========== 5. 距天窗时间 ==========
        minutes_to_window = self._minutes_to_window_period(accident_time)

        # ========== 6. 综合urgency计算 ==========
        urgency = self._calculate_urgency(
            weighted_score, delay, time_coupling, minutes_to_window
        )

        # ========== 7. 构建详细结果 ==========
        trains_at_location_ids = [self._get_train_id(t) for t in trains_at_location]
        trains_at_location_detail = []
        for tc in time_coupling.get("immediate", [])[:15]:
            trains_at_location_detail.append({
                "train_id": tc["train_id"],
                "train_level": tc["train_level"],
                "initially_delayed": tc["train_id"] in initially_delayed_set,
                "arrival_time": tc.get("arrival_time", ""),
                "time_diff_minutes": tc["time_diff_minutes"]
            })

        result = {
            "success": True,
            # --- 时间耦合分析（核心改进） ---
            "time_coupling": {
                "immediate": [
                    {"train_id": t["train_id"], "train_level": t["train_level"],
                     "arrival_time": t.get("arrival_time", ""),
                     "time_diff_minutes": t["time_diff_minutes"]}
                    for t in time_coupling["immediate"]
                ],
                "short_term": [
                    {"train_id": t["train_id"], "train_level": t["train_level"],
                     "arrival_time": t.get("arrival_time", ""),
                     "time_diff_minutes": t["time_diff_minutes"]}
                    for t in time_coupling["short_term"]
                ],
                "medium_term": [
                    {"train_id": t["train_id"], "train_level": t["train_level"],
                     "arrival_time": t.get("arrival_time", ""),
                     "time_diff_minutes": t["time_diff_minutes"]}
                    for t in time_coupling["medium_term"]
                ],
            },
            "immediate_trains_count": len(time_coupling["immediate"]),
            "short_term_trains_count": len(time_coupling["short_term"]),
            "medium_term_trains_count": len(time_coupling["medium_term"]),
            # --- 传播估算（基于运行图耦合） ---
            "estimated_propagation": propagation_count,
            "propagation_detail": propagation_detail[:10],
            "total_potentially_affected": exposed_count + propagation_count,
            # --- 加权影响 ---
            "weighted_impact_score": round(weighted_score, 2),
            # --- 基础信息 ---
            "initially_delayed_trains": len(initially_delayed),
            "initially_delayed_ids": list(initially_delayed)[:10],
            "trains_at_location": exposed_count,
            "trains_at_location_ids": trains_at_location_ids[:10],
            "nearby_not_mentioned": len(nearby_not_mentioned),
            "nearby_not_mentioned_ids": nearby_not_mentioned[:10],
            "base_delay_minutes": delay,
            "accident_time": accident_time.strftime("%H:%M") if hasattr(accident_time, 'strftime') else str(accident_time),
            "minutes_to_window": minutes_to_window,
            "urgency_reference": urgency,
            "affected_trains_detail": trains_at_location_detail,
            "scene_category": getattr(accident_card, 'scene_category', ''),
            "location_type": getattr(accident_card, 'location_type', ''),
            "is_complete": getattr(accident_card, 'is_complete', True),
            "methodology_note": (
                f"基于运行图时间耦合分析：事故时间{accident_time.strftime('%H:%M') if hasattr(accident_time, 'strftime') else str(accident_time)}，"
                f"{exposed_count}列会经过{location}，"
                f"其中{len(time_coupling['immediate'])}列在30分钟内到达（immediate），"
                f"{len(time_coupling['short_term'])}列在30-90分钟内到达（short_term）。"
                f"基于追踪间隔分析，估算{propagation_count}列后续列车可能受传播影响。"
                f"加权影响分={round(weighted_score, 2)}，距天窗{minutes_to_window}分钟。"
            )
        }

        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=result,
            computation_time=time.time() - start_time, success=True,
            message=f"态势感知完成，紧急度: {urgency}", skill_name=self.name
        )

    # ---------- 辅助方法 ----------

    def _get_train_id(self, train):
        return getattr(train, 'train_id', None) if hasattr(train, 'train_id') else train.get('train_id')

    def _get_accident_time(self, accident_card):
        """从accident_card提取事故时间，默认为当前时间"""
        from datetime import datetime
        start_time = getattr(accident_card, 'start_time', None)
        if start_time:
            if hasattr(start_time, 'hour'):
                return start_time
            if isinstance(start_time, str):
                try:
                    return datetime.strptime(start_time.replace('Z', '+00:00').split('+')[0].split('T')[1][:5], "%H:%M")
                except Exception:
                    try:
                        return datetime.strptime(start_time, "%H:%M")
                    except Exception:
                        pass
        return datetime.now()

    def _parse_time_str(self, time_str):
        """解析时间字符串 HH:MM 为分钟数（从0点开始）"""
        if not time_str or not isinstance(time_str, str):
            return None
        try:
            parts = time_str.split(':')
            return int(parts[0]) * 60 + int(parts[1])
        except Exception:
            return None

    def _time_diff_minutes(self, time_a, time_b):
        """计算两个时间的差值（分钟），time_a - time_b"""
        def _to_minutes(t):
            if isinstance(t, str):
                return self._parse_time_str(t)
            if hasattr(t, 'hour'):
                return t.hour * 60 + t.minute
            return None

        min_a = _to_minutes(time_a)
        min_b = _to_minutes(time_b)
        if min_a is None or min_b is None:
            return None
        diff = min_a - min_b
        # 处理跨天（如23:50到00:10）
        if diff < -720:
            diff += 1440
        elif diff > 720:
            diff -= 1440
        return diff

    def _get_train_level(self, train_id):
        """从列车号提取等级：G/D/C/其他"""
        if train_id and isinstance(train_id, str):
            first_char = train_id[0].upper()
            if first_char in self.TRAIN_LEVEL_WEIGHTS:
                return first_char
        return "其他"

    def _get_arrival_time_at_location(self, train, location):
        """获取列车在指定位置的到达时间"""
        schedule = getattr(train, 'schedule', None) if hasattr(train, 'schedule') else train.get('schedule')
        if not schedule:
            return None
        stops = getattr(schedule, 'stops', None) if hasattr(schedule, 'stops') else schedule.get('stops')
        if not stops:
            return None
        for stop in stops:
            code = getattr(stop, 'station_code', None) if hasattr(stop, 'station_code') else stop.get('station_code')
            if code == location:
                return getattr(stop, 'arrival_time', None) if hasattr(stop, 'arrival_time') else stop.get('arrival_time')
        return None

    def _get_departure_time_at_location(self, train, location):
        """获取列车在指定位置的出发时间"""
        schedule = getattr(train, 'schedule', None) if hasattr(train, 'schedule') else train.get('schedule')
        if not schedule:
            return None
        stops = getattr(schedule, 'stops', None) if hasattr(schedule, 'stops') else schedule.get('stops')
        if not stops:
            return None
        for stop in stops:
            code = getattr(stop, 'station_code', None) if hasattr(stop, 'station_code') else stop.get('station_code')
            if code == location:
                return getattr(stop, 'departure_time', None) if hasattr(stop, 'departure_time') else stop.get('departure_time')
        return None

    def _analyze_time_coupling(self, trains, location, accident_time):
        """
        时间耦合分析：按时间窗口分层
        关键：不是统计"哪些列车会经过"，而是"哪些列车会在事故发生后多长时间到达"
        """
        result = {"immediate": [], "short_term": [], "medium_term": [], "long_term": []}
        if not location:
            return result

        for train in trains:
            train_id = self._get_train_id(train)
            arrival_time = self._get_arrival_time_at_location(train, location)
            if not arrival_time:
                continue

            diff = self._time_diff_minutes(arrival_time, accident_time)
            if diff is None:
                continue

            # 只关心事故之后的列车（diff >= 0）
            if diff < 0:
                continue

            train_info = {
                "train_id": train_id,
                "train_level": self._get_train_level(train_id),
                "arrival_time": arrival_time,
                "time_diff_minutes": diff
            }

            if diff <= 30:
                result["immediate"].append(train_info)
            elif diff <= 90:
                result["short_term"].append(train_info)
            elif diff <= 180:
                result["medium_term"].append(train_info)
            else:
                result["long_term"].append(train_info)

        # 每个窗口内按到达时间排序
        for key in result:
            result[key].sort(key=lambda x: x["time_diff_minutes"])

        return result

    def _estimate_propagation_by_schedule(self, initially_delayed_set, trains, location, delay_minutes):
        """
        基于运行图前后车关系估算传播
        核心逻辑：对于每列initially_delayed列车，找到后续同方向列车，
        计算图定间隔 vs 最小追踪间隔，判断延误是否会导致后续列车受影响
        """
        if not location or not trains:
            return 0, []

        # 收集所有经过location的列车，按出发时间排序
        trains_with_dep = []
        for train in trains:
            dep_time = self._get_departure_time_at_location(train, location)
            if dep_time:
                trains_with_dep.append((train, dep_time))

        if not trains_with_dep:
            return 0, []

        trains_with_dep.sort(key=lambda x: self._parse_time_str(x[1]) or 0)

        propagation_count = 0
        propagation_detail = []
        affected_ids = set()

        for i, (train, dep_time) in enumerate(trains_with_dep):
            train_id = self._get_train_id(train)
            if train_id not in initially_delayed_set:
                continue

            # 找到该列车后的所有列车（按时间顺序）
            current_dep_min = self._parse_time_str(dep_time) or 0
            accumulated_delay = delay_minutes

            for j in range(i + 1, len(trains_with_dep)):
                next_train, next_dep = trains_with_dep[j]
                next_train_id = self._get_train_id(next_train)
                next_dep_min = self._parse_time_str(next_dep) or 0

                scheduled_gap = next_dep_min - current_dep_min
                if scheduled_gap < 0:
                    scheduled_gap += 1440  # 跨天

                # 核心判断：如果 accumulated_delay > scheduled_gap - MIN_HEADWAY，则后续列车受影响
                buffer = scheduled_gap - self.MIN_HEADWAY_MINUTES
                if buffer < 0:
                    buffer = 0

                if accumulated_delay > buffer:
                    if next_train_id not in affected_ids and next_train_id not in initially_delayed_set:
                        propagation_count += 1
                        affected_ids.add(next_train_id)
                        propagation_detail.append({
                            "source_train": train_id,
                            "affected_train": next_train_id,
                            "scheduled_gap_minutes": scheduled_gap,
                            "accumulated_delay_minutes": accumulated_delay,
                            "buffer_minutes": buffer,
                            "will_be_affected": True
                        })
                    # 连锁反应：后续列车继续传播（简化：假设传播到下一列车时delay减半）
                    accumulated_delay = max(0, accumulated_delay - scheduled_gap)
                    current_dep_min = next_dep_min
                else:
                    # 后续列车不受影响，传播终止
                    break

        return propagation_count, propagation_detail

    def _calculate_weighted_impact(self, initially_delayed, time_coupling, delay_minutes):
        """
        加权影响分：考虑列车等级和延误时长
        """
        score = 0.0

        # 初始延误列车的权重
        for tid in initially_delayed:
            level = self._get_train_level(tid)
            score += self.TRAIN_LEVEL_WEIGHTS.get(level, 1.0)

        # immediate窗口内的高优先级列车额外加分
        for t in time_coupling.get("immediate", []):
            if t["train_level"] == "G":
                score += 0.5

        # 延误时长因子
        if delay_minutes > 60:
            score *= 2.0
        elif delay_minutes > 30:
            score *= 1.5
        elif delay_minutes > 15:
            score *= 1.2

        return score

    def _minutes_to_window_period(self, accident_time):
        """计算距天窗期（0:00-6:00）还有多少分钟"""
        from datetime import datetime
        if hasattr(accident_time, 'hour'):
            hour = accident_time.hour
            minute = accident_time.minute
        else:
            now = datetime.now()
            hour = now.hour
            minute = now.minute

        current_min = hour * 60 + minute
        window_start = 0  # 00:00
        window_end = 6 * 60  # 06:00

        if current_min >= window_end:
            # 距明天天窗
            return (24 * 60 - current_min) + window_start
        elif current_min < window_start:
            return window_start - current_min
        else:
            # 当前在天窗期内
            return 0

    def _calculate_urgency(self, weighted_score, delay_minutes, time_coupling, minutes_to_window):
        """
        综合urgency计算
        考虑：加权影响分、延误时长、immediate窗口列车数、高优先级列车数、距天窗时间
        阈值来自 impact_assessment.urgency_thresholds 配置（默认值=原代码字面量）
        """
        u = self.URGENCY_THRESHOLDS
        immediate = time_coupling.get("immediate", [])
        short_term = time_coupling.get("short_term", [])

        immediate_count = len(immediate)
        immediate_g_count = sum(1 for t in immediate if t.get("train_level") == "G")

        # 基础urgency（基于加权影响分和延误）
        if (weighted_score <= u["low_max_weighted_score"]
                and delay_minutes <= u["low_max_delay"]
                and immediate_count <= u["low_max_immediate_count"]):
            urgency = "low"
        elif (weighted_score <= u["medium_max_weighted_score"]
                and delay_minutes <= u["medium_max_delay"]
                and immediate_count <= u["medium_max_immediate_count"]):
            urgency = "medium"
        elif weighted_score <= u["high_max_weighted_score"] or delay_minutes <= u["high_max_delay"]:
            urgency = "high"
        else:
            urgency = "critical"

        # 升级条件
        if immediate_g_count >= u["immediate_g_count_upgrade"] and urgency in ("low", "medium"):
            urgency = "high"
        if immediate_count >= u["immediate_count_upgrade"] and urgency == "medium":
            urgency = "high"
        if delay_minutes >= u["critical_min_delay"] and urgency == "high":
            urgency = "critical"

        # 天窗临近降级/升级
        if minutes_to_window is not None and minutes_to_window < u["window_proximity_minutes"]:
            # 距天窗不足2小时：如果urgency是high/critical，保持；否则升级
            if urgency in ("low", "medium"):
                urgency = "high"

        return urgency


