# -*- coding: utf-8 -*-
"""
Prompt管理器模块
统一管理所有LLM Prompt模板，为微调和prompt工程提供支持
"""

import logging
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime
from pathlib import Path
import json
import yaml

from railway_agent.prompts.models import (
    PromptTemplate,
    PromptTemplateType,
    PromptContext,
    PromptRequest,
    PromptResponse,
    FineTuningSample
)

logger = logging.getLogger(__name__)


class PromptManager:
    """
    Prompt管理器
    集中管理所有Prompt模板，提供模板注册、检索、填充等功能
    """

    def __init__(self):
        """初始化Prompt管理器"""
        self._templates: Dict[str, PromptTemplate] = {}
        self._fine_tuning_samples: Dict[str, FineTuningSample] = {}
        self._initialize_builtin_templates()

    def register_template(self, template: PromptTemplate):
        """
        注册Prompt模板

        Args:
            template: Prompt模板对象
        """
        self._templates[template.template_id] = template
        logger.debug(f"注册Prompt模板: {template.template_id} - {template.template_name}")

    def get_template(self, template_id: str) -> Optional[PromptTemplate]:
        """
        获取Prompt模板

        Args:
            template_id: 模板ID

        Returns:
            PromptTemplate: 模板对象，不存在返回None
        """
        return self._templates.get(template_id)

    def list_templates(self, template_type: Optional[PromptTemplateType] = None) -> List[PromptTemplate]:
        """
        列出所有模板

        Args:
            template_type: 可选，按类型过滤

        Returns:
            List[PromptTemplate]: 模板列表
        """
        templates = list(self._templates.values())
        if template_type:
            templates = [t for t in templates if t.template_type == template_type]
        return templates

    def fill_template(
        self,
        template_id: str,
        context: PromptContext,
        enable_rag: bool = False,
        rag_knowledge: Optional[List[str]] = None
    ) -> str:
        """
        填充Prompt模板

        Args:
            template_id: 模板ID
            context: Prompt上下文
            enable_rag: 是否启用RAG
            rag_knowledge: RAG知识库内容

        Returns:
            str: 填充后的完整Prompt
        """
        template = self.get_template(template_id)
        if template is None:
            raise ValueError(f"模板不存在: {template_id}")

        # 构建基础上下文字典
        context_dict = self._build_context_dict(context)

        # 添加RAG知识
        if enable_rag and rag_knowledge:
            context_dict["rag_knowledge"] = "\n".join(rag_knowledge)
            if context.rag_documents:
                context_dict["rag_documents"] = self._format_rag_documents(context.rag_documents)
        else:
            context_dict["rag_knowledge"] = ""
            context_dict["rag_documents"] = ""

        # 确保所有模板变量都有默认值
        all_vars = ["user_input", "request_id", "scene_type", "scene_category", "source_type",
                   "canonical_request", "accident_card", "network_snapshot", "dispatch_context",
                   "solver_result", "execution_result", "rag_knowledge", "rag_documents",
                   "scenario_features"]
        for var in all_vars:
            if var not in context_dict:
                context_dict[var] = ""

        # 对所有字符串值进行转义，防止模板中的花括号与 .format() 冲突
        # 创建一份转义后的字典
        escaped_dict = {}
        for key, value in context_dict.items():
            if isinstance(value, str):
                # 转义花括号：{ -> {{, } -> }}
                escaped_dict[key] = value.replace('{', '{{').replace('}', '}}')
            else:
                escaped_dict[key] = value

        try:
            filled_prompt = template.user_prompt_template.format(**escaped_dict)
        except (KeyError, ValueError) as e:
            # 详细记录错误信息以便调试
            import re
            error_str = str(e)
            # 提取缺失的变量名，处理各种错误格式
            missing_var_match = re.search(r'["\']([^"\']+)["\']', error_str)
            missing_var = missing_var_match.group(1) if missing_var_match else "unknown"
            logger.error(f"模板填充失败: {e}")
            logger.error(f"缺失变量: {missing_var}")
            logger.error(f"上下文中已有变量: {list(context_dict.keys())}")
            # 再次检查并补充缺失变量
            if missing_var in context_dict:
                context_dict[missing_var] = ""
                # 重建转义字典
                escaped_retry = {}
                for key, value in context_dict.items():
                    if isinstance(value, str):
                        escaped_retry[key] = value.replace('{', '{{').replace('}', '}}')
                    else:
                        escaped_retry[key] = value
                try:
                    filled_prompt = template.user_prompt_template.format(**escaped_retry)
                    logger.info(f"补充缺失变量后填充成功: {missing_var}")
                except Exception as e2:
                    logger.error(f"补充变量后仍失败: {e2}")
                    raise
            else:
                raise

        # 组合系统提示和用户提示
        if template.system_prompt:
            full_prompt = f"{template.system_prompt}\n\n{filled_prompt}"
        else:
            full_prompt = filled_prompt

        return full_prompt

    def validate_output(
        self,
        template_id: str,
        output: Dict[str, Any]
    ) -> Tuple[bool, List[str]]:
        """
        验证输出是否符合模板要求

        Args:
            template_id: 模板ID
            output: 输出字典

        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误列表)
        """
        template = self.get_template(template_id)
        if template is None:
            return False, [f"模板不存在: {template_id}"]

        errors = []

        # 检查必需字段
        for field in template.required_output_fields:
            if field not in output or output[field] is None:
                errors.append(f"缺少必需字段: {field}")

        # 检查Schema（如果定义）
        if template.output_schema:
            schema_errors = self._validate_schema(output, template.output_schema)
            errors.extend(schema_errors)

        return len(errors) == 0, errors

    def collect_fine_tuning_sample(
        self,
        template_id: str,
        context: PromptContext,
        expected_output: Dict[str, Any],
        model_output: Optional[Dict[str, Any]] = None,
        *,
        input_text: Optional[str] = None
    ) -> FineTuningSample:
        """
        收集微调样本

        Args:
            template_id: 模板ID
            context: 输入上下文
            expected_output: 期望输出
            model_output: 模型输出（可选）

        Returns:
            FineTuningSample: 微调样本对象
        """
        import uuid

        sample = FineTuningSample(
            sample_id=str(uuid.uuid4()),
            template_id=template_id,
            input_text=input_text if input_text is not None else self.fill_template(
                template_id, context, enable_rag=bool(context.rag_documents),
                rag_knowledge=[doc.get('content', '') for doc in context.rag_documents]),
            expected_output=json.dumps(expected_output, ensure_ascii=False),
            actual_output=json.dumps(model_output, ensure_ascii=False) if model_output is not None else None,
            metadata={"input_context": context.model_dump(mode="json"), "user_input": context.user_input},
            annotation_status="pending",
            created_at=datetime.now().isoformat()
        )

        self._fine_tuning_samples[sample.sample_id] = sample
        logger.info(f"收集微调样本: {sample.sample_id}")
        return sample

    def export_fine_tuning_samples(self, filepath: str):
        """
        导出微调样本为JSONL格式（用于微调）

        Args:
            filepath: 导出文件路径
        """
        samples = [s.model_dump(mode="json") for s in self._fine_tuning_samples.values()
                  if s.annotation_status in ["completed", "in_progress"]]

        with open(filepath, 'w', encoding='utf-8') as f:
            for sample in samples:
                f.write(json.dumps(sample, ensure_ascii=False) + '\n')

        logger.info(f"导出 {len(samples)} 个微调样本到 {filepath}")

    def _build_context_dict(self, context: PromptContext) -> Dict[str, Any]:
        """
        从PromptContext构建字典

        Args:
            context: Prompt上下文

        Returns:
            Dict: 上下文字典
        """
        def json_serial(obj):
            """JSON序列化辅助函数，处理datetime等特殊类型"""
            if isinstance(obj, datetime):
                return obj.isoformat()
            raise TypeError(f"Type {type(obj)} not serializable")

        context_dict = {
            "user_input": context.user_input or "",
            "request_id": context.request_id or "",
            "scene_type": context.scene_type or "",
            "scene_category": context.scene_category or "",
            "source_type": context.source_type or "",
        }

        # 添加复杂对象 - 使用安全的JSON序列化
        def safe_json_dump(obj):
            """安全地将对象转为JSON字符串"""
            if obj is None:
                return "{}"
            try:
                return json.dumps(obj, ensure_ascii=False, indent=2, default=json_serial)
            except Exception:
                return str(obj) if obj else "{}"

        context_dict["canonical_request"] = safe_json_dump(context.canonical_request)
        context_dict["accident_card"] = safe_json_dump(context.accident_card)
        context_dict["network_snapshot"] = safe_json_dump(context.network_snapshot)
        context_dict["dispatch_context"] = safe_json_dump(context.dispatch_context)
        context_dict["solver_result"] = safe_json_dump(context.solver_result)
        context_dict["execution_result"] = safe_json_dump(context.execution_result)

        # 添加额外变量
        if context.variables:
            context_dict.update(context.variables)

        return context_dict

    def _format_rag_documents(self, documents: List[Dict[str, Any]]) -> str:
        """
        格式化RAG文档

        Args:
            documents: RAG文档列表

        Returns:
            str: 格式化后的文本
        """
        if not documents:
            return ""

        formatted = ["相关领域知识："]
        for i, doc in enumerate(documents, 1):
            formatted.append(f"\n【文档{i}】")
            if "content" in doc:
                formatted.append(doc["content"])
            if "metadata" in doc:
                formatted.append(f"(来源: {doc['metadata'].get('source', '未知')})")

        return "\n".join(formatted)

    def _validate_schema(self, output: Dict[str, Any], schema: Dict[str, Any]) -> List[str]:
        """
        简单的Schema验证

        Args:
            output: 输出字典
            schema: Schema定义

        Returns:
            List[str]: 错误列表
        """
        errors = []

        # 检查必需字段
        for field, field_schema in schema.items():
            if field_schema.get("required", False) and field not in output:
                errors.append(f"Schema要求字段: {field}")

        # 检查字段类型
        for field, field_schema in schema.items():
            if field in output:
                expected_type = field_schema.get("type")
                if expected_type == "array" and not isinstance(output[field], list):
                    errors.append(f"字段 {field} 应为数组")
                elif expected_type == "object" and not isinstance(output[field], dict):
                    errors.append(f"字段 {field} 应为对象")

        return errors

    # 模板类型字符串 → PromptTemplateType 枚举映射
    _TEMPLATE_TYPE_MAP = {
        "l0_preprocess": PromptTemplateType.L0_PREPROCESS,
        "l1_data_modeling": PromptTemplateType.L1_DATA_MODELING,
        "l2_planner": PromptTemplateType.L2_PLANNER,
        "l3_solver": PromptTemplateType.L3_SOLVER,
        "l4_evaluation": PromptTemplateType.L4_EVALUATION,
        "intent_router": PromptTemplateType.INTENT_ROUTER,
        "dispatch_notice": PromptTemplateType.DISPATCH_NOTICE,
        "light_mode": PromptTemplateType.LIGHT_MODE,
    }

    # 模板ID → 友好名称映射
    _TEMPLATE_NAME_MAP = {
        "l0_preprocess_extractor": "L0预处理提取器",
        "l1_data_modeling": "L1数据建模",
        "l2_planner": "L2策略规划",
        "l3_solver_selector": "L3求解器选择",
        "l3_solver_selector_v2": "L3求解器选择V2",
        "l4_evaluation": "L4方案评估",
        "l4_natural_language_plan": "L4自然语言方案生成",
        "intent_router": "意图路由",
        "dispatch_notice": "调度通知生成",
    }

    # 不需注册为PromptTemplate的模板（仅由PromptLoader直接读取system_prompt）
    _PROMPT_LOADER_ONLY_IDS = {
        "light_mode", "llm_adapter", "evidence_policy", "domain_qa",
    }

    @classmethod
    def _get_yaml_path(cls) -> Path:
        return Path(__file__).parent / "templates.yaml"

    def _initialize_builtin_templates(self):
        """从统一YAML配置文件加载所有Prompt模板"""
        yaml_path = self._get_yaml_path()
        if not yaml_path.exists():
            logger.error(f"Prompt配置文件不存在: {yaml_path}")
            return

        try:
            with open(yaml_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
        except Exception as e:
            logger.error(f"加载Prompt配置失败: {e}")
            return

        if not isinstance(config, dict):
            logger.error("Prompt配置格式错误：顶层应为字典")
            return

        for template_id, entry in config.items():
            if not isinstance(entry, dict):
                logger.warning(f"跳过无效模板条目: {template_id}")
                continue

            # 跳过仅由PromptLoader直接使用的模板
            if template_id in self._PROMPT_LOADER_ONLY_IDS:
                continue

            # 跳过嵌套的llm_adapter子条目（它们也由PromptLoader处理）
            if template_id == "llm_adapter":
                continue

            try:
                template = self._build_template_from_yaml(template_id, entry)
                self.register_template(template)
                logger.debug(f"已加载模板: {template_id}")
            except Exception as e:
                logger.error(f"加载模板 {template_id} 失败: {e}")

        logger.info(f"已从 {yaml_path.name} 加载 {len(self._templates)} 个Prompt模板")

    def _build_template_from_yaml(self, template_id: str, entry: dict) -> PromptTemplate:
        """从YAML条目构建PromptTemplate对象"""
        template_type_str = entry.get("template_type", "")
        template_type = self._TEMPLATE_TYPE_MAP.get(template_type_str)
        if template_type is None:
            raise ValueError(f"未知模板类型: {template_type_str}")

        return PromptTemplate(
            template_id=template_id,
            template_name=entry.get("template_name") or self._TEMPLATE_NAME_MAP.get(template_id, template_id),
            template_type=template_type,
            description=entry.get("description", ""),
            system_prompt=entry.get("system_prompt", ""),
            user_prompt_template=entry.get("user_prompt_template", ""),
            temperature=entry.get("temperature", 0.7),
            max_tokens=entry.get("max_tokens", 2048),
            required_output_fields=entry.get("required_output_fields", []),
            tags=entry.get("tags", []),
            version=entry.get("version", "1.0"),
        )


# 全局实例
_prompt_manager: Optional[PromptManager] = None


def get_prompt_manager() -> PromptManager:
    """获取全局Prompt管理器实例"""
    global _prompt_manager
    if _prompt_manager is None:
        _prompt_manager = PromptManager()
    return _prompt_manager
