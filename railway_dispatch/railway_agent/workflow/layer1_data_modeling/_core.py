"""Shared L1 evidence, prompt and duration contracts."""
import logging
import math
import re
from typing import Any, Dict, List

from models.workflow_models import AccidentCard
from railway_agent.prompts.prompt_loader import PromptLoader

# Deterministic product dependency; experiment directories are no longer imported.
from railway_agent.grounding.incident_card import Knowledge, apply_grounding, FIELDS as RAW_FIELDS
_KNOWLEDGE_ADAPTER_AVAILABLE = True

logger = logging.getLogger("railway_agent.workflow.layer1_data_modeling")

# ── Exp6 E6-1（全模式默认开）: 矛盾信号检测 ──
# 判定语义与 experiments/exp6/exploratory/e6_1_propagation_ablation/run_ablation.py
# (detect_conflict) 对齐：卡片中持续时长候选 ≥2 份互不一致，或原文明确给出两份不同时长。
# 仅以"事实性不一致"触发（数值互不相同），不依赖宽泛关键词，保证正常输入 0 误伤。
_DURATION_ALIAS_KEYS = (
    "expected_duration", "duration_minutes", "duration", "duration_seconds",
    "delay_minutes", "expected_delay_minutes", "estimated_delay_minutes", "estimated_impact_duration_minutes",
)
_CONFLICT_DURATION_FLAG = "conflicting_duration"
# L1 澄清文案单一权威源 templates.yaml l1_fact_extraction.clarify_texts；缺名降级空串+告警
_CLARIFY = {}
for _k, _v in ((PromptLoader.get_prompt("l1_fact_extraction") or {}).get("clarify_texts") or {}).items():
    if isinstance(_v, str):
        _CLARIFY[_k] = _v
    elif isinstance(_v, dict):
        _CLARIFY[_k] = {k2: v2 for k2, v2 in _v.items() if isinstance(v2, str)}
for _k, _sub in (("conflict_duration", None), ("missing_field_fallback", None),
                 ("missing_field_questions", ("列车号", "位置", "事件类型", "时间", "持续时间"))):
    if _sub is None:
        if not isinstance(_CLARIFY.get(_k), str):
            logger.warning(f"[L1] 模板缺 clarify_text: {_k}")
            _CLARIFY[_k] = ""
    else:
        if not isinstance(_CLARIFY.get(_k), dict):
            logger.warning(f"[L1] 模板缺 clarify_text 组: {_k}")
            _CLARIFY[_k] = {}
        for _sk in _sub:
            if not isinstance(_CLARIFY[_k].get(_sk), str):
                logger.warning(f"[L1] 模板缺 clarify_text: {_k}.{_sk}")
                _CLARIFY[_k][_sk] = ""
_CONFLICT_CLARIFY_QUESTION = _CLARIFY["conflict_duration"]
_FIELD_TO_QUESTION = _CLARIFY["missing_field_questions"]
_MISSING_FIELD_FALLBACK = _CLARIFY["missing_field_fallback"]
_CONTRADICT_DURATION_RE = re.compile(
    r'一份为?\s*(\d+)\s*分(?:钟)?.*?另一份为?\s*(\d+)\s*分(?:钟)?', re.S)


def positive_duration(value):
    """Reject coercions such as True -> 1 and durations that overflow in seconds."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 and math.isfinite(number * 60) else None


def _collect_duration_values(acc_card_data: Dict[str, Any]) -> List[float]:
    """Compare aliases in minutes before flattening lists or nested values."""
    values = []
    for key in _DURATION_ALIAS_KEYS:
        value = acc_card_data.get(key)
        if isinstance(value, dict):
            items = value.values()
        elif isinstance(value, (list, tuple, set)):
            items = value
        else:
            items = (value,)
        for item in items:
            number = positive_duration(item)
            if number is not None:
                values.append(number / 60 if key == 'duration_seconds' else number)
    return values


_CLOCK = re.compile(r'\d{1,2}\s*(?:时|点|[:：])\s*\d{1,2}\s*分(?!钟)')
_DELAY = re.compile(r'(?<![\d.+\-−])(?P<number>\d+(?:\.\d+)?)\s*'
                    r'(?P<unit>小时|分钟?|min)(?:\s*(?P<extra>\d+)\s*分钟?)?', re.I)


def text_duration_minutes(text):
    """Use explicit time units first, then the legacy unitless delay notation."""
    text = _CLOCK.sub(' ', text)
    match = _DELAY.search(text)
    if match:
        number = float(match['number'])
        if match['unit'] == '小时':
            number = number * 60 + float(match['extra'] or 0)
        return positive_duration(number)
    bare = re.search(r'(?:延误|晚点)\s*[:：]?\s*(\d+(?:\.\d+)?)(?![\d.:：]|\s*秒)', text)
    return positive_duration(bare[1]) if bare else None


def _text_duration_conflict(user_input: str) -> bool:
    """原文矛盾模式: '一份为X分钟，另一份为Y分钟' 且 X≠Y。"""
    if not user_input:
        return False
    m = _CONTRADICT_DURATION_RE.search(user_input)
    return bool(m) and int(m.group(1)) != int(m.group(2))


def _detect_duration_conflict(acc_card_data: Dict[str, Any], user_input: str) -> bool:
    """E6-1 检测：卡片 ≥2 份不同持续时长 或 原文两份不同时长 → 矛盾。"""
    distinct = {round(v, 2) for v in _collect_duration_values(acc_card_data or {})}
    if len(distinct) >= 2:
        return True
    return _text_duration_conflict(user_input)


def _set_conflict_state(card: AccidentCard) -> None:
    """E6-1 终态：矛盾置位时强制需澄清、禁止进入求解。调用方先确保 ambiguity_flags 含标志。"""
    card.is_complete = False
    card.task_type = "clarification_required"
    card.rescheduling_ready = False
    if not card.clarification_question:
        card.clarification_question = _CONFLICT_CLARIFY_QUESTION


# L1 System Prompt 从统一配置文件加载
L1_SYSTEM_PROMPT = PromptLoader.get_system_prompt("l1_fact_extraction")
