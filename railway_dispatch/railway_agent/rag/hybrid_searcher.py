# -*- coding: utf-8 -*-
"""
混合检索引擎 (Keyword + Vector Fusion)
=======================================
核心融合检索引擎，结合关键词匹配和语义向量检索，实现高精度知识库搜索。

架构:
  1. Query Analysis   — 分析查询特征，决定融合权重
  2. Keyword Search    — BM25/TF-IDF 关键词匹配 (高召回)
  3. Vector Search     — FAISS 语义相似度 (高精度)
  4. Cross-Reference   — 利用 cross_references.json 进行查询扩展
  5. Fusion & Rerank   — 加权融合 + 去重排序

融合权重 (动态调整):
  - 场景查询 ("大风限速处置"): 关键词 0.55 + 向量 0.45
  - 术语查询 ("CTC是什么"): 关键词 0.70 + 向量 0.30
  - 一般查询: 关键词 0.50 + 向量 0.50

使用方式:
    searcher = HybridSearcher()
    searcher.initialize(embedder, vector_store, knowledge_base)
    results = searcher.search("大风天气限速处置", top_k=5)
"""

import json
import logging
import math
import os
from collections import Counter
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# 查询分类器
# ------------------------------------------------------------------

class QueryAnalyzer:
    """
    查询特征分析器

    识别查询类型:
      - scenario_query: 包含场景关键词 ("限速", "封锁", "故障")
      - term_query: 包含术语 ("CTC", "LJK", "CTCS")
      - action_query: 包含动作词 ("如何", "怎么办", "处置")
      - code_query: 包含车站代码/车次 ("G1563", "SJP")
    """

    SCENARIO_KEYWORDS = {
        "限速", "封锁", "中断", "故障", "救援", "晚点", "延误",
        "大风", "暴雨", "冰雪", "接触网", "信号机", "道岔",
        "占用丢失", "红光带", "分相", "空调失效", "轴温",
        "火灾", "爆炸", "异物", "晃车", "碰撞"
    }

    TERM_KEYWORDS = {
        "CTC", "CTCS", "LKJ", "GYK", "TDCS", "RBC", "TCC",
        "ATP", "CIR", "GSM-R", "进路", "闭塞", "联锁",
        "列控", "调度集中", "自动闭塞", "半自动闭塞"
    }

    ACTION_KEYWORDS = {"如何", "怎么", "处理", "处置", "应对", "操作", "怎么办"}

    @classmethod
    def analyze(cls, query: str) -> Dict[str, Any]:
        """
        分析查询特征

        Returns:
            Dict: {
                "query_type": "scenario" | "term" | "action" | "general",
                "keyword_weight": 0.5~0.7,
                "vector_weight": 0.3~0.5,
                "use_cross_ref_expansion": bool,
                "requires_definition": bool
            }
        """
        query_lower = query.lower()

        # 计算各类匹配
        scenario_hits = sum(1 for kw in cls.SCENARIO_KEYWORDS if kw in query)
        term_hits = sum(1 for kw in cls.TERM_KEYWORDS if kw.lower() in query_lower)
        action_hits = sum(1 for kw in cls.ACTION_KEYWORDS if kw in query)

        # 判断类型
        if term_hits > scenario_hits and term_hits > action_hits:
            query_type = "term"
            weight_profile = "term"
            use_cross_ref = False
            requires_definition = True
        elif scenario_hits > 0:
            query_type = "scenario"
            # 场景词越多，越适合关键词匹配
            weight_profile = ("scenario_dense" if scenario_hits >= DispatchEnvConfig.get(
                "rag.hybrid.dense_scenario_min_hits") else "scenario")
            use_cross_ref = True
            requires_definition = False
        elif action_hits > 0:
            query_type = "action"
            weight_profile = "action"
            use_cross_ref = True
            requires_definition = False
        else:
            query_type = "general"
            weight_profile = "general"
            use_cross_ref = True
            requires_definition = False

        kw_weight, vec_weight = DispatchEnvConfig.get(f"rag.hybrid.weights.{weight_profile}")
        return {
            "query_type": query_type,
            "keyword_weight": kw_weight,
            "vector_weight": vec_weight,
            "use_cross_ref_expansion": use_cross_ref,
            "requires_definition": requires_definition,
            "scenario_hits": scenario_hits,
            "term_hits": term_hits,
            "action_hits": action_hits,
        }


