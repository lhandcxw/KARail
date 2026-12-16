# -*- coding: utf-8 -*-
"""
跨层共享的案例检索 / 场景指纹服务（Case Retriever）

说明：历史标称「L4 案例检索器」，实际消费方含 L2 类案检索（query_similar_cases 工具）与
engine/case_manager（build_scenario_fingerprint 委托）；物理迁移至中立包列下一迭代。

职责：
  1. 基于场景指纹的相似性匹配
  2. 支持精确匹配 + 数值归一化差异 + 位置邻近度
  3. 按效用分排序，返回Top-K案例
  4. 格式化案例提示供LLM使用

设计原则：
  - 纯计算，无LLM调用，确保检索速度
  - 与CaseManager共享存储格式
  - 检索结果可直接注入L2 Agent prompt
"""

import os
import json
import logging
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

L4_CASES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "knowledge", "l4_cases"
)
CASES_SUBDIR = os.path.join(L4_CASES_DIR, "cases")
INDEX_FILE = os.path.join(L4_CASES_DIR, "index.json")


def build_scenario_fingerprint(accident_card: Any) -> Dict[str, Any]:
    """
    从事故卡片构建场景指纹（CaseRetriever/CaseManager 共享入口）。

    统一处理 Pydantic 模型 / dict / 普通对象三种输入格式，
    输出标准化指纹字典，消除两处重复实现。
    """
    # 统一转换为 dict
    if hasattr(accident_card, "model_dump"):
        card = accident_card.model_dump()
    elif hasattr(accident_card, "dict"):
        card = accident_card.dict()
    elif isinstance(accident_card, dict):
        card = accident_card
    elif hasattr(accident_card, "__dict__"):
        card = {k: v for k, v in accident_card.__dict__.items() if not k.startswith("_")}
    else:
        card = {}

    # 时间分段
    hour = None
    start_time = card.get("start_time")
    if start_time and isinstance(start_time, str):
        try:
            hour = datetime.fromisoformat(start_time.replace("Z", "+00:00")).hour
        except Exception:
            pass
    elif hasattr(start_time, "hour"):
        hour = start_time.hour

    time_of_day = "unknown"
    if hour is not None:
        if 6 <= hour < 10:
            time_of_day = "morning"
        elif 10 <= hour < 14:
            time_of_day = "noon"
        elif 14 <= hour < 18:
            time_of_day = "afternoon"
        elif 18 <= hour < 22:
            time_of_day = "evening"
        else:
            time_of_day = "night"

    is_peak = False
    if hour is not None:
        is_peak = (8 <= hour < 10) or (14 <= hour < 16)

    duration = card.get("expected_duration", 0) or 0
    affected = len(card.get("affected_train_ids", []))

    severity = "minor"
    if duration > 60 or affected > 20:
        severity = "critical"
    elif duration > 30 or affected > 10:
        severity = "major"
    elif duration > 15 or affected > 5:
        severity = "medium"

    return {
        "scene_category": card.get("scene_category", "未知"),
        "fault_type": card.get("fault_type", "未知"),
        "location_code": card.get("location_code", ""),
        "location_name": card.get("location_name", ""),
        "affected_section": card.get("affected_section", ""),
        "expected_duration_minutes": duration,
        "affected_train_count": affected,
        "time_of_day": time_of_day,
        "is_peak": is_peak,
        "severity": severity,
    }


