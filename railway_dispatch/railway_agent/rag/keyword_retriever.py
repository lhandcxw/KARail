"""Keyword lookup, scenario matching and regulation retrieval."""
import json
import logging
from typing import Any, Dict, List, Optional, Set

from .knowledge_loader import KnowledgeLoader

logger = logging.getLogger(__name__)


def _validate_query(query, top_k):
    if not isinstance(query, str):
        raise ValueError("query 必须是字符串")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
        raise ValueError("top_k 必须是非负整数")


# ============== 三段式检索器 ==============

class ThreeStageRetriever:
    """
    三段式智能检索器
    Stage 1: 术语消歧 (Glossary Lookup)
    Stage 2: 场景匹配 (Scenario Search)
    Stage 3: 法规加载 (Regulation Load)
    """

    def __init__(self, loader: KnowledgeLoader):
        self.loader = loader
        # 构建术语关键词反向索引（term_id -> 匹配关键词集合）
        self._term_keyword_index: Dict[str, Set[str]] = {}
        self._build_term_index()

    def _build_term_index(self):
        """构建术语关键词索引，加速查询匹配"""
        for term_id, term in self.loader.glossary.items():
            keywords = set()
            keywords.add(term.get("term", "").lower())
            keywords.add(term.get("chinese_full", "").lower())
            if term.get("abbreviation_of"):
                keywords.add(term.get("abbreviation_of", "").lower())
            for kw in term.get("keywords", []):
                keywords.add(kw.lower())
            self._term_keyword_index[term_id] = {k for k in keywords if k}

    def retrieve(self, query: str, top_k: int = 3) -> Dict[str, Any]:
        """
        三段式检索入口

        Returns:
            {
                "terms": [ term_docs... ],
                "scenarios": [ scenario_docs... ],
                "regulations": [ regulation_docs... ],
                "strategies": [ strategy_docs... ],
                "trace": { 检索溯源信息 }
            }
        """
        _validate_query(query, top_k)
        if top_k == 0 or not query.strip():
            return {"terms": [], "scenarios": [], "regulations": [], "strategies": [],
                    "cases": [], "trace": {"query": query}}
        query_lower = query.lower()
        trace = {"query": query}

        # === Stage 1: 术语消歧 ===
        matched_terms = self._stage1_glossary_lookup(query_lower)
        trace["stage1_matched_terms"] = [t["term_id"] for t in matched_terms]

        # === Stage 2: 场景匹配 ===
        matched_scenarios = self._stage2_scenario_search(query_lower, matched_terms)
        trace["stage2_matched_scenarios"] = [s["key"] for s in matched_scenarios]

        # === Stage 3: 法规加载 ===
        matched_regs = self._stage3_regulation_load(query_lower, matched_terms, matched_scenarios)
        trace["stage3_matched_regulations"] = [r["article_id"] for r in matched_regs]

        # === 策略补充 ===
        matched_strategies = self._stage_strategy_search(query_lower)

        # === v2.6: 案例补充 ===
        matched_cases = self._stage_case_search(query_lower)
        trace["stage4_matched_cases"] = [c["case_id"] for c in matched_cases]

        return {
            "terms": matched_terms[:top_k],
            "scenarios": matched_scenarios[:top_k],
            "regulations": matched_regs[:top_k],
            "strategies": matched_strategies[:2],
            "cases": matched_cases[:top_k],  # v2.6
            "trace": trace,
        }

    # ── v2: 分层知识路由检索 (借鉴 Self-RAG + CRAG + Adaptive-RAG) ─────

    def retrieve_for_layer(self, layer: str, query: str,
                           accident_card: Optional[Dict] = None,
                           top_k: int = 3) -> Dict[str, Any]:
        """
        分层知识检索入口 —— 根据消费者层级路由到正确的知识源。

        借鉴:
          - Self-RAG (ICLR 2024): 按需检索 [Retrieve] token, 不必要时不检索
          - CRAG (2024): 检索评估 → 相关性不够时走兜底
          - Adaptive-RAG (ACL 2024): 查询复杂度→检索策略路由

        Args:
            layer: "L1" / "L2" / "L4" / "FRONTEND"
            query: 自然语言查询
            accident_card: 事故卡片（用于结构化查询增强）
            top_k: 返回条数

        Returns:
            {
                "content": str,          # 注入LLM的知识文本
                "sources": List[Dict],   # 检索来源 + 溯源
                "relevance_gate": bool,  # 是否通过相关性门控
                "fallback_used": bool,   # 是否使用了兜底路径
            }
        """
        from railway_agent.rag.knowledge_router import KnowledgeRouter

        _validate_query(query, top_k)
        if top_k == 0 or not query.strip():
            return {"content": "", "sources": [], "relevance_gate": False,
                    "fallback_used": False, "enhanced_query": query,
                    "filtered_count": 0, "relevant_count": 0, "documents": []}
        router = KnowledgeRouter()
        route = router.route(layer, query, accident_card)
        config = route["route_config"]
        enhanced_query = route["enhanced_query"]

        # ── L1特殊处理: 故障→操作流程精确映射 ──
        fault_procedures = []
        if layer == "L1" and accident_card:
            fault_type = accident_card.get("fault_type", "")
            scene_cat = accident_card.get("scene_category", "")
            if fault_type:
                fault_procedures = self._lookup_fault_procedure(fault_type, scene_cat)
                if fault_procedures:
                    logger.info(f"[L1 FaultMap] 故障'{fault_type}' → {len(fault_procedures)}个操作流程")

        # ── Step 1: 全量检索（但标记类别） ──
        raw_results = self.retrieve(enhanced_query, top_k=top_k * 2)

        # ── Step 2: 类别白名单过滤 ──
        flat = self._flatten_results(raw_results, query)
        # L1: 将fault_map结果前置（确定性匹配优先于语义检索）
        if layer == "L1" and fault_procedures:
            flat = fault_procedures + flat
        filtered = router.filter_by_category(flat, route["category_filter"],
                                            route["blocked_categories"])

        # 查询增强词仅用于候选召回，不作为相关性的依据。
        relevant = router.filter_by_relevance(filtered, route["relevance_query"],
                                              route["relevance_threshold"])

        # ── Step 4: 兜底逻辑 (CRAG corrective) ──
        fallback_used = False
        if not relevant:
            logger.info(f"[{layer}] 主路径检索无相关结果，触发CRAG兜底")
            fallback = router.get_fallback_strategy(layer, retrieval_failed=True)
            if fallback["strategy"] == "retry_with_fallback":
                # 尝试兜底源
                fallback_filtered = [r for r in filtered
                                    if any(fs in r.get("category", "")
                                          for fs in fallback.get("fallback_sources", []))]
                fallback_filtered = router.filter_by_relevance(
                    fallback_filtered, route["relevance_query"], route["relevance_threshold"])
                if fallback_filtered:
                    relevant = fallback_filtered[:top_k]
                    fallback_used = True

        # ── Step 5: 格式化输出 ──
        top_results = relevant[:top_k]
        content = self._format_for_llm(top_results, layer)
        sources = [{
            "category": r.get("category", ""),
            "title": r.get("title", r.get("term_id", "")),
            "relevance_score": r.get("relevance_score", 0),
            "source_path": r.get("source_path", ""),
        } for r in top_results]

        # L2路径仅注入约束知识；旧统计章节过滤继续保留。
        # RAG通道仅注入约束知识，信号分离架构

        return {
            "content": content,
            "sources": sources,
            "documents": top_results,
            "relevance_gate": len(relevant) > 0,
            "fallback_used": fallback_used,
            "enhanced_query": enhanced_query,
            "filtered_count": len(filtered),
            "relevant_count": len(relevant),
        }

    def _flatten_results(self, raw: Dict, query: str = "") -> List[Dict]:
        """将三段式检索结果打平为统一格式。query用于章节提取。"""
        flat = []
        for term in raw.get("terms", []):
            flat.append({
                "category": "l1_foundation",
                "title": term.get("term", ""),
                "content": f"{term.get('term','')}: {term.get('definition','')}",
                "source_path": f"glossary/{term.get('term_id','')}",
            })
        for scenario in raw.get("scenarios", []):
            flat.append({
                "category": "operations",
                "title": scenario.get("key", ""),
                "content": scenario.get("raw_content", ""),
                "source_path": f"operations/{scenario.get('key','')}",
            })
        for reg in raw.get("regulations", []):
            flat.append({
                "category": "l1_foundation" if "regulations" in reg.get("source_type", "")
                            else "rules",
                "title": reg.get("article_id", reg.get("title", "")),
                "content": reg.get("content", ""),
                "source_path": reg.get("source_type", ""),
            })
        for strat in raw.get("strategies", []):
            content = str(strat.get("content", ""))
            fname = str(strat.get("name", ""))  # 修正: key是"name"不是"file_name"
            # L2: 提取求解器指南中最相关的章节（仅对求解器选择指南应用）
            is_solver_guide = ("求解器" in fname or
                             (len(content) > 2000 and "求解器选择手册" in content[:200] and
                              "solver_selection" in fname))
            if is_solver_guide and query:
                content = self._extract_relevant_section(content, query)
            flat.append({
                "category": "l3_strategy",
                "title": fname or "求解器选择手册",
                "content": content,
                "source_path": f"l3_strategy/{fname}.md" if fname else "l3_strategy/unknown.md",
            })
        # v2.6: l4_cases案例结果
        for case in raw.get("cases", []):
            flat.append({
                "category": "l4_cases",
                "title": f"案例:{case.get('case_id', '')}",
                "content": case.get("content", ""),
                "source_path": f"l4_cases/cases/{case.get('case_id', '')}",
            })
        return flat

    # RAG 通道负责约束知识；Portfolio 的资格由独立运行契约核对。

    @staticmethod
    def _extract_relevant_section(guide_text: str, query: str) -> str:
        """从求解器选择指南中提取与查询最相关的章节"""
        if not guide_text or len(guide_text) < 1000:
            return guide_text

        # 按二级标题(##)分割章节
        sections = []
        current_title = "前言"
        current_content = []
        for line in guide_text.split('\n'):
            if line.startswith('## '):
                if current_content:
                    sections.append((current_title, '\n'.join(current_content)))
                current_title = line.strip('# ')
                current_content = []
            current_content.append(line)
        if current_content:
            sections.append((current_title, '\n'.join(current_content)))

        if len(sections) <= 2:
            return guide_text

        # 提取查询中的关键数字和词汇
        query_lower = query.lower()
        # 提取列车数: "3列车" → 3
        import re
        train_nums = re.findall(r'(\d+)\s*列', query)
        delay_nums = re.findall(r'(\d+)\s*分', query)

        scored = []
        for title, content in sections:
            score = 0.0
            content_lower = content.lower()
            title_lower = title.lower()

            # 关键词直接匹配（v2.4: 移除"Oracle"，避免提升Oracle统计章节的分数）
            for kw in ["求解器", "约束", "机制", "互补", "调度员"]:
                if kw in title_lower:
                    score += 3.0
                if kw in content_lower:
                    score += 0.5

            # v2.4: Oracle统计章节惩罚（避免与Portfolio KNN信号冲突）
            if "Oracle率" in content or re.search(r'\(\d+%\)', content):
                score -= 10.0
            if "推荐矩阵" in title and "Oracle率" in content:
                score -= 20.0

            # 数字范围匹配（列车数）
            if train_nums:
                n = int(train_nums[0])
                if n <= 3 and ("≤3列" in content or "小规模" in content):
                    score += 5.0
                elif 4 <= n <= 10 and ("4-10列" in content or "中规模" in content):
                    score += 5.0
                elif n > 10 and (">10列" in content or "大规模" in content):
                    score += 5.0

            # 延误量级匹配
            if delay_nums:
                d = int(delay_nums[0])
                if d <= 15 and ("≤15min" in content or "微" in content):
                    score += 3.0
                elif d <= 60 and ("16-60min" in content or "中" in content):
                    score += 3.0
                elif d > 60 and (">60min" in content or "大" in content):
                    score += 3.0

            # 场景类型匹配
            if "区间封锁" in query and ("封锁" in content_lower or "封锁" in title_lower):
                score += 5.0
            if "临时限速" in query and "限速" in content_lower:
                score += 2.0
            if "突发故障" in query and "故障" in content_lower:
                score += 2.0

            # 默认: 推荐矩阵章节对所有求解器查询都高分
            if "推荐矩阵" in title or "求解器能力" in title or "互补性" in title:
                score += 1.0

            scored.append((score, title, content))

        scored.sort(key=lambda x: -x[0])

        # 返回得分最高的2个章节（去重 + 限制长度）
        seen_titles = set()
        result_parts = []
        total_len = 0
        for score, title, content in scored:
            if title in seen_titles:
                continue
            if score <= 0 and result_parts:
                break  # 跳过零分章节（已有更好的结果）
            seen_titles.add(title)
            section_text = f"## {title}\n{content}"
            if total_len + len(section_text) > 3000:
                break
            result_parts.append(section_text)
            total_len += len(section_text)

        if not result_parts:
            return guide_text[:2000]
        return '\n\n'.join(result_parts)

    def _format_for_llm(self, results: List[Dict], layer: str) -> str:
        """将检索结果格式化为LLM Prompt文本，v2.5: 强制执行全局注入长度上限"""
        if not results:
            return "【知识库检索】未找到与该场景高度匹配的领域知识。请基于你的训练知识独立推理。"

        # v2.5: 全局注入上限，防止多文档累计超过LLM有效上下文窗口
        GLOBAL_CAPS = {"L1": 2000, "L2": 2500, "L4": 1500}
        global_max = GLOBAL_CAPS.get(layer, 1500)
        per_doc_max = {"L1": 600, "L2": 2000, "L4": 600}.get(layer, 600)

        parts = [f"【知识库参考 - {layer}层专用】"]
        total_chars = len(parts[0])
        for i, r in enumerate(results, 1):
            if total_chars >= global_max:
                parts.append(f"\n... (已达注入上限{global_max}字符，省略{len(results)-i+1}条结果)")
                break
            content = r.get("content", "")
            max_len = min(per_doc_max, global_max - total_chars - 100)
            if max_len <= 0:
                break
            if len(content) > max_len:
                content = content[:max_len - 80] + f"\n... (截断) ..."
            entry = f"\n--- 来源{i}: {r.get('title', '')} (相关性={r.get('relevance_score',0):.2f}) ---\n{content}"
            total_chars += len(entry)
            parts.append(entry)
        return "\n".join(parts)

    # ── 故障→操作流程映射表 (L1专用) ─────────────────────────────────────

    # 基于operations/目录143个预案JSON构建的fault_type→procedure映射
    # 解决子串匹配找不到正确规程的问题（如"暴雨"→"雨天天气行车组织"）
    FAULT_PROCEDURE_MAP: Dict[str, List[str]] = {}

    def _build_fault_procedure_map(self):
        """从operations/构建故障关键词→操作场景key的映射表"""
        if self.FAULT_PROCEDURE_MAP:
            return
        for key, content in self.loader.operations_knowledge.items():
            # 从操作场景key中提取关键词
            key_kw = key.replace("时的应急处置", "").replace("应急处置", "").replace("行车组织", "")
            key_parts = [p.strip() for p in key_kw.replace("（", "(").replace("）", ")").split("(")]
            for part in key_parts:
                if len(part) >= 2:
                    self.FAULT_PROCEDURE_MAP.setdefault(part, []).append(key)
            # 从content中提取关键故障词
            content_lower = content.lower()
            for fault_kw in ["大风", "暴雨", "降雪", "冰雹", "浓雾", "雷电", "沙尘",
                            "信号故障", "接触网", "道岔", "atp故障", "atp", "轴温", "制动",
                            "火灾", "救援", "施工", "封锁", "塌方", "设备故障",
                            "列控", "应答器", "分相", "轴温报警", "抱闸"]:
                if fault_kw in content_lower or fault_kw in key.lower():
                    self.FAULT_PROCEDURE_MAP.setdefault(fault_kw, []).append(key)

    def _lookup_fault_procedure(self, fault_type: str, scene_category: str = "") -> List[Dict]:
        """根据故障类型精确查找操作流程"""
        self._build_fault_procedure_map()
        matched_keys = set()
        ft_lower = fault_type.lower()

        # 精确匹配（大小写不敏感）
        if ft_lower in self.FAULT_PROCEDURE_MAP:
            matched_keys.update(self.FAULT_PROCEDURE_MAP[ft_lower])

        # 模糊匹配: 检查fault_type是否是映射表中任意key的子串
        for map_key, keys in self.FAULT_PROCEDURE_MAP.items():
            if ft_lower in map_key or map_key in ft_lower:
                matched_keys.update(keys)

        # 场景类别辅助匹配
        scene_keywords = {"临时限速": ["恶劣", "天气", "限速", "大风", "暴雨", "冰雹"],
                         "突发故障": ["故障", "设备", "信号", "报警"],
                         "区间封锁": ["封锁", "救援", "施工", "塌方"]}
        for kw in scene_keywords.get(scene_category, []):
            if kw in self.FAULT_PROCEDURE_MAP:
                matched_keys.update(self.FAULT_PROCEDURE_MAP[kw])

        results = []
        for key in list(matched_keys)[:5]:
            content = self.loader.operations_knowledge.get(key, "")
            if content:
                results.append({
                    "key": key, "content": content,
                    "category": "operations",
                    "title": key, "relevance_score": 0.9,
                    "source_path": f"operations/{key}",
                    "matched_by": "fault_map",
                })
        return results

    def _stage1_glossary_lookup(self, query: str) -> List[Dict]:
        """阶段1: 从query中识别术语（v2: 搜索term名+定义+关键词）"""
        scored = []
        query_lower = query.lower()

        # 提取查询中的关键词（2-4字中文词组）
        query_kws = set()
        for i in range(len(query) - 1):
            for j in [2, 3, 4]:
                if i + j <= len(query):
                    query_kws.add(query[i:i+j])

        for term_id, term in self.loader.glossary.items():
            score = 0.0
            term_name = term.get("term", "")
            term_def = term.get("definition", "")
            term_kws = term.get("keywords", [])

            # 1. 查询词命中term名称（最高权重，大小写不敏感）
            term_name_lower = term_name.lower() if term_name else ""
            if term_name_lower and term_name_lower in query_lower:
                score += 5.0
            # 2. 查询关键词命中term名称
            for kw in query_kws:
                if kw and kw in term_name:
                    score += 3.0
            # 3. 查询关键词命中term定义
            for kw in query_kws:
                if kw and kw in term_def:
                    score += 1.0
            # 4. 查询关键词命中term关键词列表
            for kw in query_kws:
                if kw and any(kw in tk for tk in term_kws):
                    score += 2.0
            # 5. 反向: term名称命中查询
            if term_name and len(term_name) >= 2:
                if term_name in query:
                    score += 4.0
                # 前2字匹配（如"追踪"命中"追踪间隔"）
                for i in range(len(term_name) - 1):
                    bigram = term_name[i:i+2]
                    if len(bigram) == 2 and bigram in query:
                        score += 1.5

            if score > 0:
                scored.append({
                    "term_id": term_id,
                    "term": term_name,
                    "definition": term_def,
                    "usage_context": term.get("usage_context", ""),
                    "related_terms": term.get("related_terms", []),
                    "regulation_refs": term.get("regulation_refs", []),
                    "score": score,
                })
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored

    def _stage2_scenario_search(self, query: str, matched_terms: List[Dict]) -> List[Dict]:
        """阶段2: 匹配操作场景"""
        scores: Dict[str, float] = {}

        # 2a: 基于query匹配场景名和内容（兼容中英文）
        for key, content in self.loader.operations_knowledge.items():
            score = 0.0
            key_lower = key.lower()
            content_lower = content.lower()

            # 整query匹配（中文无空格分词时最有效）
            if query in content_lower or query in key_lower:
                score += 3.0

            # 关键词匹配（英文/有空格的中文）
            query_keywords = set(query.split())
            for kw in query_keywords:
                if len(kw) < 2:
                    continue
                if kw in content_lower:
                    score += 1.0
                if kw in key_lower:
                    score += 2.0

            # 字符级n-gram匹配（中文短词）
            for i in range(len(query) - 1):
                bigram = query[i:i+2]
                if len(bigram) == 2 and bigram in content_lower:
                    score += 0.3

            if score > 0:
                scores[key] = score

        # 2b: 基于已匹配术语的scenario_refs扩展
        for term_doc in matched_terms:
            term_id = term_doc["term_id"]
            term_data = self.loader.glossary.get(term_id, {})
            for scene_id in term_data.get("scenario_refs", []):
                for key in self.loader.operations_knowledge:
                    if scene_id in key or key in scene_id or scene_id.replace("_", "") in key.replace("_", ""):
                        scores[key] = scores.get(key, 0) + 2.0

        # 2c: 基于cross_references的关联扩展
        if self.loader.cross_refs:
            for term_doc in matched_terms:
                term_id = term_doc["term_id"]
                for term_ref in self.loader.cross_refs.get("by_term", []):
                    if term_ref.get("term_id") == term_id:
                        for scene_id in term_ref.get("appears_in_scenarios", []):
                            for key in self.loader.operations_knowledge:
                                if scene_id in key or key in scene_id:
                                    scores[key] = scores.get(key, 0) + 1.5

        # 格式化输出
        results = []
        for key, score in sorted(scores.items(), key=lambda x: x[1], reverse=True):
            results.append({
                "key": key,
                "content": self.loader.operations_knowledge[key],
                "score": round(score, 2),
            })
        return results

    def _stage3_regulation_load(self, query: str, matched_terms: List[Dict], matched_scenarios: List[Dict]) -> List[Dict]:
        """阶段3: 加载相关法规"""
        scored: Dict[str, float] = {}

        # 3a: 基于query匹配法规标题和内容
        for article_id, reg in self.loader.regulations.items():
            score = 0.0
            title = reg.get("title", "").lower()
            content = reg.get("content_full", "").lower()
            for kw in query.split():
                if len(kw) < 2:
                    continue
                if kw in title:
                    score += 2.0
                if kw in content:
                    score += 0.5
            if score > 0:
                scored[article_id] = score

        # 3b: 基于已匹配术语的regulation_refs扩展
        for term_doc in matched_terms:
            for ref in term_doc.get("regulation_refs", []):
                article_str = ref.get("article", "")
                # 模糊匹配article_id
                for article_id in self.loader.regulations:
                    if article_str.replace("第", "").replace("条", "") in article_id:
                        scored[article_id] = scored.get(article_id, 0) + 2.0

        # 3c: 基于场景的core_regulations扩展（通过cross_refs）
        if self.loader.cross_refs:
            for scene_doc in matched_scenarios:
                scene_name = scene_doc["key"]
                for scenario_ref in self.loader.cross_refs.get("by_scenario", []):
                    if scenario_ref.get("scene_name") == scene_name or scenario_ref.get("scene_id") in scene_name:
                        for article_id in scenario_ref.get("core_regulations", []):
                            if article_id in self.loader.regulations:
                                scored[article_id] = scored.get(article_id, 0) + 2.5

        results = []
        for article_id, score in sorted(scored.items(), key=lambda x: x[1], reverse=True):
            reg = self.loader.regulations[article_id]
            results.append({
                "article_id": article_id,
                "article_number": reg.get("article_number", ""),
                "doc_alias": reg.get("doc_alias", ""),
                "doc_part": reg.get("doc_part", ""),
                "title": reg.get("title", ""),
                "content": reg.get("content_full", "")[:500],  # 截断，避免prompt过长
                "score": round(score, 2),
            })
        return results

    def _stage_strategy_search(self, query: str) -> List[Dict]:
        """阶段补充: 检索L3策略"""
        scores = {}
        query_keywords = set(query.split())
        for name, content in self.loader.strategy_texts.items():
            score = 0.0
            content_lower = content.lower()
            for kw in query_keywords:
                if len(kw) < 2:
                    continue
                if kw in content_lower:
                    score += 1.0
            if score > 0:
                scores[name] = score
        results = []
        for name, score in sorted(scores.items(), key=lambda x: x[1], reverse=True):
            results.append({
                "name": name,
                "content": self.loader.strategy_texts[name],
                "score": round(score, 2),
            })
        return results

    def _stage_case_search(self, query: str) -> List[Dict]:
        """v2.6: 检索L4历史案例（关键词匹配）"""
        results = []
        query_lower = query.lower()
        query_keywords = set(query_lower.split())
        # 扩展关键词：常见调度术语
        expanded_kw = set(query_keywords)
        for kw in list(query_keywords):
            if "限速" in kw:
                expanded_kw.update(["临时限速", "TSR", "speed_limit"])
            if "故障" in kw:
                expanded_kw.update(["突发故障", "SF", "设备故障", "故障处理"])
            if "封锁" in kw:
                expanded_kw.update(["区间封锁", "SB", "blockage"])
            if "延误" in kw:
                expanded_kw.update(["晚点", "delay", "晚点处置"])

        for case_id, case in self.loader.cases_knowledge.items():
            score = 0.0
            # 匹配case_id中的场景类型
            scene_type = case.get("scene_category", "")
            fault_type = case.get("fault_type", "")
            location = case.get("location_code", "")
            solver_used = case.get("solver_used", "")

            # 场景类型匹配
            for kw in expanded_kw:
                if kw in scene_type or kw in fault_type:
                    score += 2.0
                if len(kw) >= 2 and (kw in location or kw in solver_used):
                    score += 1.0

            # 模糊匹配（子串）
            for kw in expanded_kw:
                if len(kw) < 2:
                    continue
                text_fields = f"{scene_type} {fault_type} {location} {case.get('summary', '')}"
                if kw in text_fields.lower():
                    score += 0.5

            if score > 0:
                results.append({
                    "case_id": case_id,
                    "content": json.dumps(case, ensure_ascii=False),
                    "score": round(score, 2),
                    "scene_category": scene_type,
                    "fault_type": fault_type,
                })

        results.sort(key=lambda x: x["score"], reverse=True)
        return results
