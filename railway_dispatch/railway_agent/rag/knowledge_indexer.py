# -*- coding: utf-8 -*-
"""
知识库索引构建器
=================
读取 knowledge/ 下所有知识文档，预计算嵌入向量，构建 FAISS 索引。

支持的知识库分类:
  - operations: 143 个场景 JSON (5 个子目录)
  - l1_foundation: glossary.json (55 术语) + regulations_national.json (497 技规) + regulations_bureau_xg.json (120 行规)
  - l3_strategy: solver_selection_guide.md + line_facts.md + operation_patterns.json + speed_limits.json
  - rules: emergency_handbook.md + operational_rules.md (分段)
  - l4_cases: 历史案例 JSONL (索引元数据)
  - reference: station_knowledge.md + timetable_knowledge.md

输出:
  - knowledge/indexes/embeddings/operations.index + .meta.json
  - knowledge/indexes/embeddings/l1_foundation.index + .meta.json
  - ...

使用方式:
    python -m railway_agent.rag.knowledge_indexer [--force]
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# 知识库根目录
KNOWLEDGE_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "knowledge"
)

# 索引输出目录
INDEX_OUTPUT_DIR = os.path.join(KNOWLEDGE_ROOT, "indexes", "embeddings")


class KnowledgeLoader:
    """
    知识库加载器 — 将所有知识文档转化为统一的 {id, title, text, keywords, category} 格式
    """

    def __init__(self, knowledge_root: str = KNOWLEDGE_ROOT):
        self._root = Path(knowledge_root)

    def load_all(self) -> Dict[str, List[Dict[str, Any]]]:
        """加载所有知识库分类"""
        return {
            "operations": self._load_operations(),
            "l1_foundation": self._load_foundation(),
            "l3_strategy": self._load_strategy(),
            "rules": self._load_rules(),
            "l4_cases": self._load_cases(),
            "reference": self._load_reference(),
        }

    def _load_operations(self) -> List[Dict]:
        """加载 operations/ 下的 143 个场景 JSON"""
        docs = []
        ops_dir = self._root / "operations"
        if not ops_dir.exists():
            return docs

        for json_file in sorted(ops_dir.rglob("*.json")):
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    data = json.load(f)

                scenes = data.get("scenes", [data] if "scene_id" in data else [])

                for scene in scenes:
                    scene_id = scene.get("scene_id", json_file.stem)
                    scene_name = scene.get("scene_name", "")
                    category = scene.get("category", json_file.parent.name)
                    keywords_data = scene.get("keywords", {})
                    key_notes = scene.get("key_notes", [])

                    # 提取关键词
                    if isinstance(keywords_data, dict):
                        keywords = keywords_data.get("primary", []) + keywords_data.get("secondary", [])
                    elif isinstance(keywords_data, list):
                        keywords = keywords_data
                    else:
                        keywords = []

                    # 构建文本: 场景名 + 关键词 + 关键说明 + 步骤
                    text_parts = [scene_name]
                    text_parts.extend(keywords)
                    text_parts.extend(key_notes)

                    for step in scene.get("operations", []):
                        text_parts.extend(step.get("actions", []))
                        cond = step.get("condition_logic")
                        if cond:
                            text_parts.append(cond.get("if", ""))
                            for ei in cond.get("elseif", []):
                                text_parts.append(ei.get("condition", ""))

                    docs.append({
                        "id": scene_id,
                        "title": scene_name,
                        "text": " ".join(text_parts),
                        "keywords": keywords,
                        "category_path": str(json_file.relative_to(ops_dir)),
                        "basis": scene.get("basis", []),
                    })
            except Exception as e:
                logger.warning(f"[Indexer] 跳过 {json_file}: {e}")

        logger.info(f"[Indexer] operations: {len(docs)} 个场景")
        return docs

    def _load_foundation(self) -> List[Dict]:
        """加载 l1_foundation/ 术语和法规"""
        docs = []

        # 1. 术语表
        glossary_path = self._root / "l1_foundation" / "glossary.json"
        if glossary_path.exists():
            try:
                with open(glossary_path, "r", encoding="utf-8") as f:
                    glossary = json.load(f)

                terms = glossary.get("terms", glossary.get("glossary", []))
                if not terms and isinstance(glossary, dict):
                    # 可能是 key → term object 格式
                    terms = [v for k, v in glossary.items() if isinstance(v, dict) and "term" in v]

                for term in terms:
                    term_id = term.get("term_id", term.get("id", ""))
                    term_name = term.get("term", "")
                    definition = term.get("definition", "")
                    keywords = term.get("keywords", [])
                    related = term.get("related_terms", [])

                    docs.append({
                        "id": term_id,
                        "title": term_name,
                        "text": f"{term_name}: {definition}",
                        "keywords": keywords + [term_name],
                        "definition": definition,
                        "related_terms": related,
                    })

                logger.info(f"[Indexer] l1_foundation/glossary: {len(docs)} 个术语")
            except Exception as e:
                logger.warning(f"[Indexer] glossary 加载失败: {e}")

        # 2. 国家技规 (497条全文)
        regs_national_path = self._root / "l1_foundation" / "regulations_national.json"
        if regs_national_path.exists():
            try:
                with open(regs_national_path, "r", encoding="utf-8") as f:
                    regs = json.load(f)
                reg_list = regs if isinstance(regs, list) else regs.get("regulations", regs.get("articles", []))

                for reg in reg_list[:300]:  # 优先索引前300条核心条文
                    article_id = reg.get("article_id", reg.get("id", ""))
                    article_num = reg.get("article_number", "")
                    title = f"技规 第{article_num}条 {reg.get('title', '')}"
                    content = reg.get("content_full", reg.get("content", ""))
                    keywords = reg.get("keywords", [])
                    # 提取段落文本增强检索
                    structure = reg.get("content_structure", [])
                    if structure and not content:
                        content = " ".join(p.get("text", "") for p in structure)

                    docs.append({
                        "id": article_id,
                        "title": title.strip(),
                        "text": content[:2000],
                        "keywords": keywords,
                    })
                logger.info(f"[Indexer] l1_foundation/regulations_national: {min(300, len(reg_list))}/{len(reg_list)} 条技规")
            except Exception as e:
                logger.warning(f"[Indexer] regulations_national 加载失败: {e}")

        # 3. 局颁行规 (120条, links to national via extends_articles)
        regs_xg_path = self._root / "l1_foundation" / "regulations_bureau_xg.json"
        if regs_xg_path.exists():
            try:
                with open(regs_xg_path, "r", encoding="utf-8") as f:
                    xg = json.load(f)
                xg_list = xg if isinstance(xg, list) else xg.get("regulations", xg.get("articles", []))
                reg_count = len(docs)  # 记录技规数量

                for reg in xg_list[:100]:
                    article_id = reg.get("article_id", "")
                    article_num = reg.get("article_number", "")
                    title = f"行规 第{article_num}条 {reg.get('title', '')}"
                    content = reg.get("content_full", reg.get("content", ""))
                    keywords = reg.get("keywords", [])
                    extends = reg.get("extends_articles", [])

                    # 标记关联技规
                    if extends:
                        for ext_id in extends[:3]:
                            keywords.append(ext_id)

                    docs.append({
                        "id": article_id,
                        "title": title.strip(),
                        "text": content[:2000],
                        "keywords": keywords,
                        "extends_articles": extends,
                    })
                logger.info(f"[Indexer] l1_foundation/regulations_bureau_xg: {len(docs) - reg_count}/{len(xg_list)} 条行规")
            except Exception as e:
                logger.warning(f"[Indexer] regulations_bureau_xg 加载失败: {e}")

        # 4. L1概念定义文档 (v2.4新增: scene_category_definitions.md)
        scene_def_path = self._root / "l1_foundation" / "scene_category_definitions.md"
        if scene_def_path.exists():
            try:
                with open(scene_def_path, "r", encoding="utf-8") as f:
                    content = f.read()
                sections = content.split("\n## ")
                title = sections[0].replace("# ", "").split("\n")[0].strip()
                for i, section in enumerate(sections):
                    if not section.strip():
                        continue
                    section_title = section.split("\n")[0].strip().replace("## ", "")
                    section_text = "\n".join(section.split("\n")[1:]).strip()
                    if len(section_text) < 30:
                        continue
                    docs.append({
                        "id": f"l1_scene_def_{i}",
                        "title": f"场景分类定义 — {section_title}" if section_title else title,
                        "text": section_text,
                        "keywords": ["场景分类", "临时限速", "突发故障", "区间封锁", "诊断"],
                    })
                logger.info(f"[Indexer] l1_foundation/scene_category_definitions: {len(sections)} 个段落")
            except Exception as e:
                logger.warning(f"[Indexer] scene_category_definitions 加载失败: {e}")

        return docs

    def _load_strategy(self) -> List[Dict]:
        """加载 l3_strategy/ 策略文档 (MD分段 + JSON结构化)"""
        docs = []
        strategy_dir = self._root / "l3_strategy"
        if not strategy_dir.exists():
            return docs

        # 1. Markdown 文档分段
        for md_file in strategy_dir.glob("*.md"):
            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()

                sections = content.split("\n## ")
                title = sections[0].replace("# ", "").split("\n")[0].strip()

                for i, section in enumerate(sections):
                    if not section.strip():
                        continue
                    section_title = section.split("\n")[0].strip().replace("## ", "")
                    section_text = "\n".join(section.split("\n")[1:]).strip()
                    if len(section_text) < 20:
                        continue

                    docs.append({
                        "id": f"strategy_{md_file.stem}_{i}",
                        "title": f"{title} — {section_title}" if section_title else title,
                        "text": section_text,
                        "keywords": [],
                    })
                logger.info(f"[Indexer] l3_strategy/{md_file.name}: {len(docs)} 个段落")
            except Exception as e:
                logger.warning(f"[Indexer] {md_file} 加载失败: {e}")

        # 2. 操作模式 (operation_patterns.json)
        patterns_path = strategy_dir / "operation_patterns.json"
        if patterns_path.exists():
            try:
                with open(patterns_path, "r", encoding="utf-8") as f:
                    patterns_data = json.load(f)
                patterns = patterns_data.get("patterns", {})
                for pid, pat in patterns.items():
                    if not isinstance(pat, dict):
                        continue
                    title = pat.get("name", pid)
                    steps = pat.get("standard_steps", [])
                    template = pat.get("dispatch_command_template", "")
                    keywords = pat.get("applicable_scenarios", [])

                    docs.append({
                        "id": pid,
                        "title": f"操作模式: {title}",
                        "text": f"{title}。步骤: {'; '.join(steps)}。命令模板: {template}",
                        "keywords": [title] + keywords,
                    })
                logger.info(f"[Indexer] l3_strategy/operation_patterns: {len(patterns)} 个模式")
            except Exception as e:
                logger.warning(f"[Indexer] operation_patterns 加载失败: {e}")

        # 3. 限速数据 (speed_limits.json)
        sl_path = strategy_dir / "speed_limits.json"
        if sl_path.exists():
            try:
                with open(sl_path, "r", encoding="utf-8") as f:
                    sl_data = json.load(f)
                entries = sl_data.get("speed_limits", [])
                for entry in entries:
                    scene_id = entry.get("scene_id", "")
                    scene_name = entry.get("scene_name", "")
                    category = entry.get("category", "")
                    subs = entry.get("sub_entries", [])

                    conditions = []
                    speeds = []
                    for sub in subs:
                        cond = sub.get("condition", "")
                        sv = sub.get("speed_value", {})
                        speed_value = sv.get("value_kmh")
                        if cond:
                            conditions.append(cond)
                        if sv.get("raw"):
                            speeds.append(f"{cond}→{sv['raw']}")
                        elif speed_value is not None:
                            speeds.append(f"{cond}→{speed_value}km/h")
                        elif cond:
                            speeds.append(cond)

                    docs.append({
                        "id": scene_id,
                        "title": f"限速: {scene_name} [{category}]",
                        "text": f"{scene_name} [{category}] " + " ".join(speeds[:10]),
                        "keywords": [scene_name, category] + conditions[:5],
                    })
                logger.info(f"[Indexer] l3_strategy/speed_limits: {len(entries)} 个限速场景")
            except Exception as e:
                logger.warning(f"[Indexer] speed_limits 加载失败: {e}")

        return docs

    def _load_rules(self) -> List[Dict]:
        """加载 rules/ 文本文件 (分段)"""
        docs = []
        rules_dir = self._root / "rules"
        if not rules_dir.exists():
            return docs

        # 规则文件的分段关键词
        _cn_numbers = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
                       "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八",
                       "十九", "二十", "二十一", "二十二", "二十三", "二十四", "二十五",
                       "二十六", "二十七", "二十八", "二十九", "三十"]
        SECTION_MARKERS = {
            "emergency_handbook.md": [f"{n}、" for n in _cn_numbers],
            "operational_rules.md": ["## "],
        }

        for md_file in rules_dir.glob("*.md"):
            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()

                markers = SECTION_MARKERS.get(md_file.name, ["\n\n"])
                sections = self._split_by_markers(content, markers)

                for i, section in enumerate(sections):
                    if len(section) < 30:
                        continue
                    # 提取标题
                    title_line = section.strip().split("\n")[0][:80]
                    docs.append({
                        "id": f"rule_{md_file.stem}_{i}",
                        "title": title_line,
                        "text": section[:1500],
                        "keywords": [],
                    })

                logger.info(f"[Indexer] rules/{md_file.name}: {len(docs)} 个段落")
            except Exception as e:
                logger.warning(f"[Indexer] {md_file} 加载失败: {e}")

        return docs

    def _load_cases(self) -> List[Dict]:
        """加载 l4_cases/ 历史案例 (仅元数据, 不含完整案例)"""
        docs = []
        cases_dir = self._root / "l4_cases"
        if not cases_dir.exists():
            return docs

        case_schema_path = cases_dir / "case_schema.json"
        if case_schema_path.exists():
            try:
                with open(case_schema_path, "r", encoding="utf-8") as f:
                    schema = json.load(f)
                docs.append({
                    "id": "case_schema",
                    "title": "案例数据结构 (case_schema.json)",
                    "text": json.dumps(schema, ensure_ascii=False)[:2000],
                    "keywords": [],
                })
            except Exception:
                pass

        # 索引元数据
        index_path = cases_dir / "index.json"
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    index = json.load(f)
                cases = index.get("cases", index.get("active_cases", []))
                for case in cases:
                    case_id = case.get("case_id", "")
                    fingerprint = case.get("scenario_fingerprint", {})
                    docs.append({
                        "id": case_id,
                        "title": f"案例 {case_id}: {fingerprint.get('scene_category', '')} {fingerprint.get('fault_type', '')}",
                        "text": json.dumps(case, ensure_ascii=False)[:2000],
                        "keywords": [
                            fingerprint.get("scene_category", ""),
                            fingerprint.get("fault_type", ""),
                            fingerprint.get("location_code", ""),
                        ],
                    })
                logger.info(f"[Indexer] l4_cases: {len(docs)} 个案例")
            except Exception as e:
                logger.warning(f"[Indexer] cases index 加载失败: {e}")

        return docs

    def _load_reference(self) -> List[Dict]:
        """加载 reference/ 参考文本"""
        docs = []
        ref_dir = self._root / "reference"
        if not ref_dir.exists():
            return docs

        for md_file in ref_dir.glob("*.md"):
            try:
                with open(md_file, "r", encoding="utf-8") as f:
                    content = f.read()

                # 按换行分段
                lines = content.strip().split("\n")
                for i, line in enumerate(lines):
                    line = line.strip()
                    if len(line) > 20:
                        docs.append({
                            "id": f"ref_{md_file.stem}_{i}",
                            "title": line[:80],
                            "text": line,
                            "keywords": [],
                        })
                logger.info(f"[Indexer] reference/{md_file.name}: {len(docs)} 行")
            except Exception as e:
                logger.warning(f"[Indexer] {md_file} 加载失败: {e}")

        return docs

    @staticmethod
    def _split_by_markers(text: str, markers: List[str]) -> List[str]:
        """按标记分段文本"""
        if not markers:
            return [text]

        # 找到所有标记位置
        positions = []
        for marker in markers:
            pos = text.find(marker)
            while pos != -1:
                positions.append(pos)
                pos = text.find(marker, pos + 1)

        if not positions:
            return [text]

        positions.sort()
        sections = []
        for i in range(len(positions)):
            start = positions[i]
            end = positions[i + 1] if i + 1 < len(positions) else len(text)
            sections.append(text[start:end])
        return sections


def build_all_indexes(
    force_rebuild: bool = False,
    knowledge_root: str = KNOWLEDGE_ROOT,
    output_dir: str = INDEX_OUTPUT_DIR
) -> bool:
    """
    构建所有知识库嵌入索引

    Args:
        force_rebuild: 是否强制重建 (忽略已有索引)
        knowledge_root: 知识库根目录
        output_dir: 索引输出目录

    Returns:
        bool: 是否全部构建成功
    """
    # 延迟导入, 避免启动时加载
    from railway_agent.rag.local_embedder import init_embedder, get_embedder
    from railway_agent.rag.vector_store import VectorStore

    # 检查是否需要重建
    os.makedirs(output_dir, exist_ok=True)

    # 初始化嵌入模型
    logger.info("[IndexBuilder] 初始化嵌入模型...")
    if not init_embedder():
        logger.error("[IndexBuilder] 嵌入模型初始化失败")
        return False

    embedder = get_embedder()
    identity = embedder.index_identity
    from railway_agent.rag.index_manifest import write_index_manifest
    index_pairs = []

    # 加载知识库
    logger.info("[IndexBuilder] 加载知识库文档...")
    loader = KnowledgeLoader(knowledge_root)
    all_docs = loader.load_all()

    total_docs = sum(len(docs) for docs in all_docs.values())
    logger.info(f"[IndexBuilder] 总计 {total_docs} 个文档, {len(all_docs)} 个分类")

    # 为每个分类构建索引
    for category, docs in all_docs.items():
        if not docs:
            logger.info(f"[IndexBuilder] {category}: 无文档, 跳过")
            continue

        index_path = os.path.join(output_dir, f"{category}.index")
        meta_path = os.path.join(output_dir, f"{category}.meta.json")
        index_pairs.append((index_path, meta_path))

        if not force_rebuild and os.path.exists(index_path) and os.path.exists(meta_path):
            try:
                existing = VectorStore(dim=embedder.dim)
                with open(meta_path, "r", encoding="utf-8") as handle:
                    metadata = json.load(handle)
                if metadata == docs and existing.load(index_path, meta_path, expected_identity=identity):
                    logger.info("[IndexBuilder] %s: 索引与当前文档一致，跳过", category)
                    continue
            except (ValueError, OSError, RuntimeError):
                logger.warning("[IndexBuilder] %s: 索引不可用，重新构建", category, exc_info=True)

        logger.info(f"[IndexBuilder] 构建 {category} 索引 ({len(docs)} 文档)...")

        store = VectorStore(dim=embedder.dim)
        texts = [doc["text"] for doc in docs]
        # 运行时从元数据重建候选正文，必须与嵌入文本保留同一文档。
        metas = [dict(doc) for doc in docs]

        vectors = embedder.encode_batch(texts, normalize=True, show_progress=True)
        store.add(vectors, metas)
        store.save(index_path, meta_path)

        logger.info(f"[IndexBuilder] {category}: 索引已保存 -> {index_path}")

    write_index_manifest(index_pairs, identity, output_dir)
    logger.info(f"[IndexBuilder] 全部索引及身份清单构建完成! 输出目录: {output_dir}")
    return True


# ------------------------------------------------------------------
# CLI
# ------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
                        stream=sys.stderr)
    # 同时输出到 stderr 和 stdout 以确保可见
    import traceback

    print("=" * 60)
    print("知识库索引构建器")
    print("=" * 60)

    force = "--force" in sys.argv
    print(f"强制重建: {force}")

    try:
        ok = build_all_indexes(force_rebuild=force)
        if ok:
            print("\n索引构建成功!")
            print("索引文件位于: knowledge/indexes/embeddings/")
        else:
            print("\n索引构建失败! 请检查上述错误信息。")
            print("常见原因:")
            print("  1. BGE-M3 模型路径不存在: models/bge-m3/BAAI/bge-m3")
            print("  2. sentence-transformers 未安装: pip install sentence-transformers")
            print("  3. GPU 内存不足, 尝试 CPU 模式")
            sys.exit(1)
    except Exception as e:
        print(f"\n索引构建异常: {type(e).__name__}: {e}")
        traceback.print_exc()
        sys.exit(1)