# ------------------------------------------------------------------
# 关键词匹配器
# ------------------------------------------------------------------

class KeywordMatcher:
    """
    增强 TF-IDF 关键词匹配

    特性:
      - 中文分词 (jieba)
      - 2-gram/3-gram 字符级特征
      - 加权关键词 (标题匹配 > 关键词匹配 > 正文匹配)
      - 同义词扩展
    """

    # 铁路调度同义词映射
    SYNONYMS = {
        "大风": ["强风", "暴风", "狂风", "台风", "飓风", "侧风"],
        "暴雨": ["大雨", "强降雨", "降水", "雷雨"],
        "冰雪": ["暴雪", "大雪", "结冰", "冻雨", "降雪"],
        "限速": ["减速", "降速", "慢行", "限速运行"],
        "封锁": ["中断", "停用", "禁止通行", "封闭"],
        "故障": ["失效", "异常", "损坏", "失灵", "不良"],
        "延误": ["晚点", "迟到", "延迟"],
        "救援": ["应急", "抢险", "抢修", "应急处置"],
    }

    def __init__(self):
        self._jieba_loaded = False
        try:
            import jieba
            self._jieba = jieba
            self._jieba_loaded = True
        except ImportError:
            logger.warning("[KeywordMatcher] jieba 未安装, 使用字符级匹配")
            self._jieba = None

    def _tokenize(self, text: str) -> List[str]:
        """中文分词"""
        if self._jieba_loaded:
            return list(self._jieba.cut(text))
        else:
            # 字符级 n-gram
            tokens = []
            for n in [2, 3, 4]:
                tokens.extend(text[i:i + n] for i in range(len(text) - n + 1))
            tokens.extend(text)  # unigram
            return tokens

    def _expand_query(self, query: str) -> str:
        """同义词查询扩展"""
        expanded = [query]
        for keyword, synonyms in self.SYNONYMS.items():
            if keyword in query:
                expanded.extend(synonyms[:2])  # 取前2个同义词
        return " ".join(expanded)

    def compute_bm25(
        self,
        query: str,
        documents: List[Dict[str, Any]],
        doc_texts: List[str],
        k1: Optional[float] = None,
        b: Optional[float] = None
    ) -> List[float]:
        """
        计算 BM25 分数 (简化版)

        Args:
            query: 查询文本
            documents: 文档元数据列表 (含 keywords, title 等字段)
            doc_texts: 文档正文列表
            k1, b: BM25 参数

        Returns:
            List[float]: 每个文档的 BM25 分数 (0~1 归一化)
        """
        if not doc_texts:
            return []

        k1 = DispatchEnvConfig.get("rag.hybrid.bm25_k1") if k1 is None else k1
        b = DispatchEnvConfig.get("rag.hybrid.bm25_b") if b is None else b
        # 分词
        query_tokens = self._tokenize(self._expand_query(query))
        doc_tokens_list = [self._tokenize(text) for text in doc_texts]

        # 文档长度
        doc_lengths = np.array([len(tokens) for tokens in doc_tokens_list])
        avg_dl = doc_lengths.mean() if len(doc_lengths) > 0 else 1.0
        n_docs = len(doc_texts)

        # IDF 计算
        query_tf = Counter(query_tokens)
        scores = np.zeros(n_docs)

        for term, qtf in query_tf.items():
            # 文档频率
            df = sum(1 for tokens in doc_tokens_list if term in tokens)
            if df == 0:
                continue
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)

            for i, tokens in enumerate(doc_tokens_list):
                tf = tokens.count(term)
                if tf == 0:
                    continue
                dl = doc_lengths[i]
                # BM25 公式
                numerator = tf * (k1 + 1)
                denominator = tf + k1 * (1 - b + b * dl / avg_dl)
                scores[i] += idf * numerator / denominator

        # 关键词加权: 如果文档 keywords 匹配查询词，加分
        for i, doc in enumerate(documents):
            doc_keywords = doc.get("keywords", [])
            if isinstance(doc_keywords, str):
                doc_keywords = [doc_keywords]
            primary_kw = doc.get("primary_keywords", [])

            for qt in query_tokens:
                if qt in primary_kw:
                    scores[i] *= DispatchEnvConfig.get("rag.hybrid.primary_keyword_boost")
                elif qt in doc_keywords:
                    scores[i] *= DispatchEnvConfig.get("rag.hybrid.keyword_boost")

            # 标题匹配
            title = doc.get("title", doc.get("scene_name", ""))
            for qt in query_tokens:
                if qt in title and len(qt) >= 2:
                    scores[i] *= DispatchEnvConfig.get("rag.hybrid.title_boost")

        # 归一化
        if scores.max() > 0:
            scores = scores / scores.max()

        return scores.tolist()


