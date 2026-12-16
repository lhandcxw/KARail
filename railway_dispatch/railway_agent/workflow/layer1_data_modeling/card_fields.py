"""L1 field normalization independent of the extraction backend and workflow."""
from datetime import datetime
import re

from config import STATION_CODE_MAP, STATION_NAME_MAP
from models.common_enums import FaultTypeCode, fault_code_to_label
from ._core import positive_duration, text_duration_minutes


def _explicit_event_time(user_input):
    """仅补齐唯一的完整日期与时刻；不推断相对时间或多时间输入。"""
    matches = list(re.finditer(
        r'(?<!\d)(\d{4})(?:年|-)(\d{1,2})(?:月|-)(\d{1,2})(?:日\s*|[ T])'
        r'(\d{1,2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})?(?![\d:])', user_input))
    clocks = re.findall(r'(?<![\d+-])\d{1,2}:\d{2}(?::\d{2})?(?!\d)', user_input)
    if len(matches) != 1 or len(clocks) != 1:
        return None
    year, month, day, hour, minute, second, zone = matches[0].groups()
    try:
        value = f'{int(year):04d}-{int(month):02d}-{int(day):02d}T{int(hour):02d}:{int(minute):02d}:{int(second or 0):02d}{zone or ""}'
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None


def _supported_fault_type(raw_fault, user_input):
    """仅保留输入明确提供的具体类型；规则回退和模型字段使用同一证据条件。"""
    explicit_faults = []
    text_lower = user_input.lower()
    for code in FaultTypeCode:
        if code == FaultTypeCode.UNKNOWN:
            continue
        label = fault_code_to_label(code.value)
        code_in_input = re.search(r'(?<![a-z_])' + re.escape(code.value) + r'(?![a-z_])', text_lower)
        if label in user_input or code_in_input:
            explicit_faults.append(label)
    for label in ('道岔故障', '线路故障'):
        if label in user_input:
            explicit_faults.append(label)
    # 场景/处置类型与具体原因分别记录，例如“大风临时限速”原因是大风。
    specific_faults = [label for label in explicit_faults if label not in {'临时限速', '区间封锁', '突发故障'}]
    if specific_faults:
        explicit_faults = specific_faults
    supported_label = fault_code_to_label(raw_fault) if isinstance(raw_fault, str) else ''
    if supported_label in explicit_faults:
        return supported_label
    if len(explicit_faults) == 1:
        return explicit_faults[0]
    if isinstance(raw_fault, str) and raw_fault not in ('', '未知', '待确认', 'UNKNOWN', 'unknown') and raw_fault.lower() in text_lower:
        return raw_fault
    return '未知'


_FIELD_ALIASES = {
    # 故障类型
    "incident_type": "fault_type",
    "cause": "fault_type",
    # 延误时间
    "estimated_delay_minutes": "expected_duration",
    "delay_minutes": "expected_duration",
    "expected_delay_minutes": "expected_duration",
    "estimated_impact_duration_minutes": "expected_duration",
    "fault_report_time": "start_time",
    # 车次
    "train_number": "_train_id_single",
    "train_id": "_train_id_single",
    # 位置 (v2 多种字段名)
    "station_interval": "_station_interval",
    "line_section": "_station_interval",
    "incident_location": "_station_interval",
    "current_location": "_station_interval",
    "location_name_llm": "location_name",
    "location_code_llm": "location_code",
    # 单站字段 (微调模型常用: station/node/node_station/location 表示单站)
    "station": "_single_station",
    "node": "_single_station",
    "node_station": "_single_station",
    "location": "_single_station",
    # 场景类型
    "incident_category": "scene_category",
    "event_type": "scene_category",
    # 范围
    "scope": "is_in_scope_raw",
    "is_in_scope_flag": "is_in_scope_raw",
}

_SECTION_PATTERNS = [
    r'([A-Z]{3})[－\-至到]\s*([A-Z]{3})(?:区间|段)?',
    r'([^与和－\-]{2,})[－\-到至]\s*([^与和－\-]{2,})(?:站|线路所|区间|段)?',
    r'([^与和－\-]{2,})[与和]\s*([^与和－\-]{2,})(?:站|线路所)?(?:之间)?',
]


def _normalize_containers(acc_card_data):
    # expected_duration: list → 取第一个值; dict → 提取数值
    dur = acc_card_data.get("expected_duration")
    if isinstance(dur, list) and len(dur) > 0:
        acc_card_data["expected_duration"] = dur[0]
    elif isinstance(dur, dict):
        for v in dur.values():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                acc_card_data["expected_duration"] = v
                break
    # fault_type: list → 取第一个
    ft = acc_card_data.get("fault_type")
    if isinstance(ft, list) and len(ft) > 0:
        acc_card_data["fault_type"] = ft[0]
    # affected_section: dict → 提取 start_station-end_station
    af = acc_card_data.get("affected_section")
    if isinstance(af, dict):
        s1 = af.get("start_station", "")
        s2 = af.get("end_station", "")
        if s1 and s2:
            acc_card_data["affected_section"] = f"{s1}-{s2}"
        else:
            acc_card_data["affected_section"] = ""


