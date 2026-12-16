"""Load the structured and legacy knowledge sources used at query time."""
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)


# ============== 路径常量 ==============

BASE_KNOWLEDGE_DIR = str(Path(__file__).absolute().parents[2] / "knowledge")

L1_FOUNDATION_DIR = os.path.join(BASE_KNOWLEDGE_DIR, "l1_foundation")
L2_PROCEDURES_DIR = os.path.join(BASE_KNOWLEDGE_DIR, "operations")
L3_STRATEGY_DIR = os.path.join(BASE_KNOWLEDGE_DIR, "l3_strategy")
INDEXES_DIR = os.path.join(BASE_KNOWLEDGE_DIR, "indexes")


# ============== 知识加载器 ==============

class KnowledgeLoader:
    """四层知识库加载器"""

    def __init__(self, knowledge_dir: str = BASE_KNOWLEDGE_DIR):
        self.knowledge_dir = knowledge_dir
        self.l1_dir = os.path.join(knowledge_dir, "l1_foundation")
        self.l2_dir = os.path.join(knowledge_dir, "operations")
        self.l3_dir = os.path.join(knowledge_dir, "l3_strategy")
        self.indexes_dir = os.path.join(knowledge_dir, "indexes")

        self.glossary: Dict[str, Any] = {}
        self.regulations: Dict[str, Any] = {}
        self.cross_refs: Dict[str, Any] = {}
        self.retrieval_config: Dict[str, Any] = {}
        self.strategy_texts: Dict[str, str] = {}
        self.operations_knowledge: Dict[str, str] = {}
        self.legacy_texts: Dict[str, str] = {}
        self.cases_knowledge: Dict[str, Dict] = {}  # v2.6: l4_cases数据
        # v3: L1 结构化数据（站码、拓扑、列车注册表、时刻表）
        self.station_code_map: Dict[str, Any] = {}
        self.topology: Dict[str, Any] = {}
        self.train_registry: Dict[str, Any] = {}
        self.timetable: Dict[str, Any] = {}
        self.structured_search_texts: Dict[str, str] = {}  # 转为可检索文本

        self._load_all()

    def _load_all(self):
        """加载全部知识层"""
        self._load_l1_foundation()
        self._load_l1_structured()   # v3: 站码/拓扑/列车注册表
        self._load_l3_strategy()
        self._load_indexes()
        self._load_l4_cases()
        self._load_legacy_operations()
        self._load_legacy_texts()
        logger.info(
            f"[KnowledgeLoader] 加载完成: "
            f"术语{len(self.glossary)}条, 法规{len(self.regulations)}条, "
            f"场景{len(self.operations_knowledge)}个, 策略{len(self.strategy_texts)}份, "
            f"案例{len(self.cases_knowledge)}条, "
            f"站码{len(self.station_code_map.get('stations',[]))}站, "
            f"列车{len(self.train_registry.get('train_ids',[]))}列"
        )

    # ---------- L1 结构化数据 (v3) ----------

    def _load_l1_structured(self):
        """加载L1结构化知识: 站码映射、拓扑、列车注册表"""
        # 1. 站码映射
        sc_path = os.path.join(self.l1_dir, "station_code_map.json")
        if os.path.exists(sc_path):
            try:
                with open(sc_path, "r", encoding="utf-8") as f:
                    self.station_code_map = json.load(f)
                # 构建可检索文本: "北京西 BJX 始发站; 涿州东 ZBD 中间站; ..."
                parts = []
                for s in self.station_code_map.get("stations", []):
                    aliases = "、".join(s.get("aliases", []))
                    alias_str = f"({aliases})" if aliases else ""
                    parts.append(f"{s['name']}{alias_str} {s['code']}")
                self.structured_search_texts["station_codes"] = "京广高铁车站: " + "; ".join(parts)
                logger.info(f"[L1-Structured] 站码映射: {len(self.station_code_map.get('stations',[]))}站")
            except Exception as e:
                logger.warning(f"[L1-Structured] station_code_map加载失败: {e}")

        # 2. 拓扑
        topo_path = os.path.join(self.l1_dir, "topology.json")
        if os.path.exists(topo_path):
            try:
                with open(topo_path, "r", encoding="utf-8") as f:
                    self.topology = json.load(f)
                seq = self.topology.get("station_sequence", [])
                sections = self.topology.get("sections", [])
                self.structured_search_texts["topology"] = (
                    f"线路: {'→'.join(seq)}; "
                    f"区间: {', '.join(sections)}"
                )
                logger.info(f"[L1-Structured] 拓扑: {len(seq)}站, {len(sections)}区间")
            except Exception as e:
                logger.warning(f"[L1-Structured] topology加载失败: {e}")

        # 3. 列车注册表
        tr_path = os.path.join(self.l1_dir, "train_registry.json")
        if os.path.exists(tr_path):
            try:
                with open(tr_path, "r", encoding="utf-8") as f:
                    self.train_registry = json.load(f)
                train_ids = self.train_registry.get("train_ids", [])
                self.structured_search_texts["train_registry"] = (
                    f"注册列车({len(train_ids)}列): {', '.join(train_ids)}"
                )
                logger.info(f"[L1-Structured] 列车注册表: {len(train_ids)}列")
            except Exception as e:
                logger.warning(f"[L1-Structured] train_registry加载失败: {e}")

        # 4. 时刻表
        tt_path = os.path.join(self.l1_dir, "timetable.json")
        if os.path.exists(tt_path):
            try:
                with open(tt_path, "r", encoding="utf-8") as f:
                    self.timetable = json.load(f)
                search_text = self.timetable.get("search_text", "")
                if search_text:
                    self.structured_search_texts["timetable"] = search_text
                logger.info(f"[L1-Structured] 时刻表: {len(self.timetable.get('trains_schedule',[]))}列")
            except Exception as e:
                logger.warning(f"[L1-Structured] timetable加载失败: {e}")

        # 将结构化知识注入 legacy_texts，使其可被 ThreeStageRetriever 关键词检索
        for key, text in self.structured_search_texts.items():
            self.legacy_texts[f"l1_structured_{key}"] = text
        if self.structured_search_texts:
            logger.info(f"[L1-Structured] 已注入 {len(self.structured_search_texts)} 条结构化知识到检索管线")

    # ---------- L1: 术语+规章 ----------

    def _load_l1_foundation(self):
        """加载L1基础术语和规章"""
        # glossary.json
        glossary_path = os.path.join(self.l1_dir, "glossary.json")
        if os.path.exists(glossary_path):
            try:
                with open(glossary_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for term in data.get("terms", []):
                    term_id = term.get("term_id", "")
                    if term_id:
                        self.glossary[term_id] = term
                logger.info(f"[L1] 加载术语表: {len(self.glossary)}条")
            except Exception as e:
                logger.warning(f"[L1] glossary加载失败: {e}")

        # 加载所有法规JSON文件（regulations_national + regulations_bureau_xg）
        reg_count = 0
        for reg_filename in ["regulations_national.json", "regulations_bureau_xg.json",
                             "regulations_index.json"]:  # 兼容旧文件名
            reg_path = os.path.join(self.l1_dir, reg_filename)
            if not os.path.exists(reg_path):
                continue
            try:
                with open(reg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for reg in data.get("regulations", []):
                    article_id = reg.get("article_id", "")
                    if not article_id:
                        continue
                    doc_alias = reg.get("doc_alias", "")
                    # 去重：同一article_id只保留第一个（技规优先）
                    if article_id in self.regulations:
                        continue
                    self.regulations[article_id] = {
                        "article_id": article_id,
                        "article_number": reg.get("article_number", ""),
                        "doc_alias": doc_alias or "技规",
                        "doc_part": reg.get("doc_part", ""),
                        "title": (reg.get("title", "") or "")[:200],
                        "content_full": reg.get("content_full", ""),
                        "keywords": reg.get("keywords", []),
                        "scenario_refs": reg.get("scenario_refs", []),
                        "hierarchy": reg.get("hierarchy", {}),
                        "source_file": reg_filename,
                    }
                    reg_count += 1
            except Exception as e:
                logger.warning(f"[L1] {reg_filename}加载失败: {e}")
        if reg_count > 0:
            logger.info(f"[L1] 加载法规索引: {reg_count}条 (来自多个法规文件)")

    # ---------- L3: 策略 ----------

    def _load_l3_strategy(self):
        """加载L3策略文本"""
        if not os.path.exists(self.l3_dir):
            return
        for filename in os.listdir(self.l3_dir):
            if not filename.endswith(".md"):
                continue
            filepath = os.path.join(self.l3_dir, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    self.strategy_texts[filename[:-3]] = f.read()
            except Exception as e:
                logger.warning(f"[L3] 加载失败 {filename}: {e}")
        logger.info(f"[L3] 加载策略: {len(self.strategy_texts)}份")

    # ---------- 索引 ----------

    def _load_indexes(self):
        """加载交叉引用索引"""
        # cross_references.json（精简版）
        cr_path = os.path.join(self.indexes_dir, "cross_references.json")
        if os.path.exists(cr_path):
            try:
                with open(cr_path, "r", encoding="utf-8") as f:
                    self.cross_refs = json.load(f)
                logger.info(
                    f"[Indexes] 加载交叉引用: "
                    f"场景{len(self.cross_refs.get('by_scenario', []))}, "
                    f"术语{len(self.cross_refs.get('by_term', []))}, "
                    f"法规{len(self.cross_refs.get('by_regulation', []))}"
                )
            except Exception as e:
                logger.warning(f"[Indexes] cross_references加载失败: {e}")

        # retrieval_config.json
        cfg_path = os.path.join(self.l1_dir, "retrieval_config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    self.retrieval_config = json.load(f)
            except Exception as e:
                logger.warning(f"[Indexes] retrieval_config加载失败: {e}")

    # ---------- L4: 案例库 ----------

    def _load_l4_cases(self):
        """加载L4历史调度案例（v2.6: 打通l4_cases→检索管线）"""
        l4_dir = os.path.join(self.knowledge_dir, "l4_cases")
        if not os.path.exists(l4_dir):
            return
        # 与类案工具共用有效完整记录口径，索引摘要不替代来源。
        from railway_agent.case_retriever import CaseRetriever
        index_path = os.path.join(l4_dir, "index.json")
        cases_dir = os.path.join(l4_dir, "cases")
        cases = CaseRetriever(cases_dir=cases_dir, index_file=index_path)._load_all_cases()
        self.cases_knowledge = {case["case_id"]: case for case in cases if case.get("case_id")}
        logger.info(f"[L4] 加载有效完整案例: {len(self.cases_knowledge)}条")

    # ---------- 兼容旧版 ----------

    def _load_legacy_operations(self):
        """兼容加载operations目录（L2操作程序）"""
        if not os.path.exists(self.l2_dir):
            return
        count = 0
        for root, _, files in os.walk(self.l2_dir):
            for filename in files:
                if not filename.endswith(".json"):
                    continue
                filepath = os.path.join(root, filename)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    scenes = data.get("scenes", [])
                    if not scenes and "scene_id" in data:
                        scenes = [data]
                    for scene in scenes:
                        scene_name = scene.get("scene_name", scene.get("scene_id", "unknown"))
                        self.operations_knowledge[scene_name] = self._format_scene(scene)
                        count += 1
                except Exception as e:
                    logger.warning(f"[L2] 加载失败 {filename}: {e}")
        logger.info(f"[L2] 加载操作程序: {count}个场景")

    def _load_legacy_texts(self):
        """加载参考层、规则层和基础层的文本文件"""
        legacy_files = {
            # 参考层
            "reference/station_knowledge.md": "车站知识",
            "reference/timetable_knowledge.md": "时刻表知识",
            # 规则层
            "rules/operational_rules.md": "操作规则",
            "rules/emergency_handbook.md": "应急手册",
            # 基础层 (v2.4: L1概念定义)
            "l1_foundation/scene_category_definitions.md": "场景分类定义",
        }
        for rel_path, key in legacy_files.items():
            full_path = os.path.join(self.knowledge_dir, rel_path)
            if os.path.exists(full_path):
                try:
                    with open(full_path, "r", encoding="utf-8") as f:
                        self.legacy_texts[key] = f.read()
                except Exception as e:
                    logger.warning(f"[Legacy] 加载失败 {rel_path}: {e}")

    @staticmethod
    def _format_scene(scene: Dict) -> str:
        """将JSON场景格式化为文本"""
        lines = [
            f"## 场景: {scene.get('scene_name', '未知')}",
            f"类别: {scene.get('category', '未知')}",
        ]
        basis = scene.get("basis", [])
        if basis:
            lines.append(f"依据: {'; '.join(basis)}")

        keywords = scene.get("keywords", {})
        if keywords:
            primary = keywords.get("primary", [])
            secondary = keywords.get("secondary", [])
            lines.append(f"关键词: {', '.join(primary + secondary)}")

        notes = scene.get("key_notes", [])
        if notes:
            lines.append("关键要点:")
            for note in notes:
                lines.append(f"  - {note}")

        operations = scene.get("operations", [])
        if operations:
            lines.append("操作步骤:")
            for op in operations:
                phase = op.get("phase", "")
                actions = op.get("actions", [])
                if actions:
                    lines.append(f"  [{op.get('step_id', '')}] {phase}")
                    for action in actions:
                        lines.append(f"    - {action}")

        return "\n".join(lines)
