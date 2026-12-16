# -*- coding: utf-8 -*-
"""调度员操作指南检索器（第二十六迭代自 workflow/layer1_data_modeling.py 迁入，行为零变）

混合检索优先、关键词兜底、内置兜底知识库三级；混合检索器在 __init__ 内函数级导入，
与本模块无模块级依赖。
"""

import json
import os
from typing import Any, Dict, List, Optional

from ._core import logger

# 调度员操作指南检索器（关键词匹配版）【规则方法】
class DispatcherOperationGuideRetriever:
    """
    调度员操作指南检索器
    基于关键词匹配，从知识库(operations/目录)中检索调度员操作指南
    """

    def __init__(self):
        self.knowledge_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
            'knowledge'
        )
        self.knowledge_base = self._load_operation_knowledge()
        # 初始化混合检索器（多路召回 + 语义增强）
        from .hybrid_retriever import HybridOperationRetriever
        self._hybrid = HybridOperationRetriever(use_embedding=True)

    def _load_operation_knowledge(self) -> Dict[str, Any]:
        """
        加载调度员操作知识库
        优先从operations/目录的JSON文件加载，fallback到内置知识
        """
        knowledge = {}

        # 1. 尝试从operations/目录加载JSON知识库
        operations_dir = os.path.join(self.knowledge_dir, "operations")
        if os.path.exists(operations_dir):
            try:
                knowledge = self._load_from_operations_dir(operations_dir)
                if knowledge:
                    logger.info(f"[L1] 从operations目录加载了 {len(knowledge)} 个操作知识库")
                    return knowledge
            except Exception as e:
                logger.warning(f"[L1] 加载operations目录失败: {e}")

        # 2. Fallback: 使用内置知识
        knowledge = self._get_fallback_knowledge()
        return knowledge

    def _load_from_operations_dir(self, operations_dir: str) -> Dict[str, Any]:
        """从operations/目录递归加载JSON格式知识库（支持子文件夹层级）"""
        knowledge = {}
        loaded_files = 0
        try:
            for root, _, files in os.walk(operations_dir):
                for filename in files:
                    if not filename.endswith('.json'):
                        continue
                    filepath = os.path.join(root, filename)
                    rel_path = os.path.relpath(filepath, operations_dir)
                    try:
                        with open(filepath, 'r', encoding='utf-8') as f:
                            data = json.load(f)

                        # 解析JSON知识库（支持两种结构：有scenes数组 或 直接是单场景）
                        scenes = data.get('scenes', [])
                        if not scenes and 'scene_id' in data:
                            scenes = [data]

                        for scene in scenes:
                            scene_id = scene.get('scene_id', '')
                            scene_name = scene.get('scene_name', '')
                            category = scene.get('category', '')

                            # 提取关键词（primary权重高，secondary权重低）
                            keywords_data = scene.get('keywords', {})
                            keywords_primary = keywords_data.get('primary', [])
                            keywords_secondary = keywords_data.get('secondary', [])
                            keywords_all = list(keywords_primary)
                            synonyms = keywords_data.get('synonyms', {})
                            for syn_list in synonyms.values():
                                keywords_all.extend(syn_list)

                            # 提取操作步骤（保留step结构，不再flatten）
                            steps = []
                            for op in scene.get('operations', []):
                                steps.append({
                                    "step_id": op.get('step_id', 0),
                                    "phase": op.get('phase', ''),
                                    "priority": op.get('priority', 'medium'),
                                    "time_limit": op.get('time_limit', ''),
                                    "actions": op.get('actions', [])
                                })

                            # 提取关键要点（key_notes）用于辅助匹配
                            key_notes = scene.get('key_notes', [])

                            knowledge[scene_name] = {
                                "scene_id": scene_id,
                                "category": category,
                                "keywords_primary": keywords_primary,
                                "keywords_secondary": keywords_secondary,
                                "keywords_all": keywords_all,
                                "steps": steps,
                                "key_notes": key_notes,
                                "source": f"operations/{rel_path}"
                            }
                        loaded_files += 1
                    except Exception as e:
                        logger.warning(f"[L1] 加载 {rel_path} 失败: {e}")
            logger.info(f"[L1] 从operations目录递归加载了 {loaded_files} 个知识库文件，共 {len(knowledge)} 个场景")
        except Exception as e:
            logger.warning(f"[L1] 读取operations目录失败: {e}")

        return knowledge

    def _get_fallback_knowledge(self) -> Dict[str, Any]:
        """Fallback: 内置的默认知识库（当无法加载JSON时使用，结构与JSON加载保持一致）"""
        knowledge = {
            "大风天气行车组织": {
                "scene_id": "FALLBACK_WIND",
                "category": "自然灾害",
                "keywords_primary": ["大风", "风速", "侧风", "台风", "强风"],
                "keywords_secondary": ["限速", "报警"],
                "keywords_all": ["大风", "风速", "侧风", "台风", "强风", "限速", "报警"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "立即确认大风报警地点（区段、里程）",
                            "确认风速监测子系统显示的风速值",
                            "根据风速设置列控限速：15-20m/s限速200km/h，20-25m/s限速120km/h，>25m/s禁止运行",
                            "立即呼叫已进入区间的列车司机，通知限速要求",
                            "若显示禁止运行报警，立即命令列车停车",
                            "持续监控风速变化，每5分钟确认一次"
                        ]
                    }
                ],
                "key_notes": ["大风天气需持续监控风速变化"],
                "source": "内置知识库"
            },
            "雨天天气行车组织": {
                "scene_id": "FALLBACK_RAIN",
                "category": "自然灾害",
                "keywords_primary": ["大雨", "暴雨", "降雨", "洪水", "积水"],
                "keywords_secondary": ["限速", "扣停"],
                "keywords_all": ["大雨", "暴雨", "降雨", "洪水", "积水", "限速", "扣停"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "立即确认降雨报警地点和等级",
                            "确认降雨量监测数据（小时雨量/连续雨量）",
                            "根据警戒等级执行限速或扣停",
                            "暴雨持续期间每10分钟确认一次雨量数据",
                            "解除警戒后逐步恢复常速运行"
                        ]
                    }
                ],
                "key_notes": ["暴雨期间需密切监控雨量数据"],
                "source": "内置知识库"
            },
            "冰雪天气行车组织": {
                "scene_id": "FALLBACK_ICE",
                "category": "自然灾害",
                "keywords_primary": ["冰雪", "结冰", "冻雨", "降雪", "道岔冻结", "覆冰"],
                "keywords_secondary": ["限速", "融雪"],
                "keywords_all": ["冰雪", "结冰", "冻雨", "降雪", "道岔冻结", "覆冰", "限速", "融雪"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "立即确认冰雪天气报警地点和类型",
                            "根据冰雪情况设置列控限速",
                            "冰雪天气持续期间每15分钟确认一次设备状态",
                            "降雪结束后组织添乘检查线路状况"
                        ]
                    }
                ],
                "key_notes": ["冰雪天气注意道岔融雪装置状态"],
                "source": "内置知识库"
            },
            "设备故障行车": {
                "scene_id": "FALLBACK_FAULT",
                "category": "设备故障行车",
                "keywords_primary": ["设备故障", "信号故障", "接触网故障", "线路故障", "道岔故障"],
                "keywords_secondary": ["扣停", "抢修"],
                "keywords_all": ["设备故障", "信号故障", "接触网故障", "线路故障", "道岔故障", "扣停", "抢修"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "立即扣停后续列车",
                            "确认故障类型和影响范围",
                            "通知相关设备管理部门",
                            "评估故障恢复时间",
                            "调整后续列车时刻表"
                        ]
                    }
                ],
                "key_notes": ["设备故障需第一时间扣停列车"],
                "source": "内置知识库"
            },
            "临时限速调度": {
                "scene_id": "FALLBACK_LIMIT",
                "category": "自然灾害",
                "keywords_primary": ["临时限速", "限速运行", "限速命令"],
                "keywords_secondary": ["列控", "调度命令"],
                "keywords_all": ["临时限速", "限速运行", "限速命令", "列控", "调度命令"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "确认限速区段和限速值",
                            "计算受影响列车数量和延误时间",
                            "设置列控限速",
                            "调整列车发车时间",
                            "发布限速调度命令"
                        ]
                    }
                ],
                "key_notes": ["临时限速需发布正式调度命令"],
                "source": "内置知识库"
            },
            "区间封锁处置": {
                "scene_id": "FALLBACK_BLOCK",
                "category": "非正常行车",
                "keywords_primary": ["区间封锁", "线路封锁", "封锁区间"],
                "keywords_secondary": ["停运", "绕行"],
                "keywords_all": ["区间封锁", "线路封锁", "封锁区间", "停运", "绕行"],
                "steps": [
                    {
                        "step_id": 1,
                        "phase": "立即处置",
                        "priority": "critical",
                        "time_limit": "立即",
                        "actions": [
                            "确认封锁区段和原因",
                            "停止新列车发车",
                            "区间内列车就近停靠",
                            "启动应急预案"
                        ]
                    }
                ],
                "key_notes": ["区间封锁期间禁止进入封锁区段"],
                "source": "内置知识库"
            }
        }
        return knowledge

    # 场景类别到知识库category的映射（解决L1提取的scene_category与知识库category不一致问题）
    SCENE_CATEGORY_TO_CATEGORIES = {
        "临时限速": ["自然灾害"],
        "区间封锁": ["非正常行车", "自然灾害"],
        "突发故障": ["设备故障行车", "非正常行车"],
        "设备故障": ["设备故障行车"],
        "救援组织": ["救援组织"],
        "自然灾害": ["自然灾害"],
    }

    def _extract_match_terms(self, text: str) -> List[str]:
        """从文本中提取有意义的中文匹配关键词（解决split对中文无效的问题）"""
        import re
        text = text.lower()
        # 提取2-6个连续中文字符作为候选词
        terms = set(re.findall(r'[\u4e00-\u9fff]{2,6}', text))
        # 同时提取英文/数字组合（如G1563）
        terms.update(re.findall(r'[a-z]+\d+', text))
        # 加入常见铁路术语（如果文本中包含）
        common_terms = ["暴雨", "大雨", "限速", "封锁", "故障", "延误", "晚点", "设备", "信号", "接触网", "道岔", "大风", "冰雪", "地震", "异物", "火灾", "救援", "备用", "临客"]
        for term in common_terms:
            if term in text:
                terms.add(term)
        return list(terms)

    def _calc_match_score(self, scene_name: str, knowledge: Dict[str, Any], query: str, fault_type: str, user_input: str) -> int:
        """计算单条知识库的匹配分数（抽取为独立方法便于复用）"""
        score = 0
        query_terms = self._extract_match_terms(query)
        input_terms = self._extract_match_terms(user_input)

        # primary 关键词匹配（权重3）
        for kw in knowledge.get("keywords_primary", []):
            if kw.lower() in query:
                score += 3

        # secondary 关键词匹配（权重1）
        for kw in knowledge.get("keywords_secondary", []):
            if kw.lower() in query:
                score += 1

        # fault_type 匹配 scene_name（权重5）
        if fault_type and fault_type.lower() in scene_name.lower():
            score += 5

        # fault_type 匹配 keywords_primary（权重4，高权重确保故障类型优先）
        if fault_type:
            ft = fault_type.lower()
            for kw in knowledge.get("keywords_primary", []):
                if ft in kw.lower() or kw.lower() in ft:
                    score += 4

        # 用户输入关键词匹配 scene_name（权重2）
        for term in input_terms:
            if term in scene_name.lower():
                score += 2

        # key_notes 辅助匹配（权重0.5）
        for note in knowledge.get("key_notes", []):
            note_lower = note.lower()
            for term in query_terms:
                if term in note_lower:
                    score += 0.5

        return score

    def retrieve_operations(self, scene_category: str, fault_type: str, user_input: str) -> Optional[Dict[str, Any]]:
        """
        检索调度员操作指南（混合检索策略）
        优先使用 HybridOperationRetriever（多路召回+语义融合），
        不可用时回退到传统关键词匹配。

        Args:
            scene_category: 场景大类（自然灾害/设备故障行车/非正常行车/救援组织）
            fault_type: 故障类型（大风/暴雨/接触网跳闸等）
            user_input: 用户原始输入

        Returns:
            最佳匹配的操作指南字典
        """
        # --- 第一优先：混合检索器（语义+统计+关键词融合） ---
        if self._hybrid is not None:
            try:
                result = self._hybrid.retrieve(scene_category, fault_type, user_input)
                if result is not None:
                    # 将 match_details 记录到日志，便于调试
                    details = result.get("match_details", {})
                    logger.info(
                        f"[L1] 混合检索命中: {result['scene_name']} "
                        f"(融合={details.get('fusion_score', 0):.3f}, "
                        f"语义={details.get('semantic_score', 0):.3f}, "
                        f"TF-IDF={details.get('tfidf_score', 0):.3f}, "
                        f"关键词={details.get('keyword_score', 0):.3f})"
                    )
                    return result
            except Exception as e:
                logger.warning(f"[L1] 混合检索异常，回退到关键词匹配: {e}")

        # --- Fallback: 传统关键词匹配（保留作为保底） ---
        if not self.knowledge_base:
            return None

        query = f"{fault_type} {user_input}".lower()

        # Step 1: Category 预过滤（支持映射表扩展）
        candidates = {}
        matched_categories = set()
        if scene_category:
            matched_categories = set(self.SCENE_CATEGORY_TO_CATEGORIES.get(scene_category, [scene_category]))

        for scene_name, knowledge in self.knowledge_base.items():
            cat = knowledge.get("category", "")
            if not scene_category:
                candidates[scene_name] = knowledge
                continue
            if scene_category == cat or scene_category in cat or cat in scene_category or cat in matched_categories:
                candidates[scene_name] = knowledge

        if not candidates:
            candidates = self.knowledge_base

        # Step 2: 关键词加权匹配
        best_match = None
        best_score = -1
        best_fault_match_count = 0

        for scene_name, knowledge in candidates.items():
            score = self._calc_match_score(scene_name, knowledge, query, fault_type, user_input)
            fault_match_count = 0
            if fault_type:
                ft = fault_type.lower()
                for kw in knowledge.get("keywords_primary", []) + knowledge.get("keywords_secondary", []):
                    if ft in kw.lower() or kw.lower() in ft:
                        fault_match_count += 1
            if score > best_score or (score == best_score and fault_match_count > best_fault_match_count):
                best_score = score
                best_fault_match_count = fault_match_count
                filtered_steps = [
                    s for s in knowledge.get("steps", [])
                    if s.get("priority") in ("critical", "high")
                ]
                if not filtered_steps and knowledge.get("steps"):
                    filtered_steps = knowledge["steps"][:2]
                best_match = {
                    "scene_name": scene_name,
                    "scene_id": knowledge.get("scene_id", ""),
                    "category": knowledge.get("category", ""),
                    "steps": filtered_steps,
                    "key_notes": knowledge.get("key_notes", []),
                    "source": knowledge["source"],
                    "match_score": score
                }

        # Fallback: 全库二次扫描
        if best_score <= 0:
            for scene_name, knowledge in self.knowledge_base.items():
                if scene_name in candidates:
                    continue
                score = self._calc_match_score(scene_name, knowledge, query, fault_type, user_input)
                fault_match_count = 0
                if fault_type:
                    ft = fault_type.lower()
                    for kw in knowledge.get("keywords_primary", []) + knowledge.get("keywords_secondary", []):
                        if ft in kw.lower() or kw.lower() in ft:
                            fault_match_count += 1
                if score > best_score or (score == best_score and fault_match_count > best_fault_match_count):
                    best_score = score
                    best_fault_match_count = fault_match_count
                    filtered_steps = [
                        s for s in knowledge.get("steps", [])
                        if s.get("priority") in ("critical", "high")
                    ]
                    if not filtered_steps and knowledge.get("steps"):
                        filtered_steps = knowledge["steps"][:2]
                    best_match = {
                        "scene_name": scene_name,
                        "scene_id": knowledge.get("scene_id", ""),
                        "category": knowledge.get("category", ""),
                        "steps": filtered_steps,
                        "key_notes": knowledge.get("key_notes", []),
                        "source": knowledge["source"],
                        "match_score": score
                    }

        return best_match if best_score > 0 else None

    def format_operations_for_display(self, operations_data: Dict[str, Any]) -> str:
        """格式化操作指南为显示文本（按step分组）"""
        if not operations_data:
            return ""

        lines = [
            f"\n【调度员操作指南 - {operations_data['scene_name']}】",
            f"来源：{operations_data['source']}\n"
        ]

        steps = operations_data.get("steps", [])
        for step in steps:
            phase = step.get("phase", "")
            priority = step.get("priority", "")
            time_limit = step.get("time_limit", "")
            actions = step.get("actions", [])
            if not actions:
                continue
            # step标题
            header = f"\n【{phase}】"
            if priority:
                header += f" 优先级:{priority}"
            if time_limit:
                header += f" 时限:{time_limit}"
            lines.append(header)
            # actions
            for action in actions:
                lines.append(f"  {action}")

        return "\n".join(lines)