def _apply_aliases(acc_card_data):
    for old_key, new_key in _FIELD_ALIASES.items():
        if old_key in acc_card_data and not acc_card_data.get(new_key):
            val = acc_card_data[old_key]
            if new_key == "_train_id_single" and isinstance(val, str):
                if not acc_card_data.get("affected_train_ids"):
                    acc_card_data["affected_train_ids"] = [val]
            elif new_key == "_station_interval" and isinstance(val, str):
                # 解析各种位置格式:
                #   站码: "XSD-BDD", "XSD到BDD"
                #   中文: "涿州东—高碑店东", "保定东—定州东区间"
                #   混合: "邢台东—邯郸东区间"
                if not acc_card_data.get("location_name"):
                    acc_card_data["location_name"] = val
                # 方法1: 站码格式 XSD-BDD
                _sec_match = re.search(r'([A-Z]{3})[－\-—到至]\s*([A-Z]{3})', val)
                if _sec_match:
                    first, second = _sec_match.groups()
                    acc_card_data["affected_section"] = f"{first}-{second}"
                    acc_card_data["location_type"] = "station" if first == second else "section"
                    acc_card_data["location_code"] = first if first == second else f"{first}-{second}"
                    if first == second and first in STATION_NAME_MAP:
                        acc_card_data["location_name"] = STATION_NAME_MAP[first]
                else:
                    # 方法2: 中文站名格式 "涿州东—高碑店东" 或 "涿州东到高碑店东"
                    _cn_match = re.search(r'(.{2,6}(?:站|线路所|东|西|南|北)?)[－\-—到至]\s*(.{2,6}(?:站|线路所|东|西|南|北)?)(?:区间|段)?', val)
                    if _cn_match:
                        s1 = _cn_match.group(1).rstrip('站').strip()
                        s2 = _cn_match.group(2).rstrip('站').strip()
                        code1, code2 = None, None
                        for sname, code in STATION_CODE_MAP.items():
                            if s1 in sname or sname in s1:
                                code1 = code; break
                        for sname, code in STATION_CODE_MAP.items():
                            if s2 in sname or sname in s2:
                                code2 = code; break
                        if code1 and code2 and code1 != code2:
                            acc_card_data["location_code"] = f"{code1}-{code2}"
                            acc_card_data["location_type"] = "section"
                            acc_card_data["affected_section"] = acc_card_data["location_code"]
            elif new_key == "_single_station" and isinstance(val, str):
                # 解析单站字段: "HDD节点", "DJK", "GBD节点", "石家庄南节点"
                if not acc_card_data.get("location_code"):
                    # 清理后缀
                    clean = val.strip().rstrip('节点').rstrip('站').strip()
                    # 方法1: 3字母站码
                    if not clean:
                        continue
                    if clean in STATION_NAME_MAP:
                        acc_card_data["location_code"] = clean
                        acc_card_data["location_name"] = STATION_NAME_MAP[clean]
                        acc_card_data["location_type"] = "station"
                        acc_card_data["affected_section"] = f"{clean}-{clean}"
                    else:
                        # 方法2: 中文站名匹配
                        for sname, code in STATION_CODE_MAP.items():
                            if clean in sname or sname in clean:
                                acc_card_data["location_code"] = code
                                acc_card_data["location_name"] = sname
                                acc_card_data["location_type"] = "station"
                                acc_card_data["affected_section"] = f"{code}-{code}"
                                break
            elif new_key == "is_in_scope_raw":
                if isinstance(val, bool):
                    acc_card_data["_is_in_scope_llm"] = val
            else:
                acc_card_data[new_key] = val


def _complete_location(acc_card_data):
    # 已有合法单站编码时也补齐名称；不能因编码先出现而忽略location别名。
    code = acc_card_data.get("location_code")
    if code in STATION_NAME_MAP and not acc_card_data.get("location_name"):
        acc_card_data["location_name"] = STATION_NAME_MAP[code]
        acc_card_data["location_type"] = "station"
        acc_card_data["affected_section"] = f"{code}-{code}"

    # 处理 v2 嵌套 location 对象: {"station_from": "保定东", "station_to": "定州东"}
    if not acc_card_data.get("location_code") and isinstance(acc_card_data.get("location"), dict):
        loc = acc_card_data["location"]
        s1 = loc.get("station_from", ""); s2 = loc.get("station_to", "")
        if s1 and s2:
            code1, code2 = None, None
            for sname, code in STATION_CODE_MAP.items():
                if s1 in sname or sname in s1: code1 = code; break
            for sname, code in STATION_CODE_MAP.items():
                if s2 in sname or sname in s2: code2 = code; break
            if code1 and code2 and code1 != code2:
                acc_card_data["location_code"] = f"{code1}-{code2}"
                acc_card_data["location_type"] = "section"
                acc_card_data["affected_section"] = acc_card_data["location_code"]
                acc_card_data["location_name"] = f"{s1}-{s2}"