# ------------------------------------------------------------------
# 交叉引用扩展器
# ------------------------------------------------------------------

class CrossReferenceExpander:
    """
    交叉引用查询扩展

    利用 cross_references.json 预计算的关联关系:
      - 场景 → 相关术语
      - 场景 → 相关法规
      - 术语 → 关联场景
      - 法规 → 应用场景
    """

    def __init__(self, cross_ref_path: str):
        self._cross_ref = {}
        self._loaded = False
        self._load(cross_ref_path)

    def _load(self, path: str):
        if not os.path.exists(path):
            logger.warning(f"[CrossRef] 文件不存在: {path}")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                self._cross_ref = json.load(f)
            self._loaded = True
            logger.info(f"[CrossRef] 加载完成: {path}")
        except Exception as e:
            logger.error(f"[CrossRef] 加载失败: {e}")

    def expand_query(
        self,
        query: str,
        scenario_hits: int = 0
    ) -> Dict[str, List[str]]:
        """
        扩展查询上下文

        Returns:
            Dict: {
                "related_terms": [...],
                "related_regulations": [...],
                "related_scenarios": [...],
                "context_text": "..."  # 可直接追加到查询的文本
            }
        """
        if not self._loaded:
            return {"context_text": ""}

        related_terms = []
        related_regulations = []
        related_scenarios = []

        by_scenario = self._cross_ref.get("by_scenario", {})
        by_term = self._cross_ref.get("by_term", {})

        # 匹配查询中的场景
        for scene_info in (by_scenario.values() if isinstance(by_scenario, dict) else by_scenario):
            scene_name = scene_info.get("scene_name", scene_info.get("name", ""))
            scene_keywords = scene_info.get("keywords", [])

            # 检查查询是否匹配此场景
            match = (
                (bool(scene_name) and scene_name in query)
                or any(kw in query for kw in scene_keywords)
            )
            if match:
                related_terms.extend(scene_info.get("primary_terms", [])[:3])
                related_regulations.extend(scene_info.get("core_regulations", [])[:3])
                for rel in scene_info.get("related_scenarios", [])[:2]:
                    related_scenarios.append(rel.get("scene_name", rel.get("name", "")))

        # 匹配查询中的术语
        for term_info in (by_term.values() if isinstance(by_term, dict) else by_term):
            term_name = term_info.get("term", "")
            if term_name and term_name in query:
                for scene_name in term_info.get("appears_in_scenarios", [])[:2]:
                    related_scenarios.append(scene_name)

        # 构建上下文文本
        parts = []
        if related_terms:
            parts.append(f"相关术语: {', '.join(related_terms)}")
        if related_regulations:
            parts.append(f"相关法规: {', '.join(related_regulations)}")
        if related_scenarios:
            parts.append(f"相关场景: {', '.join(related_scenarios)}")

        return {
            "related_terms": related_terms,
            "related_regulations": related_regulations,
            "related_scenarios": related_scenarios,
            "context_text": "; ".join(parts) if parts else "",
        }


# ------------------------------------------------------------------
# 混合检索引擎
# ------------------------------------------------------------------

