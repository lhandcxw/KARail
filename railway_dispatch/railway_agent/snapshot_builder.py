# -*- coding: utf-8 -*-
"""按配置的空间、时间及径路条件，将标准请求裁剪为求解快照。"""

from typing import Dict, Any, List, Optional, Set
from datetime import datetime, timedelta
from models.preprocess_models import CanonicalDispatchRequest
from models.workflow_models import NetworkSnapshot
from models.data_loader import get_station_codes, load_trains, load_stations
from config import DispatchEnvConfig
import logging

logger = logging.getLogger(__name__)


class SnapshotBuilder:
    """
    确定性网络快照构建器（专家级实现）
    这是唯一构建 NetworkSnapshot 的入口

    输入：CanonicalDispatchRequest + 可选的时间窗口
    输出：NetworkSnapshot（包含完整列车/车站 Dict 数据）
    """

    # 数据缓存（延迟加载）
    _station_codes = None
    _trains_cache = None
    _stations_cache = None

    @classmethod
    def invalidate_cache(cls):
        """清除所有数据缓存。在数据文件更新后调用以确保数据一致性。"""
        cls._station_codes = None
        cls._trains_cache = None
        cls._stations_cache = None
        logger.info("[SnapshotBuilder] 缓存已失效")

    @classmethod
    def _get_station_codes(cls) -> List[str]:
        """获取车站代码列表（延迟加载）"""
        if cls._station_codes is None:
            cls._station_codes = get_station_codes()
        return cls._station_codes

    @classmethod
    def _get_trains(cls) -> List[Dict[str, Any]]:
        """获取列车数据（带缓存）"""
        if cls._trains_cache is None:
            cls._trains_cache = load_trains()
        return cls._trains_cache

    @classmethod
    def _get_stations(cls) -> List[Dict[str, Any]]:
        """获取车站数据（带缓存）"""
        if cls._stations_cache is None:
            cls._stations_cache = load_stations()
        return cls._stations_cache

    @classmethod
    def build(
        cls,
        canonical_request: CanonicalDispatchRequest,
        time_window: Optional[Dict[str, str]] = None,
        window_size: Optional[int] = None
    ) -> NetworkSnapshot:
        """
        构建网络快照

        Args:
            canonical_request: 标准化调度请求
            time_window: 可选的时间窗口，格式：{"start": "06:00", "end": "24:00"}
            window_size: 观察窗口大小（前后扩展的区间数），None 则自动计算

        Returns:
            NetworkSnapshot: 确定性构建的网络快照
        """
        logger.info("=== SnapshotBuilder 构建快照: request_id=%s",
                    canonical_request.metadata.get("request_id", "未提供"))

        # 从配置读取追踪间隔
        headway_seconds = cls._get_headway_seconds()

        # 动态计算窗口大小（如果未指定）
        if window_size is None:
            window_size = cls._calculate_dynamic_window_size(
                canonical_request.expected_duration_minutes,
                headway_seconds
            )
        logger.info(f"[Snapshot] 空间窗口大小: ±{window_size} 站, 追踪间隔: {headway_seconds}秒")

        # 1. 确定观察走廊
        observation_corridor = cls._determine_observation_corridor(canonical_request, window_size)

        # 2. 提取空间窗口内的车站代码
        observation_window_codes = cls._extract_station_codes_from_corridor(
            observation_corridor,
            window_size
        )
        logger.info(f"[Snapshot] 观察走廊: {observation_corridor}, 窗口车站: {observation_window_codes}")

        # 3. 三维筛选候选列车
        candidate_train_ids = cls._filter_candidate_trains(
            canonical_request,
            observation_window_codes,
            window_size,
            headway_seconds
        )

        # 4. 确定排除列车（事件前已通过事故位置的列车）
        excluded_train_ids = cls._determine_excluded_trains(
            canonical_request,
            candidate_train_ids
        )

        # 从候选集中移除被排除的列车
        if excluded_train_ids:
            original_count = len(candidate_train_ids)
            candidate_train_ids = [tid for tid in candidate_train_ids if tid not in excluded_train_ids]
            logger.info(f"[Snapshot] 时间过滤: 排除 {len(excluded_train_ids)} 列已通过的列车, "
                       f"候选集从 {original_count} → {len(candidate_train_ids)}")

        # 5. 确定时间窗口
        if time_window:
            planning_time_window = time_window
        else:
            planning_time_window = cls._determine_default_time_window(canonical_request)

        # 7. 构建窗口内列车集合（完整 Dict 数据）
        trains_in_window = cls._build_trains_in_window(
            candidate_train_ids,
            observation_window_codes
        )

        # 8. 构建车站信息（完整 Dict 数据）
        stations_info = cls._build_stations_info(observation_window_codes)

        # 9. 构建区间信息
        sections_info = cls._build_sections_info(observation_window_codes)

        # 10. 构建追踪间隔
        headways = cls._build_headways(observation_window_codes, headway_seconds)

        # 11. 构建当前延误信息
        current_delays = cls._build_current_delays(canonical_request, candidate_train_ids)

        # 确定快照时间
        snapshot_time = cls._parse_snapshot_time(canonical_request.event_time)

        network_snapshot = NetworkSnapshot(
            snapshot_time=snapshot_time,
            boundary_context=cls._build_boundary_context(),
            solving_window={
                "observation_corridor": observation_corridor,
                "planning_time_window": planning_time_window,
                "window_size": window_size,
                "headway_seconds": headway_seconds
            },
            candidate_train_ids=candidate_train_ids,
            excluded_train_ids=excluded_train_ids,
            trains=trains_in_window,
            train_count=len(candidate_train_ids),
            stations=stations_info,
            sections=sections_info,
            headways=headways,
            current_delays=current_delays
        )

        logger.info(
            f"=== SnapshotBuilder 完成: corridor={observation_corridor}, "
            f"trains={len(candidate_train_ids)}(排除{len(excluded_train_ids)}), "
            f"stations={len(stations_info)}, window_size={window_size}"
        )

        return network_snapshot

    @classmethod
    def _build_boundary_context(cls):
        from railway_agent.snapshot_scope import build_boundary_context
        return build_boundary_context(cls._get_trains(), cls._get_stations())

    @classmethod
    def build_with_fallback(cls, canonical_request, time_window=None, window_size=None):
        """Return a real snapshot, including an explicit full-model fallback."""
        try:
            snapshot = cls.build(canonical_request, time_window=time_window, window_size=window_size)
            if snapshot is None:
                raise ValueError('局部快照构建返回空结果')
            return snapshot
        except TimeoutError:
            raise
        except Exception as error:
            logger.warning('[Snapshot] 局部快照失败，构建显式全量快照: %s', error)
            return cls.build_full_snapshot(canonical_request, reason=str(error))

    @classmethod
    def build_full_snapshot(cls, canonical_request, *, reason):
        context = cls._build_boundary_context()
        codes = [station['station_code'] for station in context.stations]
        ids = [train['train_id'] for train in context.trains]
        headway = cls._get_headway_seconds()
        return NetworkSnapshot(
            snapshot_time=cls._parse_snapshot_time(canonical_request.event_time),
            boundary_context=context, candidate_train_ids=ids, trains=context.trains,
            train_count=len(ids), stations=context.stations,
            sections=cls._build_sections_info(codes), headways=cls._build_headways(codes, headway),
            current_delays=cls._build_current_delays(canonical_request, ids),
            solving_window={'observation_corridor': f'{codes[0]}-{codes[-1]}',
                            'headway_seconds': headway, 'mode': 'full_snapshot_fallback',
                            'scope_expanded': True,
                            'scope_notice': '局部快照构建失败，调整范围已扩大为完整输入模型的全部列车、站点与时间范围',
                            'fallback_reason': str(reason)[:2000]})

    # ================================================================
    # 核心辅助方法
    # ================================================================

    @classmethod
    def _get_headway_seconds(cls) -> int:
        """从配置读取追踪间隔（秒）"""
        try:
            return DispatchEnvConfig.headway_time()
        except Exception as e:
            default_headway = DispatchEnvConfig.get("constraints.headway_time", 180)
            logger.warning(f"[Snapshot] 读取追踪间隔配置失败: {e}，使用默认值 {default_headway}")
            return default_headway

    @classmethod
    def _calculate_dynamic_window_size(
        cls,
        expected_duration_minutes: Optional[float],
        headway_seconds: Optional[int] = None
    ) -> int:
        """
        动态计算空间窗口大小

        策略：基于延误时长和追踪间隔估算传播链长度
        - propagation_chain = expected_duration_seconds / headway_seconds
        - 例如：600秒延误 / 180秒间隔 ≈ 3.33列传播链
        - 加2站安全缓冲（上游缓冲 + 下游额外缓冲）
        - 限制在 [2, 8] 范围

        真实场景解释：
        - 10分钟延误 (600s): 传播链 ~3-4站，窗口=5-6
        - 30分钟延误 (1800s): 传播链 ~10站，但上限8站
        - 5分钟延误 (300s): 传播链 ~1-2站，窗口=3-4
        """
        if not expected_duration_minutes or expected_duration_minutes <= 0:
            return DispatchEnvConfig.get("snapshot.min_window_size", 2)

        if headway_seconds is None:
            headway_seconds = cls._get_headway_seconds()

        expected_duration_seconds = expected_duration_minutes * 60
        propagation_chain = expected_duration_seconds / headway_seconds
        window_size = int(propagation_chain) + 2

        # 限制在合理范围（从配置读取边界）
        min_window = DispatchEnvConfig.get("snapshot.min_window_size", 2)
        max_window = DispatchEnvConfig.get("snapshot.max_window_size", 8)
        window_size = max(min_window, min(max_window, window_size))

        logger.info(
            f"[Snapshot] 动态窗口: 延误{expected_duration_minutes}分钟, "
            f"传播链≈{propagation_chain:.1f}, 窗口={window_size}"
        )
        return window_size

    @classmethod
    def _determine_observation_corridor(
        cls,
        canonical_request: CanonicalDispatchRequest,
        window_size: int
    ) -> str:
        """
        确定观察走廊

        规则：
        1. 如果有 corridor_hint，优先使用
        2. 如果有 location.station_code，以其为中心构建走廊
        3. 基于 affected_train_ids 的共线段推断
        4. 默认使用全走廊
        """
        # 规则1：优先使用 corridor_hint
        if canonical_request.corridor_hint:
            logger.info(f"[Snapshot] 使用 corridor_hint: {canonical_request.corridor_hint}")
            return canonical_request.corridor_hint

        station_codes = cls._get_station_codes()

        # 规则2：基于事故位置车站确定
        location = canonical_request.location
        if location and location.station_code and location.station_code in station_codes:
            station_code = location.station_code
            loc_idx = station_codes.index(station_code)
            start_idx = max(0, loc_idx - window_size)
            end_idx = min(len(station_codes) - 1, loc_idx + window_size)
            corridor = f"{station_codes[start_idx]}-{station_codes[end_idx]}"
            logger.info(f"[Snapshot] 基于车站 {station_code} 确定走廊: {corridor}")
            return corridor

        # 规则3：基于 affected_train_ids 推断共线段
        if canonical_request.affected_train_ids:
            corridor = cls._infer_corridor_from_trains(
                canonical_request.affected_train_ids,
                window_size
            )
            if corridor:
                logger.info(f"[Snapshot] 基于受影响列车推断走廊: {corridor}")
                return corridor

        # 规则4：基于区间确定
        if location and location.section_id and "-" in location.section_id:
            logger.info(f"[Snapshot] 基于区间确定走廊: {location.section_id}")
            return location.section_id

        # 规则5：默认使用全走廊
        if station_codes:
            default_corridor = f"{station_codes[0]}-{station_codes[-1]}"
            logger.info(f"[Snapshot] 使用默认走廊: {default_corridor}")
            return default_corridor

        logger.warning("[Snapshot] 无法确定走廊，使用默认值")
        return "UNKNOWN"

    @classmethod
    def _infer_corridor_from_trains(
        cls,
        affected_train_ids: List[str],
        window_size: int
    ) -> Optional[str]:
        """
        从受影响列车的运行径路推断事故走廊

        策略：找到所有受影响列车共同经过的最长连续车站序列
        """
        if not affected_train_ids:
            return None

        all_trains = cls._get_trains()
        station_codes = cls._get_station_codes()

        # 获取每列受影响列车的经停站
        train_station_sets = []
        for train_id in affected_train_ids:
            for train in all_trains:
                if train.get("train_id") == train_id:
                    stops = train.get("schedule", {}).get("stops", [])
                    codes = [s.get("station_code") for s in stops if s.get("station_code")]
                    train_station_sets.append(set(codes))
                    break

        if not train_station_sets:
            return None

        # 找到共同经过的车站（按线路顺序）
        common_stations = train_station_sets[0].copy()
        for s in train_station_sets[1:]:
            common_stations &= s

        if not common_stations:
            return None

        # 按线路顺序排列共同车站
        ordered_common = [s for s in station_codes if s in common_stations]
        if len(ordered_common) >= 2:
            # 扩展窗口
            start_idx = max(0, station_codes.index(ordered_common[0]) - window_size)
            end_idx = min(len(station_codes) - 1, station_codes.index(ordered_common[-1]) + window_size)
            return f"{station_codes[start_idx]}-{station_codes[end_idx]}"
        elif len(ordered_common) == 1:
            idx = station_codes.index(ordered_common[0])
            start_idx = max(0, idx - window_size)
            end_idx = min(len(station_codes) - 1, idx + window_size)
            return f"{station_codes[start_idx]}-{station_codes[end_idx]}"

        return None

    @classmethod
    def _filter_candidate_trains(
        cls,
        canonical_request: CanonicalDispatchRequest,
        observation_window_codes: List[str],
        window_size: int,
        headway_seconds: int
    ) -> List[str]:
        """
        三维筛选候选列车（空间 + 时间 + 径路）

        策略：
        1. 基础空间筛选：所有经过 observation_window_codes 的列车
        2. 如果有 affected_train_ids，验证并扩展传播边界
        3. 确保传播安全边界内列车不遗漏
        """
        all_trains = cls._get_trains()
        station_codes = cls._get_station_codes()

        # 步骤1：基础空间筛选
        base_candidates = set()
        for train in all_trains:
            train_id = train.get("train_id", "")
            stops = train.get("schedule", {}).get("stops", [])
            for stop in stops:
                stop_code = stop.get("station_code")
                if stop_code and stop_code in observation_window_codes:
                    base_candidates.add(train_id)
                    break

        # 步骤2：如果指定了 affected_train_ids，进行验证和扩展
        if canonical_request.affected_train_ids:
            affected_ids = set(canonical_request.affected_train_ids)

            # 验证指定列车是否在基础候选集中（不在则强制加入，并警告）
            for tid in affected_ids:
                if tid not in base_candidates:
                    logger.warning(
                        f"[Snapshot] 指定列车 {tid} 不在空间窗口内，但强制加入（可能走廊太小）"
                    )
                    base_candidates.add(tid)

            # 传播安全扩展：找到可能受传播影响的列车
            # 策略：对于 affected_train 的每个后续车站，找时间邻近的后续列车
            propagation_candidates = cls._expand_propagation_boundary(
                affected_ids,
                observation_window_codes,
                headway_seconds
            )
            base_candidates.update(propagation_candidates)

            logger.info(
                f"[Snapshot] 候选列车筛选: 基础空间={len(base_candidates) - len(propagation_candidates)}, "
                f"传播扩展={len(propagation_candidates)}, 总计={len(base_candidates)}"
            )
        else:
            logger.info(f"[Snapshot] 候选列车筛选（纯空间）: {len(base_candidates)} 列")

        return sorted(list(base_candidates))

    @classmethod
    def _expand_propagation_boundary(
        cls,
        affected_train_ids: Set[str],
        observation_window_codes: List[str],
        headway_seconds: int
    ) -> Set[str]:
        """
        扩展传播安全边界（v5.1 增强版）

        策略：对于受影响列车的每个后续车站，找到在同一车站相近时间（2倍追踪间隔窗口内）
        停靠/通过的列车。这些列车是延误传播的高风险对象。

        专家注：在铁路调度中，延误传播主要通过追踪间隔约束向下游传递。
        动态 window_size 已覆盖大部分传播链，本方法作为第二层安全网。
        """
        all_trains = cls._get_trains()
        affected_set = set(affected_train_ids)
        extra_candidates = set()

        # 建立受影响列车的时间-车站索引
        affected_train_schedules = {}
        for train in all_trains:
            tid = train.get("train_id")
            if tid in affected_set:
                stops = train.get("schedule", {}).get("stops", [])
                affected_train_schedules[tid] = {
                    s.get("station_code"): cls._time_to_seconds(s.get("departure_time", s.get("arrival_time", "")))
                    for s in stops
                    if s.get("station_code") in observation_window_codes
                }

        time_tolerance = headway_seconds * 2  # 2倍追踪间隔作为时间邻近窗口

        for train in all_trains:
            tid = train.get("train_id")
            if tid in affected_set:
                continue
            stops = train.get("schedule", {}).get("stops", [])
            for stop in stops:
                station_code = stop.get("station_code")
                if station_code not in observation_window_codes:
                    continue
                dep_time = cls._time_to_seconds(stop.get("departure_time", stop.get("arrival_time", "")))
                if dep_time is None:
                    continue
                # 检查是否与任一受影响列车在该站时间邻近
                for affected_tid, sched in affected_train_schedules.items():
                    affected_time = sched.get(station_code)
                    if affected_time is not None:
                        time_diff = abs(dep_time - affected_time)
                        if time_diff <= time_tolerance:
                            extra_candidates.add(tid)
                            break
                if tid in extra_candidates:
                    break

        if extra_candidates:
            logger.info(f"[Snapshot] 传播边界扩展: 发现 {len(extra_candidates)} 列高风险列车")
        return extra_candidates

    @classmethod
    def _determine_excluded_trains(
        cls,
        canonical_request: CanonicalDispatchRequest,
        candidate_train_ids: List[str]
    ) -> List[str]:
        """
        确定排除的列车（时间维度过滤）

        规则：排除在事件时间前已经通过事故位置的列车
        这些列车不受当前事件影响，无需参与求解。
        """
        excluded_ids = []

        event_time = canonical_request.event_time
        location = canonical_request.location
        if not event_time or not location or not location.station_code:
            return excluded_ids

        all_trains = cls._get_trains()
        event_station = location.station_code

        for train_id in candidate_train_ids:
            for train in all_trains:
                if train.get("train_id") == train_id:
                    if cls._is_train_passed_before_event(train, event_station, event_time):
                        excluded_ids.append(train_id)
                    break

        if excluded_ids:
            logger.info(f"[Snapshot] 排除已通过列车: {excluded_ids}")
        return excluded_ids

    @classmethod
    def _is_train_passed_before_event(
        cls,
        train_dict: Dict[str, Any],
        event_station_code: str,
        event_time_iso: str
    ) -> bool:
        """
        判断列车在事件时间前是否已经通过指定车站

        逻辑：
        1. 找到列车在 event_station_code 的停靠/通过记录
        2. 如果存在，比较发车时间与事件时间
        3. 如果发车时间 < 事件时间，说明列车已经通过，应排除
        """
        if not event_station_code or not event_time_iso:
            return False

        # 解析事件时间
        try:
            event_dt = datetime.fromisoformat(event_time_iso.replace('Z', '+00:00'))
            event_seconds = event_dt.hour * 3600 + event_dt.minute * 60 + event_dt.second
        except Exception:
            # 如果时间格式无法解析，保守地不排除
            return False

        stops = train_dict.get("schedule", {}).get("stops", [])
        for stop in stops:
            if stop.get("station_code") == event_station_code:
                dep_time = stop.get("departure_time", "")
                dep_seconds = cls._time_to_seconds(dep_time)
                if dep_seconds is not None and dep_seconds < event_seconds:
                    return True
                # 找到该站就停止搜索
                break

        return False

    @classmethod
    def _time_to_seconds(cls, time_str: str) -> Optional[int]:
        """将 HH:MM 或 HH:MM:SS 转换为当日秒数"""
        if not time_str:
            return None
        try:
            parts = time_str.strip().split(':')
            if len(parts) == 2:
                h, m = int(parts[0]), int(parts[1])
                return h * 3600 + m * 60
            elif len(parts) >= 3:
                h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
                return h * 3600 + m * 60 + s
        except Exception:
            pass
        return None

    @classmethod
    def _extract_station_codes_from_corridor(
        cls,
        corridor: str,
        window_size: int
    ) -> List[str]:
        """从走廊字符串中提取并扩展站码列表"""
        station_codes = cls._get_station_codes()

        if "-" not in corridor:
            if corridor in station_codes:
                idx = station_codes.index(corridor)
                start_idx = max(0, idx - window_size)
                end_idx = min(len(station_codes), idx + window_size + 1)
                return station_codes[start_idx:end_idx]
            return [corridor] if corridor in station_codes else station_codes

        parts = corridor.split("-", 1)
        if len(parts) != 2:
            return station_codes

        start_code, end_code = parts
        try:
            start_idx = station_codes.index(start_code)
            end_idx = station_codes.index(end_code)
            # 包含端点并扩展
            actual_start = max(0, start_idx)
            actual_end = min(len(station_codes), end_idx + 1)
            return station_codes[actual_start:actual_end]
        except ValueError:
            # 站码不存在，返回全列表（安全兜底）
            logger.warning(f"[Snapshot] 走廊站码不存在: {corridor}，使用全列表")
            return station_codes

    @classmethod
    def _determine_default_time_window(
        cls,
        canonical_request: CanonicalDispatchRequest
    ) -> Dict[str, str]:
        """
        确定默认时间窗口

        窗口覆盖：事件开始 → 事件结束 + 缓冲期
        缓冲期 = max(30分钟, expected_duration * 0.5)
        """
        duration = canonical_request.expected_duration_minutes
        if not duration or duration <= 0:
            raise ValueError("缺少延误时间信息，无法构建网络快照")

        # 使用 event_time 作为窗口开始
        window_start = canonical_request.event_time
        if not window_start:
            window_start = datetime.now().isoformat()

        # 计算窗口结束：event_time + duration + buffer
        buffer_minutes = max(30, int(duration * 0.5))
        try:
            start_dt = datetime.fromisoformat(window_start.replace('Z', '+00:00'))
            end_dt = start_dt + timedelta(minutes=duration + buffer_minutes)
            window_end = end_dt.isoformat()
        except Exception as e:
            logger.warning(f"[Snapshot] 时间窗口计算失败: {e}，使用回退窗口")
            end_dt = datetime.now() + timedelta(minutes=duration + 60)
            window_end = end_dt.isoformat()

        logger.info(f"[Snapshot] 时间窗口: {window_start} ~ {window_end} (缓冲{buffer_minutes}分钟)")
        return {"start": window_start, "end": window_end}

    @classmethod
    def _build_trains_in_window(
        cls,
        candidate_train_ids: List[str],
        observation_window_codes: List[str]
    ) -> List[Dict[str, Any]]:
        """
        构建窗口内列车集合（完整 Dict 数据）

        【v5.0关键修复】返回完整的列车 Dict（包含 schedule.stops），
        使 snapshot.trains 可直接作为求解器输入，无需再从全量数据查找。

        同时过滤每列车的停靠站：只保留 observation_window_codes 内的站点，
        减少数据量但不丢失窗口内所需信息。
        """
        all_trains = cls._get_trains()
        trains_in_window = []
        candidate_set = set(candidate_train_ids)

        for train in all_trains:
            train_id = train.get("train_id")
            if train_id not in candidate_set:
                continue

            # 获取完整时刻表
            schedule = train.get("schedule", {})
            stops = schedule.get("stops", [])

            # 过滤只保留窗口内的停靠站（保持原有顺序）
            filtered_stops = [
                stop for stop in stops
                if stop.get("station_code") in observation_window_codes
            ]

            # 【专家修复】即使 filtered_stops 为空，只要 train_id 在候选集中，
            # 仍保留列车记录（避免后续 L3 因缺少列车而报告"0列受影响"）
            # 这对应场景：快车经过走廊但不在此窗口内停靠
            trains_in_window.append({
                "train_id": train_id,
                "train_type": train.get("train_type", "高速动车组"),
                "schedule": {
                    "stops": filtered_stops if filtered_stops else stops
                }
            })

        logger.info(f"[Snapshot] 构建窗口列车数据: {len(trains_in_window)} 列完整 Dict")
        return trains_in_window

    @classmethod
    def _build_stations_info(
        cls,
        observation_window_codes: List[str]
    ) -> List[Dict[str, Any]]:
        """
        构建车站信息（完整 Dict 数据）

        【v5.0关键修复】返回完整的车站 Dict（包含 station_name, track_count, node_type），
        使 snapshot.stations 可直接作为求解器输入。
        """
        all_stations = cls._get_stations()
        window_code_set = set(observation_window_codes)

        stations_info = []
        for station in all_stations:
            code = station.get("station_code")
            if code in window_code_set:
                stations_info.append({
                    "station_code": code,
                    "station_name": station.get("station_name", ""),
                    "track_count": station.get("track_count", DispatchEnvConfig.default_track_count()),
                    "node_type": station.get("node_type", "station")
                })

        # 按线路顺序排序
        ordered_codes = {code: idx for idx, code in enumerate(observation_window_codes)}
        stations_info.sort(key=lambda s: ordered_codes.get(s["station_code"], 999))

        logger.info(f"[Snapshot] 构建窗口车站数据: {len(stations_info)} 个完整 Dict")
        return stations_info

    @classmethod
    def _build_sections_info(
        cls,
        observation_window_codes: List[str]
    ) -> List[Dict[str, Any]]:
        """构建区间信息"""
        sections_info = []
        for i in range(len(observation_window_codes) - 1):
            section_id = f"{observation_window_codes[i]}-{observation_window_codes[i+1]}"
            sections_info.append({
                "section_id": section_id,
                "from_station": observation_window_codes[i],
                "to_station": observation_window_codes[i+1],
                "status": "normal",
                "remaining_capacity": 1
            })
        return sections_info

    @classmethod
    def _build_headways(
        cls,
        observation_window_codes: List[str],
        headway_seconds: int
    ) -> Dict[str, str]:
        """
        构建追踪间隔（从配置读取）

        【v5.0修复】不再硬编码 180，而是从 DispatchEnvConfig 读取
        """
        headways = {}
        for i in range(len(observation_window_codes) - 1):
            section_key = f"{observation_window_codes[i]}-{observation_window_codes[i+1]}"
            headways[section_key] = str(headway_seconds)
        return headways

    @classmethod
    def _build_current_delays(
        cls,
        canonical_request: CanonicalDispatchRequest,
        candidate_train_ids: List[str]
    ) -> Dict[str, float]:
        """构建当前延误信息

        仅对 reported_delay_seconds 非零的受影响列车分配初始延误，
        而非所有候选列车。候选列车（窗口内但不受直接影响）的延误
        将由求解器在传播过程中计算。
        """
        current_delays = {}

        if canonical_request.reported_delay_seconds:
            delay = float(canonical_request.reported_delay_seconds)
            # 仅分配给实际受影响的列车，而非窗口内所有候选列车
            affected = canonical_request.affected_train_ids or []
            for train_id in affected:
                if train_id in candidate_train_ids:
                    current_delays[train_id] = delay

        return current_delays

    @classmethod
    def _parse_snapshot_time(cls, snapshot_time_str: Optional[str]) -> datetime:
        """解析快照时间"""
        if snapshot_time_str:
            try:
                return datetime.fromisoformat(snapshot_time_str.replace('Z', '+00:00'))
            except Exception:
                pass
        return datetime.now()


# 全局实例
_snapshot_builder: Optional[SnapshotBuilder] = None


def get_snapshot_builder() -> SnapshotBuilder:
    """获取 SnapshotBuilder 实例"""
    global _snapshot_builder
    if _snapshot_builder is None:
        _snapshot_builder = SnapshotBuilder()
    return _snapshot_builder