def _apply_scene_evidence(acc_card_data, user_input):
    # 提取列车号
    if not acc_card_data.get("affected_train_ids"):
        train_match = re.search(r'([GCDZ]\d+)', user_input)
        if train_match:
            acc_card_data["affected_train_ids"] = [train_match.group(1)]

    # 具体故障原因须有输入依据；“故障”不等于设备/信号故障，“雨”不等于暴雨。
    acc_card_data['fault_type'] = _supported_fault_type(acc_card_data.get('fault_type'), user_input)

    # 归一化场景类别
    raw_scene = acc_card_data.get("scene_category", "")
    if "中断" in str(raw_scene) or "封锁" in str(raw_scene):
        acc_card_data["scene_category"] = "区间封锁"

    # 输入只有一种明确事件类别时，不能保留模型给出的另一种已知类别。
    explicit_scenes = set()
    if '封锁' in user_input or '行车中断' in user_input:
        explicit_scenes.add('区间封锁')
    if '限速' in user_input:
        explicit_scenes.add('临时限速')
    if '故障' in user_input:
        explicit_scenes.add('突发故障')
    if len(explicit_scenes) == 1:
        acc_card_data['scene_category'] = next(iter(explicit_scenes))

    # 模型类别超出项目三类时，只依据用户明确的事件关键词归一化。
    # 不用晚点分钟数推断故障类型，也不改写原始用户输入。
    if acc_card_data.get("scene_category") not in {"临时限速", "突发故障", "区间封锁"}:
        if "封锁" in user_input or "行车中断" in user_input:
            acc_card_data["scene_category"] = "区间封锁"
        elif "限速" in user_input:
            acc_card_data["scene_category"] = "临时限速"
        elif "故障" in user_input:
            acc_card_data["scene_category"] = "突发故障"
        elif (acc_card_data.get("fault_type") in {
                fault_code_to_label(FaultTypeCode.WIND.value),
                fault_code_to_label(FaultTypeCode.RAINSTORM.value),
                fault_code_to_label(FaultTypeCode.SNOW.value)}
              and re.search(r'(?:延误|晚点)', user_input)
              and acc_card_data.get("expected_duration") is not None):
            # A RAG procedure ID (e.g. HSR_STRONG_WIND) is not a scene enum.
            # The cause has already been grounded in the user's text above.
            # Use the existing weather-delay category; no speed/wind threshold
            # or physical restriction duration is invented from delay minutes.
            acc_card_data["scene_category"] = "临时限速"

    # 推断场景类别
    if not acc_card_data.get("scene_category"):
        if "封锁" in user_input:
            acc_card_data["scene_category"] = "区间封锁"
        elif any(kw in user_input for kw in ["风", "雨", "雪", "限速", "天气", "暴雪", "大风", "暴雨", "冰雪"]):
            acc_card_data["scene_category"] = "临时限速"
        else:
            acc_card_data["scene_category"] = "突发故障"


def _station_in(text):
    if text in STATION_NAME_MAP:
        return text, STATION_NAME_MAP[text]
    return next(((code, name) for name, code in STATION_CODE_MAP.items() if name in text),
                (None, None))


def location_fields(text):
    """Use the same ordered station and section rules for both extraction paths."""
    for pattern in _SECTION_PATTERNS:
        match = re.search(pattern, text)
        if match:
            first, origin = _station_in(match[1])
            second, destination = _station_in(match[2])
            if first and second and first != second:
                section = f"{first}-{second}"
                return dict(location_type="section", location_code=section,
                            location_name=f"{origin}-{destination}", affected_section=section)
    for name, code in STATION_CODE_MAP.items():
        if name in text:
            return dict(location_type="station", location_code=code, location_name=name,
                        affected_section=f"{code}-{code}")
    return {}


def normalize_card_fields(raw, text):
    """Write only top-level fields on a private copy. Leave extraction evidence intact."""
    fields = dict(raw)
    _normalize_containers(fields)
    _apply_aliases(fields)
    _complete_location(fields)
    _apply_scene_evidence(fields, text)
    if not fields.get("location_code") and not fields.get("location_name"):
        fields.update(location_fields(text))
    duration = positive_duration(fields.get("expected_duration"))
    fields["expected_duration"] = duration if duration is not None else text_duration_minutes(text)
    return fields
