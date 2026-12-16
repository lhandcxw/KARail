# -*- coding: utf-8 -*-
"""分层知识路由：配置来源白名单、查询增强与文本相关性门控。"""
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


@dataclass
class KnowledgeRoute:
    """知识路由配置"""
    layer: str                       # 配置中的层级标识
    allowed_categories: List[str]    # 白名单：允许检索的知识类别
    blocked_categories: List[str]    # 黑名单：禁止检索的知识类别
    query_enhancements: List[str]    # 查询增强关键词
    relevance_threshold: float       # 相关性门控阈值 (0-1)
    fallback_order: List[str]        # 兜底路径优先级


ROUTE_CONFIG: Dict[str, KnowledgeRoute] = {
    layer: KnowledgeRoute(layer=layer, **values)
    for layer, values in DispatchEnvConfig.get("rag.routes").items()
}


class KnowledgeRouter:
    """按配置路由候选知识，并以文本匹配进行相关性门控。"""

    def __init__(self):
        self._route_config = ROUTE_CONFIG

    # ── 公共接口 ──────────────────────────────────────────────────────────

    def route(self, layer: str, query: str,
              accident_card: Optional[Dict] = None) -> Dict:
        """
        根据层级路由知识检索。

        Args:
            layer: rag.routes 中配置的层级标识
            query: 用户查询文本
            accident_card: 事故卡片（可选，用于提取结构化查询参数）

        Returns:
            {
                "route_config": KnowledgeRoute,
                "enhanced_query": str,       # 增强后的查询
                "relevance_query": str,      # 原查询及具体事故事实
                "category_filter": List[str], # 白名单类别
                "relevance_threshold": float,
            }
        """
        config = self._route_config.get(layer)
        if config is None:
            logger.warning(f"[KnowledgeRouter] 未知层级 '{layer}'，回退到L2配置")
            config = self._route_config["L2"]

        enhanced_query = self._enhance_query(query, config, accident_card)
        facts = []
        if accident_card and config.layer in ("L1", "L2"):
            facts = self._extract_card_params(accident_card, config.layer)

        return {
            "route_config": config,
            "enhanced_query": enhanced_query,
            "relevance_query": " ".join([query, *facts]),
            "category_filter": config.allowed_categories,
            "blocked_categories": config.blocked_categories,
            "relevance_threshold": config.relevance_threshold,
        }

    # ── 查询增强 ──────────────────────────────────────────────────────────

    def _enhance_query(self, query: str, config: KnowledgeRoute,
                       accident_card: Optional[Dict] = None) -> str:
        """追加配置关键词及卡片参数，用于候选召回。"""
        parts = [query]

        # 追加层级特定关键词
        for kw in config.query_enhancements[:3]:  # 最多3个，控制查询长度
            if kw not in query:
                parts.append(kw)

        # 追加事故卡片结构化参数
        if accident_card:
            card_params = self._extract_card_params(accident_card, config.layer)
            parts.extend(card_params)

        return " ".join(parts)

    def _extract_card_params(self, card: Dict, layer: str) -> List[str]:
        """从事故卡片提取结构化查询参数"""
        params = []
        if layer == "L1":
            fault = card.get("fault_type", "")
            scene = card.get("scene_category", "")
            if fault and fault != "未知":
                params.append(fault)
            if scene:
                params.append(scene)
        elif layer == "L2":
            scene = card.get("scene_category", "")
            affected = len(card.get("affected_train_ids") or [])
            delay = card.get("expected_duration", 0)
            station = card.get("location_code", "")
            if scene:
                params.append(scene)
            if affected > 0:
                params.append(f"{affected}列车")
            if isinstance(delay, (int, float)) and not isinstance(delay, bool) and delay > 0:
                params.append(f"{delay}分钟延误")
            if station:
                params.append(station)
        elif layer == "L4":
            # L4需要提取约束类型相关的参数
            params.append("调度方案")
            params.append("合规检查")
        return params

    # ── 文本相关性门控 ─────────────────────────────────────────────────

    def check_relevance(self, content: str, query: str,
                        threshold: float = 0.5) -> Tuple[bool, float]:
        """
        相关性门控: 评估检索内容与查询的相关性。
        使用多层次文本匹配（中文优化）:
          1. 子串匹配: query片段是否在content中出现
          2. 字符Bigram重叠: 中文双字词命中率
          3. 关键词命中: 空格分隔的关键词重叠
        """
        if not content or not query:
            return False, 0.0

        q = query.lower().strip()
        c = content.lower().strip()

        # 1. 子串匹配（最重要——query片段出现在content中即强相关）
        # 拆分query为片段: "求解器选择 临时限速" → ["求解器选择", "临时限速"]
        substrings = q.split()
        # 也尝试按常见分隔符拆分中文
        if len(substrings) <= 1:
            # Chinese text: take 2-4 char windows as substrings
            substrings = [q[i:i+j] for j in [2, 3, 4] for i in range(len(q)-j+1)]
            substrings = substrings[:20]  # limit

        substr_hits = 0
        for sub in substrings:
            if len(sub) >= 2 and sub in c:
                substr_hits += 1
        substr_score = substr_hits / max(1, len(substrings))

        # 2. 字符Bigram重叠（中文友好）
        def get_bigrams(text):
            bigrams = set()
            for i in range(len(text) - 1):
                bigrams.add(text[i:i+2])
            return bigrams

        q_bigrams = get_bigrams(q)
        c_bigrams = get_bigrams(c)
        bigram_overlap = len(q_bigrams & c_bigrams) / max(1, len(q_bigrams))
        bigram_score = min(1.0, bigram_overlap * 2.0)  # scale up

        # 3. 空格分隔关键词命中
        q_words = set(w for w in q.split() if len(w) >= 2)
        c_words = set(w for w in c.split() if len(w) >= 2)
        word_score = len(q_words & c_words) / max(1, len(q_words)) if q_words else 0.0

        # 综合评分: 子串匹配权重最高
        score = 0.5 * substr_score + 0.3 * bigram_score + 0.2 * word_score

        return score >= threshold, score

    # ── 检索兜底 ───────────────────────────────────────────────────────

    def get_fallback_strategy(self, layer: str,
                              retrieval_failed: bool = False) -> Dict:
        """检索失败时返回独立推理标记，否则返回配置中的兜底来源。"""
        config = self._route_config.get(layer)
        if config is None:
            return {"strategy": "llm_only", "message": "无可用配置"}

        if retrieval_failed or not config.fallback_order:
            return {
                "strategy": "llm_only",
                "message": f"知识检索不可用，回退到LLM独立推理",
                "fallback_reason": "retrieval_failed"
            }

        return {
            "strategy": "retry_with_fallback",
            "message": f"主路径检索不足，尝试兜底源: {config.fallback_order[1:]}",
            "fallback_sources": config.fallback_order[1:],  # 跳过已尝试的
        }

    @staticmethod
    def filter_by_category(results: List[Dict],
                           allowed: List[str],
                           blocked: List[str]) -> List[Dict]:
        """按类别白/黑名单过滤检索结果"""
        filtered = []
        for r in results:
            cat = r.get("category", "")
            if cat in blocked:
                continue
            if cat in allowed or not allowed:
                filtered.append(r)
        return filtered

    @staticmethod
    def filter_by_relevance(results: List[Dict],
                            query: str,
                            threshold: float = 0.5) -> List[Dict]:
        """相关性门控过滤——移除不相关内容"""
        router = KnowledgeRouter()
        relevant = []
        for r in results:
            content = r.get("content", "") or r.get("text", "")
            is_rel, score = router.check_relevance(content, query, threshold)
            if is_rel:
                r["relevance_score"] = score
                relevant.append(r)
            else:
                logger.debug(f"[RelevanceGate] 过滤: {r.get('title','')} (score={score:.2f})")
        return relevant
