"""L1 knowledge grounding and independent validation of input and candidate facts."""
import json
from typing import Any, Dict, Optional, Tuple
import re

from models.workflow_models import AccidentCard

from ._core import (
    _CONFLICT_DURATION_FLAG, _set_conflict_state, _text_duration_conflict, apply_grounding, logger,
)


class GroundingEvidenceMixin:

    def _anchor_explicit_entities(self, accident_card: AccidentCard, user_input: str) -> None:
        """Anchor a unique literal train/location without altering the user text."""
        try:
            from railway_agent.rag.l1_fact_retriever import get_l1_fact_retriever
            retriever = get_l1_fact_retriever()
            train_ids = retriever._extract_trains(user_input)
            negated_train = (len(train_ids) == 1 and re.search(
                r'(?:不是|并非|排除|撤销)\s*(?:车次|列车)?\s*' + re.escape(train_ids[0]),
                user_input, re.IGNORECASE))
            if len(train_ids) == 1 and not negated_train:
                accident_card.affected_train_ids = train_ids
                accident_card.affected_train_count = 1
            nodes = retriever._extract_nodes(user_input)
            # Multiple location corrections are not literal section assertions.
            # Keep the parsed location instead of overriding it with mentions.
            if (re.search(r'不是|而是|并非|不在|撤销', user_input)
                    or (len(nodes) > 1 and re.search(r'改为|更正|纠正', user_input))):
                return
            section = retriever._extract_section(user_input, nodes)
            explicit_section = ('区间' in user_input or '区段' in user_input
                                or (section is not None and section['section_code'] in user_input.upper()))
            if section is not None and explicit_section:
                accident_card.location_type = 'section'
                accident_card.location_code = section['section_code']
                accident_card.location_name = f"{section['from_station_name']}-{section['to_station_name']}"
                accident_card.affected_section = section['section_code']
            elif len(nodes) == 1:
                code = nodes[0]['station_code']
                accident_card.location_type = 'station'
                accident_card.location_code = code
                accident_card.location_name = nodes[0]['station_name']
                accident_card.affected_section = f'{code}-{code}'
        except Exception as exc:
            # The evidence gates below still block admission if retrieval failed.
            logger.warning(f'[L1] Explicit entity anchoring unavailable: {exc}')

    def _retrieve_card_facts(self, card):
        query = json.dumps({
            'affected_train_ids': card.affected_train_ids,
            'location': card.location_code or card.location_name,
        }, ensure_ascii=False)
        return self._retrieve_fact_evidence(query)

    @staticmethod
    def _raw_grounding_fields(accident_card):
        """Produce the 18-field record. Only grounding assigns codes, scope and readiness."""
        raw_loc_name = accident_card.location_name or None
        raw_station_name = None
        if accident_card.location_type == "station":
            raw_station_name = accident_card.location_name or None
        elif accident_card.location_type == "section" and raw_loc_name:
            # 适配器 section_code_by_name key格式: "站A—站B区间" (em-dash + 区间后缀)
            # 将 hyphen(-) 替换为 em-dash(—)
            raw_loc_name = raw_loc_name.replace("-", "—").replace("－", "—")
            if not raw_loc_name.endswith("区间"):
                raw_loc_name += "区间"

        return {
            "task_type": accident_card.task_type or ("incident_extraction" if accident_card.is_complete else "clarification_required"),
            "scene_category": accident_card.scene_category,
            "fault_type": accident_card.fault_type or None,
            "expected_duration": accident_card.expected_duration,
            "duration_unit": "minute",
            "affected_section": None,             # 阶段2填充
            "location_type": accident_card.location_type or "station",
            "location_code": None,                # 阶段2填充
            "location_name": raw_loc_name,
            "station_name": raw_station_name,     # 阶段2用此映射站码
            "station_code": None,                 # 阶段2填充
            "affected_train_ids": accident_card.affected_train_ids or [],
            "is_in_scope": None,                  # 阶段2填充
            "is_complete": accident_card.is_complete,
            "missing_fields": accident_card.missing_fields or [],
            "ambiguity_flags": getattr(accident_card, 'ambiguity_flags', []) or [],
            "rescheduling_ready": False,          # 阶段2填充
            "clarification_question": accident_card.clarification_question or None,
        }

    @staticmethod
    def _with_grounded_fields(accident_card, grounded_card_dict):
        # Grounding 的空字符串字段可为 null；按领域模型默认值恢复后整体校验。
        _card_fields = AccidentCard.model_fields
        card_data = accident_card.model_dump()
        for k in ("location_code", "location_name", "affected_section",
                  "is_in_scope", "is_complete", "rescheduling_ready",
                  "task_type", "missing_fields", "ambiguity_flags",
                  "fault_type", "scene_category", "expected_duration",
                  "clarification_question"):
            if k in grounded_card_dict and k in _card_fields:
                value = grounded_card_dict[k]
                if value is None and isinstance(_card_fields[k].default, str):
                    value = _card_fields[k].default
                card_data[k] = value
        # 如果Grounded阶段恢复了车次，也更新
        if grounded_card_dict.get("affected_train_ids"):
            card_data["affected_train_ids"] = grounded_card_dict["affected_train_ids"]
        return AccidentCard.model_validate(card_data)

    def _ground_incident(self, accident_card, user_input, *, merged_previous_card):
        if not self._knowledge_adapter_available:
            return accident_card, None, None
        grounding_input = user_input
        if merged_previous_card:
            # 仅用于知识校验器的时间一致性查询；提取输入及保存的用户原文均不改写。
            grounding_input = '系统合并事件校验字段（非本轮用户原文）：\n' + json.dumps({
                'affected_train_ids': accident_card.affected_train_ids,
                'location': accident_card.location_name,
                'event_time': accident_card.start_time.isoformat(),
            }, ensure_ascii=False)
        grounded, trace = self._apply_knowledge_grounding(
            self._raw_grounding_fields(accident_card), grounding_input)
        if grounded:
            accident_card = self._with_grounded_fields(accident_card, grounded)
            logger.info("[L1] 阶段2完成: Raw → Grounded (知识适配器)")
        return accident_card, grounded, trace

    def _validate_incident_evidence(self, accident_card, user_input, fact_evidence, knowledge_trace,
                                    *, merged_previous_card):
        """Apply both fact checks before the final time, scene and conflict rules."""
        # 检查信息完整性
        accident_card.affected_train_count = len(accident_card.affected_train_ids)
        complete, missing = self._check_completeness(accident_card.model_dump())
        if not complete:
            accident_card.is_complete = False
            accident_card.rescheduling_ready = False
            accident_card.task_type = "clarification_required"
            accident_card.missing_fields = list(dict.fromkeys(accident_card.missing_fields + missing))
        # Check the actual extracted/merged card, not only the original input.
        # Valid evidence for G1563 must not admit an erroneously extracted G99999.
        if accident_card.affected_train_ids and (accident_card.location_code or accident_card.location_name):
            card_fact_evidence = self._retrieve_card_facts(accident_card)
        else:
            card_fact_evidence = None
        # Both the user's supplied facts and the candidate card must be valid.
        # Candidate-only evidence must not supply an omitted location from RAG.
        self._apply_fact_evidence_gate(accident_card, fact_evidence)
        self._apply_fact_evidence_gate(accident_card, card_fact_evidence)
        if (merged_previous_card and isinstance(knowledge_trace, dict)
                and knowledge_trace.get('scope_valid') is True
                and knowledge_trace.get('topology_valid') is True
                and knowledge_trace.get('train_location_consistent') is True
                and knowledge_trace.get('timetable_consistent') is not True):
            accident_card.is_complete = False
            accident_card.rescheduling_ready = False
            accident_card.missing_fields = list(dict.fromkeys(
                accident_card.missing_fields + ['事件发生时间']))
            accident_card.clarification_question = (
                '请补充或核对事件发生时间（完整日期及HH:MM）；'
                '当前事件时间与该车次在该位置的项目运行图不一致。')

        # 知识回写也须满足项目枚举契约，未知类别进入补充信息流程。
        if accident_card.scene_category not in {"临时限速", "突发故障", "区间封锁"}:
            accident_card.is_complete = False
            accident_card.rescheduling_ready = False
            accident_card.missing_fields = list(dict.fromkeys(accident_card.missing_fields + ["事件类型"]))
            accident_card.clarification_question = "请明确事件类型：临时限速、突发故障或区间封锁。"

        # Exp6 E6-1（全模式默认开）: 矛盾信号终态强制。
        # 阶段2知识适配器可能按字段齐全重算 is_complete；此处兜底覆盖两类漏网：
        # (a) grounding/回写后的置位残留；(b) 规则快速路径(fallback)仅有原文、无卡片多值。
        if (accident_card.ambiguity_flags or _text_duration_conflict(user_input)):
            flags = list(accident_card.ambiguity_flags or [])
            if _CONFLICT_DURATION_FLAG not in flags:
                flags.append(_CONFLICT_DURATION_FLAG)
            accident_card.ambiguity_flags = flags
            _set_conflict_state(accident_card)
        return card_fact_evidence

    def _apply_knowledge_grounding(
        self,
        raw_card: Dict[str, Any],
        user_input: str
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """
        阶段2: 确定性知识适配器 — Raw Incident Card → Grounded Incident Card

        不调用 LLM，不使用 RAG 检索。
        仅基于 stations.json / trains.json / plan_timetable.csv 执行:
          - 站名→站码映射
          - 车次注册表范围校验
          - 拓扑相邻校验
          - 车次-位置一致性
          - 时刻表一致性
          - 缺失车次唯一恢复
          - 重新计算 is_in_scope, is_complete, rescheduling_ready

        Args:
            raw_card: 18字段 Raw Incident Card (阶段1输出)
            user_input: 原始用户输入

        Returns:
            (grounded_card_dict, knowledge_trace_dict) 或 (None, None)
        """
        if not self._knowledge_adapter_available or self._knowledge is None:
            return None, None

        try:
            grounded, trace = apply_grounding(raw_card, user_input, self._knowledge)

            logger.info(
                f"[L1→Grounded] 代码={grounded.get('location_code','?')} "
                f"范围={'✓' if grounded.get('is_in_scope') else '✗'} "
                f"拓扑={'✓' if trace.get('topology_valid') else 'N/A'} "
                f"恢复={'✓' if trace.get('recovery_candidates') else 'N/A'} "
                f"准入={'✓' if grounded.get('rescheduling_ready') else '✗'}"
            )
            return grounded, trace

        except Exception as e:
            logger.warning(f"[L1→Grounded] 适配器异常({e}), 返回Raw卡片")
            return None, None

    @staticmethod
    def _fact_record(evidence, query_scope):
        """Serialize input and validated-card facts using the same evidence fields."""
        if not evidence:
            return None
        return {
            "lines": evidence.lines,
            "has_train_scope": evidence.has_train_scope,
            "has_topology": evidence.has_topology,
            "has_timetable": evidence.has_timetable,
            "source_files": evidence.source_files,
            "query_scope": query_scope,
        }

    def _retrieve_fact_evidence(self, user_input: str):
        """Fetch train, topology, and timetable facts without vector inference."""
        try:
            from railway_agent.rag.l1_fact_retriever import get_l1_fact_retriever

            return get_l1_fact_retriever().retrieve(user_input)
        except Exception as exc:
            logger.warning(f"[L1] Structured fact retrieval unavailable: {exc}")
            return None

    @staticmethod
    def _render_l1_user_context(user_input: str, fact_evidence: Any) -> str:
        if fact_evidence is None:
            return f"调度员原始输入：{user_input}"
        from railway_agent.rag.l1_fact_retriever import L1FactRetriever

        return L1FactRetriever.render_user_context(user_input, fact_evidence.lines)

    @staticmethod
    def _apply_fact_evidence_gate(accident_card: AccidentCard, fact_evidence: Any) -> None:
        """Block rescheduling when asserted line facts cannot be verified."""
        if not (accident_card.rescheduling_ready or accident_card.is_complete):
            return
        needs_evidence = bool(accident_card.affected_train_ids) and bool(accident_card.location_code)
        if not needs_evidence:
            return
        if (
            fact_evidence is not None
            and fact_evidence.has_train_scope
            and fact_evidence.has_topology
            and fact_evidence.has_timetable
        ):
            # Registry/topology/route facts take precedence over a model scope flag.
            accident_card.is_in_scope = True
            accident_card.rescheduling_ready = bool(accident_card.is_complete and not accident_card.ambiguity_flags)
            if accident_card.rescheduling_ready:
                accident_card.task_type = "incident_extraction"
                accident_card.clarification_question = ""
            return

        if "system_external_evidence" not in accident_card.missing_fields:
            accident_card.missing_fields.append("system_external_evidence")
        accident_card.is_complete = False
        accident_card.rescheduling_ready = False
        accident_card.task_type = "clarification_required"
        if fact_evidence is None:
            accident_card.clarification_question = "车次与位置的运行图校验暂不可用，请保留原输入后重试。"
        elif not fact_evidence.has_train_scope:
            accident_card.is_in_scope = False
            accident_card.clarification_question = (
                "当前输入的车次信息缺失或无法在车次注册表核验，请补充或核对车次号。")
        elif not fact_evidence.has_topology:
            accident_card.is_in_scope = False
            accident_card.clarification_question = (
                "当前输入的位置缺失或无法在建模区段核验，请补充或核对车站或区间。")
        elif not fact_evidence.has_timetable:
            accident_card.clarification_question = (
                f"当前运行图未记录 {', '.join(accident_card.affected_train_ids)} 在 "
                f"{accident_card.location_name or accident_card.location_code} 的运行节点，不能在该位置注入延误。")