class HybridSearcher:
    """
    混合检索引擎

    融合三条检索路径:
      1. 关键词匹配 (BM25 + 加权)
      2. 向量语义检索 (FAISS + BGE-M3)
      3. 交叉引用扩展

    使用方式:
        searcher = HybridSearcher()
        searcher.initialize(embedder, vector_stores, knowledge_docs)
        results = searcher.search("大风天气限速处置", top_k=5)
    """

    def __init__(self):
        self._embedder = None
        self._vector_stores: Dict[str, Any] = {}  # category → VectorStore
        self._documents: Dict[str, List[Dict]] = {}  # category → [doc]
        self._keyword_matcher = KeywordMatcher()
        self._cross_ref_expander: Optional[CrossReferenceExpander] = None
        self._initialized = False

    def initialize(
        self,
        embedder,
        vector_stores: Dict[str, Any],
        documents: Dict[str, List[Dict]],
        cross_ref_path: Optional[str] = None
    ):
        """
        初始化检索引擎

        Args:
            embedder: LocalEmbedder 实例
            vector_stores: {category_name: VectorStore, ...}
            documents: {category_name: [doc_dict, ...]}
            cross_ref_path: cross_references.json 路径
        """
        self._embedder = embedder
        self._vector_stores = vector_stores
        self._documents = documents

        if cross_ref_path:
            self._cross_ref_expander = CrossReferenceExpander(cross_ref_path)

        self._initialized = True
        total_docs = sum(len(docs) for docs in documents.values())
        logger.info(
            f"[HybridSearcher] 初始化完成: "
            f"categories={list(vector_stores.keys())}, "
            f"documents={total_docs}"
        )

    def search(
        self,
        query: str,
        top_k: int = 5,
        categories: Optional[List[str]] = None,
        min_score: Optional[float] = None,
        use_cross_ref: bool = True
    ) -> List[Dict[str, Any]]:
        """
        混合检索

        Args:
            query: 查询文本
            top_k: 返回数量
            categories: 限制检索的知识库分类 (None=全部)
            min_score: 最小相关性分数
            use_cross_ref: 是否启用交叉引用扩展

        Returns:
            List[Dict]: [{"score", "keyword_score", "vector_score", "doc", "source"}, ...]
        """
        if not self._initialized:
            logger.warning("[HybridSearcher] 未初始化")
            return []

        if not isinstance(query, str):
            raise ValueError("query 必须是字符串")
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
            raise ValueError("top_k 必须是非负整数")
        if not query.strip() or top_k == 0:
            return []

        min_score = DispatchEnvConfig.get("rag.hybrid.default_min_score") if min_score is None else min_score
        # 1. 查询分析
        qa = QueryAnalyzer.analyze(query)

        # 2. 交叉引用扩展
        expanded_query = query
        cross_ref_context = ""
        if use_cross_ref and self._cross_ref_expander and qa["use_cross_ref_expansion"]:
            expansion = self._cross_ref_expander.expand_query(query, qa["scenario_hits"])
            cross_ref_context = expansion.get("context_text", "")
            if cross_ref_context:
                expanded_query = f"{query} {cross_ref_context}"

        # 3. 确定检索范围
        target_categories = list(self._documents.keys()) if categories is None else categories

        # 4. 收集候选文档
        all_docs = []
        all_doc_texts = []
        all_doc_meta = []

        for cat in target_categories:
            docs = self._documents.get(cat, [])
            for doc in docs:
                all_doc_meta.append({**doc, "category": cat})
                # 构建检索文本: 标题 + 关键词 + 正文
                title = doc.get("title", doc.get("scene_name", doc.get("term", "")))
                keywords = " ".join(doc.get("keywords", []) if isinstance(doc.get("keywords"), list) else [])
                text = doc.get("text", "")
                all_doc_texts.append(f"{title} {keywords} {text}")
                all_docs.append(doc)

        if not all_docs:
            return []

        # 5. 关键词检索
        kw_scores = self._keyword_matcher.compute_bm25(
            query=query,
            documents=all_doc_meta,
            doc_texts=all_doc_texts
        )

        # 6. 向量检索
        query_vec = self._embedder.encode(expanded_query, normalize=True)

        vec_results = {}  # idx → score
        for cat in target_categories:
            store = self._vector_stores.get(cat)
            if store is None or store.size == 0:
                continue
            results = store.search(
                query_vec,
                top_k=max(top_k * DispatchEnvConfig.get("rag.hybrid.vector_candidate_multiplier"),
                          DispatchEnvConfig.get("rag.hybrid.vector_candidate_min_count")),
                min_score=DispatchEnvConfig.get("rag.hybrid.vector_min_score"))
            for r in results:
                doc_id = r["metadata"].get("id", "")
                # 找到对应文档索引
                for i, doc_meta in enumerate(all_doc_meta):
                    if doc_meta.get("category") == cat and doc_meta.get("id") == doc_id:
                        if i not in vec_results or r["score"] > vec_results[i]:
                            vec_results[i] = r["score"]
                        break

        # 7. 融合
        kw_weight = qa["keyword_weight"]
        vec_weight = qa["vector_weight"]

        fused = []
        for i in range(len(all_docs)):
            kw_score = kw_scores[i] if i < len(kw_scores) else 0.0
            vec_score = vec_results.get(i, 0.0)
            fused_score = kw_weight * kw_score + vec_weight * vec_score

            if fused_score >= min_score:
                fused.append({
                    "score": round(fused_score, 4),
                    "keyword_score": round(kw_score, 4),
                    "vector_score": round(vec_score, 4),
                    "doc": all_docs[i],
                    "source": all_doc_meta[i].get("category", "unknown"),
                    "query_type": qa["query_type"],
                })

        # 8. 排序
        fused.sort(key=lambda x: x["score"], reverse=True)

        # 9. 去重 (基于 doc id 或 文本相似度)
        seen_ids = set()
        deduped = []
        for item in fused:
            doc_id = item["doc"].get("id", item["doc"].get("scene_id", item["doc"].get("term_id", "")))
            if not doc_id:
                doc_id = item["doc"].get("text", "")[:50]  # fallback
            identity = (item["source"], doc_id)
            if identity not in seen_ids:
                seen_ids.add(identity)
                deduped.append(item)

        result = deduped[:top_k]

        logger.debug(
            f"[HybridSearcher] query='{query[:50]}...', "
            f"type={qa['query_type']}, "
            f"kw_weight={kw_weight}, vec_weight={vec_weight}, "
            f"candidates={len(fused)}, results={len(result)}"
        )

        return result

    def search_by_scene(
        self,
        scene_category: str,
        fault_type: str = "",
        location_hint: str = "",
        top_k: int = 5,
        layer: str = "L2"
    ) -> List[Dict[str, Any]]:
        """
        按场景搜索 (调度任务专用, v2: KnowledgeRouter分层路由)

        构建结构化查询并限制知识类别。

        Args:
            scene_category: 场景分类 (如 "临时限速")
            fault_type: 故障类型 (如 "大风")
            location_hint: 位置提示
            top_k: 返回数量
            layer: "L1"/"L2"/"L4" — 决定检索白名单

        Returns:
            混合检索结果（仅返回该层白名单内的类别）
        """
        from railway_agent.rag.knowledge_router import ROUTE_CONFIG

        config = ROUTE_CONFIG.get(layer, ROUTE_CONFIG["L2"])
        categories = config.allowed_categories
        blocked = config.blocked_categories

        query_parts = [scene_category]
        if fault_type:
            query_parts.append(fault_type)
        if location_hint:
            query_parts.append(location_hint)
        query = " ".join(query_parts)

        # 使用路由配置的类别白名单（而非硬编码全部三类）
        results = self.search(
            query=query,
            top_k=top_k,
            categories=categories if categories else ["operations", "l1_foundation", "l3_strategy"],
            min_score=DispatchEnvConfig.get("rag.hybrid.scene_min_score"),
            use_cross_ref=True
        )
        # 后过滤：移除黑名单类别
        if blocked:
            results = [r for r in results if r.get("source", "") not in blocked]
        return results

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------

    @property
    def is_initialized(self) -> bool:
        return self._initialized


# ------------------------------------------------------------------
# 全局单例
# ------------------------------------------------------------------

_hybrid_searcher: Optional[HybridSearcher] = None


def get_hybrid_searcher() -> HybridSearcher:
    global _hybrid_searcher
    if _hybrid_searcher is None:
        _hybrid_searcher = HybridSearcher()
    return _hybrid_searcher