class CaseRetriever:
    """
    L4案例检索器
    基于场景指纹的相似性匹配 + 效用排序
    """

    # 场景特征权重（用于相似度计算）
    FINGERPRINT_WEIGHTS = {
        "scene_category": 0.25,      # 场景类型最重要
        "fault_type": 0.20,          # 故障类型次重要
        "location_code": 0.20,       # 位置很重要
        "expected_duration_minutes": 0.15,
        "affected_train_count": 0.10,
        "time_of_day": 0.05,
        "is_peak": 0.05
    }

    # 京广高铁车站顺序（用于位置邻近度计算）
    STATION_ORDER = [
        "BJX", "DJK", "ZBD", "GBD", "XSD", "BDD", "DZD", "ZDJ", "SJP", "GYX", "XTD", "HDD", "AYD"
    ]

    def __init__(self, cases_dir: Optional[str] = None, index_file: Optional[str] = None):
        self.cases_dir = cases_dir or CASES_SUBDIR
        self.index_file = index_file or (
            os.path.join(os.path.dirname(os.path.abspath(self.cases_dir)), "index.json")
            if cases_dir else INDEX_FILE)

    # ---------- 相似度计算 ----------

    def calculate_similarity(
        self,
        query_fp: Dict[str, Any],
        case_fp: Dict[str, Any]
    ) -> float:
        """
        计算场景指纹相似度（0-1）
        混合：精确匹配 + 数值归一化差异 + 位置邻近度
        """
        score = 0.0
        total_weight = 0.0

        for field, weight in self.FINGERPRINT_WEIGHTS.items():
            qv = query_fp.get(field)
            cv = case_fp.get(field)

            if qv is None or cv is None:
                continue

            total_weight += weight

            # 字符串/类别：精确匹配
            if isinstance(qv, str):
                if qv == cv:
                    score += weight * 1.0
                elif field == "location_code":
                    score += weight * self._location_similarity(qv, cv)
                else:
                    score += weight * 0.0
            # bool 是 int 的子类，精确匹配必须先于数值分支。
            elif isinstance(qv, bool):
                score += weight * (1.0 if qv == cv else 0.0)
            # 数值：归一化差异衰减
            elif isinstance(qv, (int, float)):
                sim = self._numeric_similarity(field, qv, cv)
                score += weight * sim

        return score / total_weight if total_weight > 0 else 0.0

    def _location_similarity(self, loc_a: str, loc_b: str) -> float:
        """位置相似度：相同车站/区间算高匹配，相邻算部分匹配"""
        if loc_a == loc_b:
            return 1.0

        # 解析区间或车站
        stations_a = set(loc_a.split("-")) if "-" in loc_a else {loc_a}
        stations_b = set(loc_b.split("-")) if "-" in loc_b else {loc_b}

        # 有共同车站
        common = stations_a & stations_b
        if common:
            return 0.7

        # 检查是否相邻
        for sa in stations_a:
            for sb in stations_b:
                try:
                    idx_a = self.STATION_ORDER.index(sa)
                    idx_b = self.STATION_ORDER.index(sb)
                    if abs(idx_a - idx_b) <= 2:
                        return 0.4
                except ValueError:
                    continue
        return 0.0

    def _numeric_similarity(self, field: str, qv: float, cv: float) -> float:
        """数值相似度：根据字段类型使用不同衰减策略"""
        if field == "expected_duration_minutes":
            # 持续时间：差异差异<20%算高相似
            diff_ratio = abs(qv - cv) / max(qv, 1)
            return max(0, 1 - diff_ratio * 2)
        elif field == "affected_train_count":
            # 受影响列车数：差异差异<3列算高相似
            diff = abs(qv - cv)
            return max(0, 1 - diff / 5)
        else:
            diff_ratio = abs(qv - cv) / max(qv, 1)
            return max(0, 1 - diff_ratio)

    # ---------- 检索接口 ----------

    def retrieve_similar_cases(
        self,
        accident_card: Any,
        top_k: int = 3,
        min_similarity: float = 0.5,
        require_same_scene: bool = True
    ) -> List[Dict[str, Any]]:
        """
        检索相似历史案例

        Args:
            accident_card: L1提取的事故卡片（Pydantic模型或字典）
            top_k: 返回案例数
            min_similarity: 最小相似度门槛
            require_same_scene: 是否要求场景类型一致

        Returns:
            List[Dict]: 相似案例列表（含 similarity_score, utility_score）
        """
        query_fp = self._build_fingerprint(accident_card)
        cases = self._load_all_cases()

        scored = []
        for case in cases:
            if case.get("status") != "active":
                continue

            case_fp = case.get("scenario_fingerprint", {})

            # 强制场景类型一致（可配置）
            if require_same_scene:
                if query_fp.get("scene_category") != case_fp.get("scene_category"):
                    continue

            sim = self.calculate_similarity(query_fp, case_fp)
            if sim >= min_similarity:
                scored.append({
                    "case": case,
                    "similarity": round(sim, 3),
                    "utility": case.get("utility_score", 0)
                })

        # 排序：相似度优先，效用次之
        scored.sort(key=lambda x: (x["similarity"], x["utility"]), reverse=True)

        # 更新访问计数
        for item in scored[:top_k]:
            self._increment_access_count(item["case"]["case_id"])

        return scored[:top_k]

    def _build_fingerprint(self, accident_card: Any) -> Dict[str, Any]:
        """从事故卡片构建查询指纹（委托给共享函数）"""
        return build_scenario_fingerprint(accident_card)

    # ---------- 格式化提示 ----------

    def format_case_hints(self, similar_cases: List[Dict[str, Any]], max_cases: int = 2) -> str:
        """
        将相似案例格式化为LLM提示文本
        控制token长度，只保留核心决策信息
        """
        if not similar_cases:
            return ""

        lines = ["\n" + "=" * 50]
        lines.append("【历史相似案例参考】")
        lines.append("以下是与当前场景相似的历史调度案例，供决策参考：")

        for i, item in enumerate(similar_cases[:max_cases], 1):
            case = item["case"]
            fp = case["scenario_fingerprint"]
            outcome = case["outcome"]["metrics"]
            decision = case["decision_trace"]

            lines.append(f"\n[案例{i}] 相似度: {item['similarity']*100:.0f}% | 效用分: {item['utility']:.2f}")
            lines.append(f"  场景: {fp['scene_category']} | {fp['fault_type']} | {fp['location_name'] or fp['location_code']}")
            lines.append(f"  规模: {fp['affected_train_count']}列列车 | 预计持续{fp['expected_duration_minutes']}分钟")
            lines.append(f"  历史决策: 使用{decision['selected_solver']}，目标{decision['optimization_objective']}")
            on_time = outcome.get('on_time_rate', 0.0)
            on_time_str = f"{on_time*100:.0f}%" if on_time is not None else "未知"
            lines.append(f"  历史效果: 总延误{outcome.get('total_delay_minutes', 0)}分 | 最大延误{outcome.get('max_delay_minutes', 0)}分 | 准点率{on_time_str}")
            reasoning = decision.get("l2_reasoning", "")
            if reasoning:
                lines.append(f"  历史理由: {reasoning[:120]}...")

        lines.append("\n【注意】历史案例仅供参考，当前场景可能有差异，请结合实时信息综合判断。")
        lines.append("=" * 50 + "\n")

        return "\n".join(lines)

    # ---------- 数据加载 ----------

    def _load_all_cases(self, active_only: bool = True) -> List[Dict[str, Any]]:
        """从所有 JSONL 文件加载完整案例"""
        cases = []
        if not os.path.exists(self.cases_dir):
            return cases

        # 如果只需active案例，先加载索引获取已删除的case_id集合
        deleted_ids = set()
        if active_only and os.path.exists(self.index_file):
            try:
                with open(self.index_file, "r", encoding="utf-8") as f:
                    index = json.load(f)
                for c in index.get("cases", []):
                    if c.get("status") == "deleted":
                        deleted_ids.add(c["case_id"])
            except Exception:
                pass

        for root, _, files in os.walk(self.cases_dir):
            for filename in files:
                if not filename.endswith(".jsonl"):
                    continue
                filepath = os.path.join(root, filename)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                case = json.loads(line)
                                if active_only:
                                    if case.get("status") != "active":
                                        continue
                                    if case.get("case_id") in deleted_ids:
                                        continue
                                cases.append(case)
                            except json.JSONDecodeError:
                                continue
                except Exception as e:
                    logger.warning(f"[CaseRetriever] 加载案例文件失败 {filepath}: {e}")
        return cases

    def _increment_access_count(self, case_id: str):
        """增加案例访问计数（修改索引中的计数，不修改完整案例文件）"""
        try:
            if not os.path.exists(self.index_file):
                return
            with open(self.index_file, "r", encoding="utf-8") as f:
                index = json.load(f)
            for c in index.get("cases", []):
                if c.get("case_id") == case_id:
                    c["access_count"] = c.get("access_count", 0) + 1
                    c["last_accessed"] = datetime.now().isoformat()
                    break
            with open(self.index_file, "w", encoding="utf-8") as f:
                json.dump(index, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------- 便捷方法 ----------

    def get_case_count(self) -> int:
        """获取实际可检索的完整有效案例数，不使用索引摘要计数。"""
        return len(self._load_all_cases(active_only=True))
