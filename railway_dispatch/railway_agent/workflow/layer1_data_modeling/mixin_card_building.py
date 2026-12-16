# -*- coding: utf-8 -*-
"""事故卡字段兼容、完整性判定、规则回退与 L0 预处理直通。"""

import re
from datetime import datetime
from typing import Any, Dict

from models.workflow_models import AccidentCard

from .card_fields import _explicit_event_time, _supported_fault_type, location_fields, normalize_card_fields
from ._core import (positive_duration, text_duration_minutes, _CONFLICT_DURATION_FLAG, _detect_duration_conflict,
                    _set_conflict_state, logger)


class CardBuildingMixin:

    @classmethod
    def _check_completeness(cls, accident_card_data: Dict[str, Any]) -> tuple:
        """
        统一的完整性检查逻辑（必填项：列车号 + 位置 + 事件类型 + 延误时间）

        Args:
            accident_card_data: 事故卡片数据字典

        Returns:
            tuple: (is_complete, missing_fields)
        """
        has_train = bool(accident_card_data.get("affected_train_ids"))
        has_location = bool(
            accident_card_data.get("location_code") or
            accident_card_data.get("location_name")
        )
        has_event = accident_card_data.get("scene_category") in {"临时限速", "突发故障", "区间封锁"}
        has_duration = positive_duration(accident_card_data.get("expected_duration")) is not None

        # 统一规则：train + location + event + duration（延误时间为必填项）
        is_complete = has_train and has_location and has_event and has_duration

        missing_fields = []
        if not has_train:
            missing_fields.append("列车号")
        if not has_location:
            missing_fields.append("位置")
        if not has_event:
            missing_fields.append("事件类型")
        if not has_duration:
            missing_fields.append("延误时间")

        return is_complete, missing_fields

    def _use_preprocessed_result(
        self,
        canonical_request: Any
    ) -> Dict[str, Any]:
        """使用L0预处理结果"""
        scene_label = canonical_request.scene_type_label or "临时限速"

        # 根据位置信息构建 AccidentCard
        location = canonical_request.location
        if location:
            # 判断是区间还是车站
            if location.section_id:
                # 区间场景
                location_type = "section"
                location_code = location.section_id
                location_name = location.station_name  # 对于区间，station_name 保存的是区间名称，如"徐水东-保定东"
                affected_section = location.section_id
                logger.info(f"[L0] 构建区间事故卡片: section_id={location.section_id}, name={location.station_name}")
            else:
                # 车站场景
                location_type = "station"
                location_code = location.station_code or ""
                location_name = location.station_name or ""
                affected_section = f"{location_code}-{location_code}" if location_code else ""
                logger.debug(f"[L0] 构建车站事故卡片: station_code={location_code}, name={location_name}")
        else:
            # 没有位置信息
            location_type = "station"
            location_code = ""
            location_name = ""
            affected_section = ""

        accident_card = AccidentCard(
            fault_type=fault_code_to_label(canonical_request.fault_type) if canonical_request.fault_type else "未知",
            scene_category=scene_label,
            start_time=datetime.fromisoformat(canonical_request.event_time.replace("Z", "+00:00")) if canonical_request.event_time else None,
            expected_duration=(canonical_request.reported_delay_seconds or 0) / 60 if canonical_request.reported_delay_seconds else None,
            affected_section=affected_section,
            location_type=location_type,
            location_code=location_code,
            location_name=location_name,
            affected_train_ids=canonical_request.affected_train_ids or [],
            affected_train_count=len(canonical_request.affected_train_ids or []),
            is_complete=canonical_request.completeness.can_enter_solver if canonical_request.completeness else False,
            missing_fields=canonical_request.completeness.missing_fields if canonical_request.completeness else []
        )

        logger.debug(f"第一层完成(L0): scene_category={accident_card.scene_category}, location_type={accident_card.location_type}, location_code={accident_card.location_code}")

        # 检索调度员操作指南
        operations_guide = self.operations_retriever.retrieve_operations(
            scene_category=accident_card.scene_category,
            fault_type=accident_card.fault_type,
            user_input=canonical_request.raw_text if hasattr(canonical_request, 'raw_text') else ""
        )

        result = {
            "accident_card": accident_card,
            "llm_response": "使用L0预处理结果",
            "dispatcher_operations": operations_guide
        }

        # 记录操作指南
        if operations_guide:
            logger.debug("=" * 50)
            logger.debug("【调度员操作指南】")
            logger.debug(f"  场景: {operations_guide['scene_name']}")
            logger.debug(f"  匹配度: {operations_guide['match_score']}")
            logger.debug(f"  来源: {operations_guide['source']}")
            logger.debug("=" * 50)

        return result

    def _build_accident_card(
        self,
        acc_card_data: Dict[str, Any],
        user_input: str
    ) -> AccidentCard:
        """
        构建事故卡片。
        包含: v2→v3字段映射, 回退推断, task_type推导, is_in_scope检查。
        保证永不返回 None: 最坏情况回退到 _fallback_extraction。
        """
        # Exp6 E6-1（全模式）: 在 Step -1 归一化折叠之前检测矛盾——此时 list/dict/别名多值仍完整
        conflict_detected = _detect_duration_conflict(acc_card_data, user_input)
        try:
            card = self._build_accident_card_impl(acc_card_data, user_input)
        except Exception as e:
            logger.warning(f"[_build_accident_card] 构建异常, 回退规则提取: {e}")
            card = self._fallback_extraction(user_input)
        if conflict_detected:
            flags = list(getattr(card, 'ambiguity_flags', None) or [])
            if _CONFLICT_DURATION_FLAG not in flags:
                flags.append(_CONFLICT_DURATION_FLAG)
            card.ambiguity_flags = flags
            _set_conflict_state(card)
        return card

    def _build_accident_card_impl(
        self,
        acc_card_data: Dict[str, Any],
        user_input: str
    ) -> AccidentCard:
        """Normalize extraction fields before deriving task and readiness flags."""
        acc_card_data = normalize_card_fields(acc_card_data, user_input)
        complete, missing = self._check_completeness(acc_card_data)
        if not acc_card_data.get("task_type"):
            if acc_card_data.get("_is_in_scope_llm") is False:
                acc_card_data["task_type"] = "out_of_scope_detection"
                acc_card_data["is_in_scope"] = False
            else:
                acc_card_data["task_type"] = "incident_extraction" if complete else "clarification_required"
        if acc_card_data.get("is_in_scope") is None:
            acc_card_data["is_in_scope"] = acc_card_data.get("_is_in_scope_llm", True)

        acc_card_data["is_complete"] = complete
        acc_card_data["missing_fields"] = missing
        eligible = complete and acc_card_data["is_in_scope"] and acc_card_data["task_type"] == "incident_extraction"
        if not eligible or acc_card_data.get("rescheduling_ready") is None:
            acc_card_data["rescheduling_ready"] = eligible

        return AccidentCard(
            fault_type=acc_card_data.get("fault_type", "未知"),
            scene_category=acc_card_data.get("scene_category", "临时限速"),
            affected_section=acc_card_data.get("affected_section", ""),
            location_type=acc_card_data.get("location_type", "station"),
            location_code=acc_card_data.get("location_code", ""),
            location_name=acc_card_data.get("location_name", ""),
            affected_train_ids=acc_card_data.get("affected_train_ids", []),
            affected_train_count=len(acc_card_data.get("affected_train_ids", [])),
            is_complete=acc_card_data.get("is_complete", False),
            missing_fields=acc_card_data.get("missing_fields", []),
            clarification_question=acc_card_data.get("clarification_question", ""),
            expected_duration=acc_card_data.get("expected_duration"),
            start_time=datetime.fromisoformat(str(acc_card_data["start_time"]).replace("Z", "+00:00")) if acc_card_data.get("start_time") else (_explicit_event_time(user_input) or datetime.now()),
            task_type=acc_card_data.get("task_type"),
            is_in_scope=acc_card_data.get("is_in_scope"),
            rescheduling_ready=acc_card_data.get("rescheduling_ready"),
        )

    def _is_simple_input(self, user_input: str) -> bool:
        """
        判断是否为简单输入：包含明确列车号+车站+延误时间的模式可由规则快速提取。
        调用方结合检索开关决定是否使用规则路径。
        """
        # 包含列车号（G/D/C/T/K/Z + 数字）
        has_train = bool(re.search(r'[GDCTKZ]\d{3,4}', user_input))
        # 包含延误时间关键词
        has_delay = bool(re.search(r'(延误|晚点|限速|封锁|故障)\s*\d+\s*(分钟|分|小时|min)', user_input))
        # 包含车站名或站码
        has_station = bool(re.search(
            r'(北京西|杜家坎|涿州东|高碑店东|徐水东|保定东|定州东|正定机场|石家庄|高邑西|邢台东|邯郸东|安阳东|'
            r'BJX|DJK|ZBD|GBD|XSD|BDD|DZD|ZDJ|SJP|GYX|XTD|HDD|AYD)', user_input))

        if has_train and has_delay:
            return True  # 明确的调度指令
        if has_train and has_station and re.search(r'(延误|晚点|查询|状态)', user_input):
            return True  # 查询+位置明确
        return False

    def _fallback_extraction(self, user_input: str) -> AccidentCard:
        """Rule-only extraction with the same location and clock parsing as structured input."""
        # 推断场景类型（只有三种：临时限速、突发故障、区间封锁）
        # 天气/具体故障类型作为fault_type
        if any(kw in user_input for kw in ["封锁", "区间封锁", "线路中断", "完全中断", "无法通行", "停运"]):
            scene_category = "区间封锁"
        elif any(kw in user_input for kw in ["限速", "大风", "暴雨", "降雪", "冰雪", "雨量", "风速",
                                           "天气", "自然灾害", "泥石流", "塌方", "水害", "台风", "风", "雨", "雪",
                                           "冰雹", "雾霾", "沙尘"]):
            scene_category = "临时限速"
        else:
            scene_category = "突发故障"

        fault_type = _supported_fault_type('', user_input)

        fields = {
            "affected_train_ids": re.findall(r'([GCDZ]\d+)', user_input),
            "scene_category": scene_category,
            "fault_type": fault_type,
            "expected_duration": text_duration_minutes(user_input),
            **location_fields(user_input),
        }
        is_complete, missing_fields = self._check_completeness(fields)
        return AccidentCard(
            **fields,
            is_complete=is_complete,
            missing_fields=missing_fields,
            start_time=_explicit_event_time(user_input) or datetime.now()
        )
