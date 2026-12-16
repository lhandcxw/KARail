# -*- coding: utf-8 -*-
"""从事故卡生成需人工复核的信息告知草稿，不生成调度动作。"""
import time

from railway_agent.prompts.prompt_loader import PromptLoader

from .contracts import BaseDispatchSkill, DispatchSkillOutput


_DN = PromptLoader.get_prompt("dispatch_notice")
_DN_AUD = _DN["skill_audience_labels"]
_DN_AUD_DEFAULT = _DN["skill_audience_default"]
_DN_TEMPLATE = _DN["skill_fact_notice_template"]


class GenerateDispatchNoticeSkill(BaseDispatchSkill):
    """仅告知事故卡记录；方案通知需要另行提供优化方案。"""
    name = "generate_dispatch_notice"

    def execute(self, train_ids, station_codes, delay_injection,
                optimization_objective="min_total_delay", **kwargs):
        start_time = time.time()
        accident_card = kwargs.get("accident_card")
        if not accident_card:
            return self._missing_accident_card()

        audience = kwargs.get("audience", "station")
        audience_label = _DN_AUD.get(audience, _DN_AUD_DEFAULT)
        location = (getattr(accident_card, "location_name", "")
                    or getattr(accident_card, "location_code", ""))
        duration = getattr(accident_card, "expected_duration", None)
        text = _DN_TEMPLATE.format(
            audience_label=audience_label,
            start_time=getattr(accident_card, "start_time", None) or "待补充",
            scene_category=getattr(accident_card, "scene_category", None) or "待补充",
            fault_type=getattr(accident_card, "fault_type", None) or "待补充",
            location=location or "待补充",
            expected_duration=f"{duration} 分钟" if duration is not None else "待补充",
            affected_trains=", ".join(getattr(accident_card, "affected_train_ids", None) or []) or "待补充",
        ).strip()
        result = {
            "success": True,
            "audience": audience,
            "audience_label": audience_label,
            "notice_text": text,
            "can_copy": True,
            "scene_category": getattr(accident_card, "scene_category", ""),
            "location": location,
        }
        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics=result,
            computation_time=time.time() - start_time, success=True,
            message="事故信息告知草稿生成完成，请人工复核", skill_name=self.name,
        )
