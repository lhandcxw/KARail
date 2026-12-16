"""Multi-turn incident completion, clarification and canonical request conversion."""
from datetime import datetime
from typing import Any, Optional

from models.data_models import delay_seconds_from_minutes
from models.workflow_models import AccidentCard

from .card_fields import _explicit_event_time
from ._core import (_FIELD_TO_QUESTION, _MISSING_FIELD_FALLBACK,
                    _set_conflict_state, logger)

class CompletionMixin:

    def _resolve_incident_context(self, accident_card, user_input, previous_accident_card, fact_evidence):
        """Inherit a pending incident only when this turn cannot stand on its own."""
        current_complete, _ = self._check_completeness(accident_card.model_dump())
        # A self-contained incident replaces an unfinished earlier incident.
        # Only supplement messages inherit its entities/time; otherwise an old
        # partial card can add unrelated trains or an obsolete processing time.
        merged_previous_card = bool(previous_accident_card) and not (
            self._is_simple_input(user_input) and current_complete and fact_evidence is not None
            and fact_evidence.has_train_scope and fact_evidence.has_topology and fact_evidence.has_timetable)
        if merged_previous_card:
            # 兼容 dict 格式（来自 session_state 的 model_dump 数据）
            if isinstance(previous_accident_card, dict):
                previous_accident_card = AccidentCard(**previous_accident_card)
            accident_card = self._merge_accident_cards(
                previous_accident_card, accident_card, event_time=_explicit_event_time(user_input))
            # 补充短句可能没有车次/位置；重新查实际事实，不复用旧的“已通过”布尔值。
            fact_evidence = self._retrieve_card_facts(accident_card)
        return accident_card, fact_evidence, merged_previous_card

    def _merge_accident_cards(self, previous_card: AccidentCard, new_card: AccidentCard,
                              *, event_time: Optional[datetime] = None) -> AccidentCard:
        """
        合并两次提取的事故卡片（多轮信息补全）
        有效事件类型覆盖旧卡片，affected_train_ids 取并集；补充轮不重置事件时间。

        Args:
            previous_card: 上一轮提取的部分事故卡片
            new_card: 本轮新提取的事故卡片
            event_time: 本轮原文明确给出的事件时间；缺省保留原事件时间

        Returns:
            AccidentCard: 合并后的事故卡片
        """
        # 合并列车ID列表（去重并集）
        merged_train_ids = list(dict.fromkeys(
            (previous_card.affected_train_ids or []) +
            (new_card.affected_train_ids or [])
        ))
        # 位置字段整体替换，避免新站点与旧区间类型混用。
        location = new_card if new_card.location_code or new_card.location_name else previous_card
        supported_scenes = {"临时限速", "突发故障", "区间封锁"}
        # 非法/默认模型标签不能覆盖已有有效事件；没有有效旧事件时仍保留缺失状态。
        scene = new_card.scene_category
        if scene not in supported_scenes and previous_card.scene_category in supported_scenes:
            scene = previous_card.scene_category

        # 新值覆盖旧值（非空覆盖）
        merged = AccidentCard(
            fault_type=new_card.fault_type if new_card.fault_type and new_card.fault_type != "未知" else previous_card.fault_type,
            scene_category=scene or previous_card.scene_category,
            affected_section=location.affected_section,
            location_type=location.location_type,
            location_code=location.location_code,
            location_name=location.location_name,
            affected_train_ids=merged_train_ids,
            affected_train_count=len(merged_train_ids),
            expected_duration=new_card.expected_duration if new_card.expected_duration else previous_card.expected_duration,
            start_time=event_time or previous_card.start_time or new_card.start_time,
            is_complete=False,  # 合并后重新判定
            missing_fields=[],
            clarification_question="",
        )

        # 重新判定完整性
        is_complete, missing_fields = self._check_completeness(merged.model_dump())
        merged.is_complete = is_complete
        merged.missing_fields = missing_fields

        # Exp6 E6-1: 矛盾标志跨轮传递规则——
        # 本轮给出单一自洽时长（new 卡有 expected_duration 且未标矛盾）视为已澄清 → 清空；
        # 本轮自带矛盾 → 沿用本轮；否则（未澄清）沿用上一轮，矛盾解决前禁止进入求解。
        new_flags = list(new_card.ambiguity_flags or [])
        prev_flags = list(previous_card.ambiguity_flags or [])
        if new_card.expected_duration is not None and not new_flags:
            merged.ambiguity_flags = []
        elif new_flags:
            merged.ambiguity_flags = new_flags
        else:
            merged.ambiguity_flags = prev_flags
        if merged.ambiguity_flags:
            _set_conflict_state(merged)

        logger.info(f"[L1] 合并事故卡片: 车次 {len(merged_train_ids)}列, "
                    f"位置={merged.location_name}, 事件={merged.scene_category}, "
                    f"延误={merged.expected_duration}min, 完整={is_complete}")
        return merged

    def _generate_missing_questions(self, missing_fields: list, clarification_question: str = "") -> list:
        """
        根据缺失字段生成询问用户的问题

        Args:
            missing_fields: 缺失字段列表，如 ["列车号", "位置", "事件类型"]
            clarification_question: LLM生成的自然语言追问（优先级最高）

        Returns:
            list: 生成的询问问题列表
        """
        questions = []

        # 优先使用LLM生成的自然语言追问
        if clarification_question:
            questions.append({
                "field": "综合追问",
                "question": clarification_question
            })
            return questions

        # 回退：模板文案（单一权威源 templates.yaml l1_fact_extraction.clarify_texts）
        for field in missing_fields:
            if field in _FIELD_TO_QUESTION:
                questions.append({
                    "field": field,
                    "question": _FIELD_TO_QUESTION[field]
                })
            else:
                questions.append({
                    "field": field,
                    "question": _MISSING_FIELD_FALLBACK.format(field=field)
                })

        return questions

    def build_canonical_request_from_input(
        self,
        user_input: str
    ) -> Any:
        """
        从用户输入构建 CanonicalDispatchRequest（L0功能）
        
        流程：
        1. 提取事故信息，必要时用规则补充（AccidentCard）
        2. 从事故卡片构建 CanonicalDispatchRequest
        
        Args:
            user_input: 原始用户输入
            
        Returns:
            CanonicalDispatchRequest: 标准化调度请求
        """
        from models.preprocess_models import CanonicalDispatchRequest, LocationInfo, CompletenessInfo
        from models.common_enums import RequestSourceType, SceneTypeCode, FaultTypeCode

        accident_card = self._llm_extraction(user_input)
        if not accident_card:
            accident_card = self._fallback_extraction(user_input)
        elif not accident_card.is_complete:
            fallback = self._fallback_extraction(user_input)
            accident_card = self._merge_accident_cards(accident_card, fallback)

        # 映射场景类型
        scene_type_mapping = {
            "临时限速": SceneTypeCode.TEMPORARY_SPEED_LIMIT,
            "突发故障": SceneTypeCode.SUDDEN_FAILURE,
            "区间封锁": SceneTypeCode.SECTION_INTERRUPT
        }
        
        # 映射故障类型
        fault_type_mapping = {
            "大风": FaultTypeCode.WIND,
            "暴雨": FaultTypeCode.RAINSTORM,
            "大雪": FaultTypeCode.SNOW,
            "设备故障": FaultTypeCode.EQUIPMENT_FAILURE,
            "信号故障": FaultTypeCode.SIGNAL_FAILURE,
            "接触网故障": FaultTypeCode.POWER_FAILURE,
            "预计晚点": FaultTypeCode.UNKNOWN
        }
        
        scene_type_code = scene_type_mapping.get(accident_card.scene_category, SceneTypeCode.SUDDEN_FAILURE)
        fault_type_code = fault_type_mapping.get(accident_card.fault_type, FaultTypeCode.EQUIPMENT_FAILURE)
        
        # 计算延误秒数
        reported_delay_seconds = None
        if accident_card.expected_duration:
            reported_delay_seconds = int(delay_seconds_from_minutes(accident_card.expected_duration))

        # 根据location_type构建LocationInfo
        location_info = LocationInfo(
            station_code=None,
            station_name=None,
            section_id=None
        )

        if accident_card.location_type == "section":
            # 区间场景
            location_info.section_id = accident_card.location_code
            location_info.station_name = accident_card.location_name
            logger.debug(f"[L0+L1] 构建区间位置: section_id={accident_card.location_code}, name={accident_card.location_name}")
        else:
            # 车站场景（默认）
            location_info.station_code = accident_card.location_code
            location_info.station_name = accident_card.location_name
            logger.debug(f"[L0+L1] 构建车站位置: station_code={accident_card.location_code}, name={accident_card.location_name}")

        canonical_request = CanonicalDispatchRequest(
            source_type=RequestSourceType.NATURAL_LANGUAGE,
            raw_text=user_input,
            scene_type_code=scene_type_code,
            scene_type_label=accident_card.scene_category,
            fault_type=fault_type_code,
            location=location_info,
            affected_train_ids=accident_card.affected_train_ids or [],
            event_time=datetime.now().isoformat(),
            reported_delay_seconds=reported_delay_seconds,
            completeness=CompletenessInfo(
                can_enter_solver=accident_card.is_complete,
                missing_fields=accident_card.missing_fields or []
            )
        )
        
        logger.debug(f"[L0+L1] 构建 CanonicalDispatchRequest: scene={accident_card.scene_category}, "
                   f"trains={accident_card.affected_train_ids}, complete={accident_card.is_complete}")
        
        return canonical_request
