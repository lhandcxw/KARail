# -*- coding: utf-8 -*-
"""
领域知识RAG检索器 v4.0（重构版）

架构升级：
  - 四层知识库分层加载（L1术语/规章 → L2操作程序 → L3策略 → L4案例）
  - 三段式智能检索：术语消歧 → 场景匹配 → 法规加载
  - 基于索引关系的多跳检索（利用cross_references.json的语义网络）
  - Prompt注入长度控制（按需检索，非全量注入）

设计原则：
  - 向后兼容：保留原有operations/、rules/、reference/加载逻辑
  - 新索引打通：glossary.json / regulations_index.json / cross_references.json 正式接入
  - 检索可解释：每次检索返回完整的溯源链（术语→场景→法规）
"""

import logging
import os
from threading import Lock
from typing import Any, Dict, List, Optional

from config import DispatchEnvConfig
# Preserve original imports for library callers and previously stored objects.
from railway_agent.rag.knowledge_loader import (
    BASE_KNOWLEDGE_DIR, INDEXES_DIR, L1_FOUNDATION_DIR, L2_PROCEDURES_DIR,
    L3_STRATEGY_DIR, KnowledgeLoader,
)
from railway_agent.rag.keyword_retriever import ThreeStageRetriever, _validate_query

logger = logging.getLogger(__name__)


# ============== RAG检索器（统一接口） ==============

class RAGRetriever:
    """
    RAG检索器 v4.1 (Hybrid RAG)
    统一对外接口，内部使用 ThreeStageRetriever + HybridSearcher 双路融合
    """

    def __init__(self, knowledge_dir: Optional[str] = None, enable_hybrid: bool = True):
        self.knowledge_dir = knowledge_dir or BASE_KNOWLEDGE_DIR
        self._ensure_knowledge_dir()
        self.loader = KnowledgeLoader(self.knowledge_dir)
        self.retriever = ThreeStageRetriever(self.loader)
        self._hybrid_searcher = None
        self._hybrid_enabled = enable_hybrid
        self._hybrid_init_attempted = False
        self._hybrid_init_lock = Lock()

    def _ensure_knowledge_dir(self):
        if not os.path.exists(self.knowledge_dir):
            os.makedirs(self.knowledge_dir, exist_ok=True)

    def _init_hybrid_searcher(self):
        """延迟初始化 HybridSearcher"""
        with self._hybrid_init_lock:
            return self._load_hybrid_searcher()

    def _load_hybrid_searcher(self):
        if self._hybrid_init_attempted:
            return self._hybrid_searcher
        self._hybrid_init_attempted = True

        try:
            from railway_agent.rag.hybrid_searcher import HybridSearcher
            from railway_agent.rag.vector_store import VectorStore
            from railway_agent.rag.local_embedder import get_embedder, init_embedder

            embedder = get_embedder()
            if not embedder.is_initialized:
                if not init_embedder():
                    logger.warning("[RAGRetriever] 嵌入模型初始化失败, 混合检索不可用")
                    return None

            # 加载预计算的向量索引
            indexes_dir = os.path.join(self.knowledge_dir, "indexes", "embeddings")
            vector_stores = {}
            documents = {}
            identity = embedder.index_identity

            for category in ["operations", "l1_foundation", "l3_strategy", "rules", "l4_cases", "reference"]:
                index_path = os.path.join(indexes_dir, f"{category}.index")
                meta_path = os.path.join(indexes_dir, f"{category}.meta.json")

                if os.path.exists(index_path) and os.path.exists(meta_path):
                    store = VectorStore(dim=embedder.dim)
                    if store.load(index_path, meta_path, expected_identity=identity):
                        vector_stores[category] = store
                        documents[category] = store.metadata_snapshot()
                        logger.debug(f"[RAGRetriever] 加载 {category} 索引: {store.size} 条")

            if not vector_stores:
                logger.warning("[RAGRetriever] 未找到预计算索引, 运行 knowledge_indexer 生成")
                return None

            cross_ref_path = os.path.join(self.knowledge_dir, "indexes", "cross_references.json")
            searcher = HybridSearcher()
            searcher.initialize(
                embedder=embedder,
                vector_stores=vector_stores,
                documents=documents,
                cross_ref_path=cross_ref_path
            )
            self._hybrid_searcher = searcher
            logger.info(f"[RAGRetriever] 混合检索已启用: {len(vector_stores)} 个索引, "
                        f"{sum(s.size for s in vector_stores.values())} 条向量")
            return searcher
        except Exception as e:
            logger.warning(f"[RAGRetriever] 混合检索初始化失败: {e}")
            return None

    def retrieve(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """
        检索相关知识（v4.1: 关键词 + 向量混合检索）

        Returns:
            List[Dict]: 按分数排序的知识文档列表
        """
        # 路径1: 传统关键词三段式检索
        _validate_query(query, top_k)
        if top_k == 0 or not query.strip():
            return []
        result = self.retriever.retrieve(query, top_k=top_k)

        docs = []
        # 术语（优先级最高）
        for t in result.get("terms", []):
            docs.append({
                "key": f"术语:{t['term']}",
                "content": self._format_term(t),
                "score": t["score"] + 10,
                "metadata": {"source": "glossary", "type": "terminology"}
            })

        # 法规
        for r in result.get("regulations", []):
            docs.append({
                "key": f"法规:{r['article_number']}",
                "content": self._format_regulation(r),
                "score": r["score"] + 5,
                "metadata": {"source": "regulations", "type": "regulation"}
            })

        # 场景
        for s in result.get("scenarios", []):
            docs.append({
                "key": f"场景:{s['key']}",
                "content": s["content"],
                "score": s["score"],
                "metadata": {"source": "operations", "type": "procedure"}
            })

        # 策略
        for st in result.get("strategies", []):
            docs.append({
                "key": f"策略:{st['name']}",
                "content": st["content"],
                "score": st["score"],
                "metadata": {"source": "strategy", "type": "strategy"}
            })

        # 路径2: 混合向量检索 (补充关键词检索遗漏的语义相关文档)
        if self._hybrid_enabled:
            try:
                hs = self._init_hybrid_searcher()
                if hs is not None:
                    hybrid_results = hs.search(query, top_k=top_k,
                                               min_score=DispatchEnvConfig.get("rag.retrieval.semantic_min_score"))
                    seen_keys = {d["key"] for d in docs}
                    for hr in hybrid_results:
                        doc = hr["doc"]
                        key = f"语义:{doc.get('title', doc.get('id', ''))}"
                        if key not in seen_keys:
                            seen_keys.add(key)
                            docs.append({
                                "key": key,
                                "content": doc.get("text", "")[:DispatchEnvConfig.get("rag.retrieval.semantic_text_limit")],
                                "score": hr["score"] * DispatchEnvConfig.get("rag.retrieval.semantic_score_scale"),
                                "metadata": {
                                    "source": hr.get("source", "hybrid"),
                                    "type": "semantic",
                                    "kw_score": hr.get("keyword_score", 0),
                                    "vec_score": hr.get("vector_score", 0),
                                }
                            })
            except Exception as e:
                logger.debug(f"[RAGRetriever] 混合检索路径失败: {e}")

        # 兜底：旧版txt知识
        if not docs:
            docs = self._fallback_legacy_retrieve(query, top_k)

        docs.sort(key=lambda x: x["score"], reverse=True)
        return docs[:top_k]

    # ── v2: 分层知识检索 ────────────────────────────────────────────────

    def retrieve_for_layer(self, layer: str, query: str,
                           accident_card: Optional[Dict] = None,
                           top_k: int = 3) -> Dict[str, Any]:
        """
        分层知识检索（v2.6：关键词 + 向量双路融合 + KnowledgeRouter门控）

        路径1: ThreeStageRetriever 关键词三段式检索（术语→场景→法规→策略→案例）
        路径2: BGE-M3 向量语义检索（补充关键词遗漏的相关文档）
        双路合并后经 KnowledgeRouter 门控输出。
        """
        # 路径1: 关键词三段式检索（结构化知识匹配精度高）
        result = self.retriever.retrieve_for_layer(layer, query, accident_card, top_k)

        # 路径2: 向量语义检索（补充关键词遗漏的语义相似文档）
        if self._hybrid_enabled and query.strip() and top_k > len(result["sources"]):
            try:
                hs = self._init_hybrid_searcher()
                if hs is not None:
                    # 获取layer对应的知识类别
                    from railway_agent.rag.knowledge_router import KnowledgeRouter
                    router = KnowledgeRouter()
                    route = router.route(layer, query, accident_card)
                    allowed_cats = route["category_filter"]

                    vector_results = hs.search(
                        query=route["enhanced_query"],
                        top_k=top_k,
                        categories=allowed_cats,
                        min_score=0.0
                    )
                    # 将向量结果追加到content中（去重后追加）
                    existing_titles = {(s.get("category", ""), s.get("title", ""))
                                       for s in result["sources"]}
                    extra_parts = []
                    extra_sources = []
                    extra_documents = []
                    min_score = DispatchEnvConfig.get("rag.retrieval.layer_min_score")
                    text_limit = DispatchEnvConfig.get("rag.retrieval.layer_text_limit")
                    for vr in vector_results:
                        doc = vr.get("doc", {})
                        title = doc.get("title", doc.get("id", ""))
                        category = vr.get("source", "")
                        if category == "l4_cases" and doc.get("id") != "case_schema":
                            # 冻结向量索引含历史摘要；只允许当前有有效完整来源的案例。
                            if doc.get("id") not in self.loader.cases_knowledge:
                                continue
                            title = f"历史案例索引摘要（非完整记录）：{title}"
                        identity = (category, title)
                        if (category in allowed_cats and category not in route["blocked_categories"]
                                and identity not in existing_titles and vr.get("score", 0) >= min_score):
                            text = doc.get("text", "")[:text_limit]
                            is_relevant, _ = router.check_relevance(
                                text, route["relevance_query"], route["relevance_threshold"])
                            if text and is_relevant:
                                extra_parts.append(
                                    f"\n--- 语义补充: {title} (vec={vr.get('score',0):.2f}) ---\n{text}"
                                )
                                existing_titles.add(identity)
                                extra_sources.append({
                                    "category": category,
                                    "title": title,
                                    "relevance_score": vr.get("score", 0),
                                    "source_path": f"{category}/{doc.get('id', title)}",
                                })
                                extra_documents.append({"category": category, "title": title,
                                                        "content": text,
                                                        "source_path": extra_sources[-1]["source_path"]})
                                if len(result["sources"]) + len(extra_sources) >= top_k:
                                    break
                    if extra_parts:
                        prefix = result["content"] if result["sources"] else "【知识库检索】"
                        result["content"] = prefix + "\n".join(extra_parts)
                        result["sources"].extend(extra_sources)
                        result["documents"].extend(extra_documents)
                        result["relevance_gate"] = True
                        result["relevant_count"] += len(extra_sources)
                    result["filtered_count"] += len(vector_results)
            except Exception as e:
                logger.debug(f"[RAGRetriever] 向量路径补充失败: {e}")

        return result

    def _format_term(self, term: Dict) -> str:
        """格式化术语文档"""
        lines = [
            f"【{term['term']}】",
            f"定义: {term['definition']}",
        ]
        if term.get("usage_context"):
            lines.append(f"使用场景: {term['usage_context']}")
        if term.get("related_terms"):
            lines.append(f"关联术语: {', '.join(term['related_terms'][:5])}")
        return "\n".join(lines)

    def _format_regulation(self, reg: Dict) -> str:
        """格式化法规文档"""
        lines = [
            f"【{reg['doc_alias']}（{reg['doc_part']}）{reg['article_number']}】",
        ]
        if reg.get("title"):
            lines.append(f"标题: {reg['title']}")
        if reg.get("content"):
            lines.append(f"内容: {reg['content']}")
        return "\n".join(lines)

    def _fallback_legacy_retrieve(self, query: str, top_k: int) -> List[Dict]:
        """兜底：旧版关键词检索"""
        results = []
        query_lower = query.lower()
        for key, content in self.loader.legacy_texts.items():
            score = 0.0
            content_lower = content.lower()
            keywords = ["临时限速", "突发故障", "区间封锁", "mip", "fcfs",
                       "延误", "调度", "车站", "区间", "列车", "限速", "故障",
                       "场景分类", "诊断标准", "概念定义", "技规", "行规", "追踪间隔"]
            for kw in keywords:
                if kw in query_lower and kw in content_lower:
                    score += 1.0
            if score > 0:
                results.append({
                    "key": key,
                    "content": content[:1500],  # 截断
                    "score": score,
                    "metadata": {"source": "legacy", "type": "fallback"}
                })
        return results[:top_k]

    def retrieve_by_category(self, query: str, categories: List[str] = None,
                            top_k: int = 3, min_score: float = 0.3,
                            relevance_threshold: float = 0.35) -> List[Dict[str, Any]]:
        """
        按知识类别检索（v4.3: 类别过滤+相关性门控，可配置阈值）

        与 retrieve() 的区别：
        - retrieve(): 全KB检索，按source过滤
        - retrieve_by_category(): 仅在指定类别中检索，使用向量+关键词双路

        Args:
            query: 查询字符串
            categories: 限制的知识类别，如 ["l3_strategy"]
            top_k: 最多返回条数
            min_score: 最低相关性分数阈值（向量/关键词初筛）
            relevance_threshold: 文本匹配二次验证阈值（v2.6: 默认0.35，与L2 KnowledgeRouter对齐）

        Returns:
            List[Dict]: 过滤后的知识文档（含relevance_score）
        """
        _validate_query(query, top_k)
        if categories is not None and (not isinstance(categories, list) or not all(isinstance(cat, str) for cat in categories)):
            raise ValueError("categories 必须是字符串列表或 None")
        if top_k == 0 or not query.strip() or categories == []:
            return []
        if categories is None:
            categories = ["l3_strategy", "l1_foundation", "operations"]

        # 路径1: 混合向量检索（如果可用）
        hybrid_results = []
        if self._hybrid_enabled:
            try:
                hs = self._init_hybrid_searcher()
                if hs is not None:
                    hybrid_results = hs.search(
                        query=query,
                        top_k=top_k * 2,
                        categories=categories,
                        min_score=0.0  # 延迟门控
                    )
            except Exception as e:
                logger.debug(f"[retrieve_by_category] Hybrid path failed: {e}")

        # 路径2: 三段式关键词检索+类别过滤
        kw_result = self.retriever.retrieve(query, top_k=top_k * 2)
        kw_docs = self.retriever._flatten_results(kw_result, query)

        # 类别过滤
        kw_docs = [d for d in kw_docs if d.get("category", "") in categories]

        # 合并去重
        seen_content = set()
        merged = []
        for hr in hybrid_results:
            doc = hr.get("doc", {})
            content_key = doc.get("text", "")[:100]
            if content_key not in seen_content:
                seen_content.add(content_key)
                merged.append({
                    "key": f"hybrid:{hr.get('source','')}:{doc.get('title','')}",
                    "content": doc.get("text", ""),
                    "score": hr.get("score", 0),
                    "relevance_score": hr.get("score", 0),
                    "metadata": {
                        "source": hr.get("source", ""),
                        "vec_score": hr.get("vector_score", 0),
                        "kw_score": hr.get("keyword_score", 0),
                    }
                })

        for d in kw_docs:
            content_key = d.get("content", "")[:100]
            if content_key not in seen_content:
                seen_content.add(content_key)
                merged.append({
                    "key": f"kw:{d.get('category','')}:{d.get('title','')}",
                    "content": d.get("content", ""),
                    "score": d.get("relevance_score", 0.5),
                    "relevance_score": d.get("relevance_score", 0.5),
                    "metadata": {
                        "source": d.get("category", ""),
                    }
                })

        # 相关性门控
        from railway_agent.rag.knowledge_router import KnowledgeRouter
        router = KnowledgeRouter()
        filtered = []
        for d in merged:
            score = d.get("score", 0)
            if score >= min_score:
                # 二次验证：文本匹配度
                is_rel, rel_score = router.check_relevance(
                    d.get("content", ""), query, threshold=relevance_threshold)
                if is_rel:  # v2.6: 使用可配置阈值(默认0.35，与L2对齐)
                    d["relevance_score"] = max(score, rel_score)
                    filtered.append(d)

        filtered.sort(key=lambda x: x.get("relevance_score", 0), reverse=True)
        result = filtered[:top_k]
        logger.debug(f"[retrieve_by_category] query='{query[:60]}' cats={categories} "
                    f"hybrid={len(hybrid_results)} kw={len(kw_docs)} merged={len(merged)} "
                    f"filtered={len(filtered)} result={len(result)}")
        return result

    def retrieve_dispatcher_guide(self, accident_card: Dict[str, Any], top_k: int = 1) -> List[Dict[str, Any]]:
        """检索调度员操作指南"""
        scene_category = accident_card.get("scene_category", "")
        fault_type = accident_card.get("fault_type", "")
        query = f"{scene_category} {fault_type}"
        docs = self.retrieve(query, top_k=top_k)
        return [{
            "scene_name": d["key"],
            "operations": d["content"].split("\n"),
            "source": d.get("metadata", {}).get("source", "unknown"),
            "relevance_score": d["score"],
        } for d in docs]


# ============== 全局实例 ==============

_rag_retriever: Optional[RAGRetriever] = None
_retriever_lock = Lock()


def get_retriever() -> RAGRetriever:
    """获取全局RAG检索器实例"""
    global _rag_retriever
    with _retriever_lock:
        if _rag_retriever is None:
            _rag_retriever = RAGRetriever()
    return _rag_retriever
