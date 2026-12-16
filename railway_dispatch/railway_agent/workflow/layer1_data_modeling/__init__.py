# -*- coding: utf-8 -*-
"""
第一层：数据建模层（两阶段架构 — Exp01验证）

职责说明：
  阶段1 (Raw): FT/LLM 从调度员描述中提取18字段Raw Incident Card
    - 仅抽取原文明确内容，禁止自行映射站码/判断拓扑/校验运行图
    - is_in_scope=null, rescheduling_ready=false

  阶段2 (Grounded): 确定性知识适配器后置处理
    - 站名→站码映射 (stations.json)
    - 车次范围校验 (trains.json)
    - 拓扑相邻校验
    - 车次-位置一致性
    - 时刻表一致性 (plan_timetable.csv)
    - 缺失车次唯一恢复
    - 计算 rescheduling_ready 和 is_in_scope

确定性知识适配器及其版本化参考数据由产品目录维护，不依赖实验构建入口。
"""

from copy import copy
from typing import Any, Dict, Optional

from config import LLMConfig
from models.workflow_models import AccidentCard

from railway_agent.adapters.llm_prompt_adapter import get_llm_prompt_adapter
from railway_agent.adapters.errors import LoRAUnavailableError

from ._core import (_CLARIFY, _CONFLICT_CLARIFY_QUESTION, _CONFLICT_DURATION_FLAG,
                    _CONTRADICT_DURATION_RE, _DURATION_ALIAS_KEYS,
                    _FIELD_TO_QUESTION, _KNOWLEDGE_ADAPTER_AVAILABLE,
                    _MISSING_FIELD_FALLBACK, _collect_duration_values,
                    _detect_duration_conflict, _set_conflict_state,
                    _text_duration_conflict, apply_grounding, Knowledge,
                    L1_SYSTEM_PROMPT, RAW_FIELDS, logger)
from .mixin_card_building import CardBuildingMixin, _explicit_event_time
from .mixin_completion import CompletionMixin
from .mixin_extraction import ExtractionMixin
from .mixin_grounding_evidence import GroundingEvidenceMixin
from .operation_guide_retriever import DispatcherOperationGuideRetriever
from railway_agent.grounding.repository import load_grounding_knowledge

class Layer1DataModeling(GroundingEvidenceMixin, CardBuildingMixin, ExtractionMixin, CompletionMixin):
    """
    第一层：数据建模层
    使用LLM提取事故信息，构建 AccidentCard
    不构建 NetworkSnapshot（由 SnapshotBuilder 负责）
    """

    # 保留兼容属性；实际完整性规则由 _check_completeness 执行，包含延误时间。
    COMPLETENESS_REQUIRES_TRAIN = True
    COMPLETENESS_REQUIRES_LOCATION = True
    COMPLETENESS_REQUIRES_EVENT = True

    def __init__(self):
        """初始化第一层"""
        self.prompt_adapter = get_llm_prompt_adapter()
        self.operations_retriever = DispatcherOperationGuideRetriever()
        self.finetuned_model = None

        # ── 知识适配器: 阶段2 Grounding (Exp01 确定性适配器) ──
        self._knowledge = None
        self._knowledge_adapter_available = False
        if _KNOWLEDGE_ADAPTER_AVAILABLE:
            try:
                self._knowledge = load_grounding_knowledge()
                self._knowledge_adapter_available = True
                logger.info("[L1] 知识适配器初始化完成 (5源文件, 13站, 147列车)")
            except Exception as e:
                logger.warning(f"[L1] 知识适配器初始化失败(将仅输出Raw卡片): {e}")

        # 如果启用了微调模型，初始化模型
        if (LLMConfig.L1_EXTRACTION_MODE == "finetuned"):
            self._init_finetuned_model()

    def for_timetable(self, trains, stations):
        """Bind a detached grounding view while sharing the initialized model."""
        bound = copy(self)
        if self._knowledge:
            bound._knowledge = Knowledge(stations, self._knowledge.aliases, trains,
                                         self._knowledge.mapping_rows, self._knowledge.timetable_rows)
        return bound

    def _init_finetuned_model(self):
        """初始化微调模型"""
        try:
            if LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "local":
                # 使用统一引擎 (基础模型 + LoRA 适配器分离, L1 启用 LoRA, L2/L4 禁用)
                from railway_agent.adapters.local_llm import get_local_engine
                self.finetuned_model = get_local_engine()
                if not self.finetuned_model.is_initialized:
                    success = self.finetuned_model.initialize(
                        base_model_path=LLMConfig.LOCAL_BASE_MODEL_PATH,
                        lora_adapter_path=LLMConfig.LOCAL_LORA_ADAPTER_PATH,  # L1 专用 LoRA 适配器
                        device=LLMConfig.LOCAL_DEVICE,
                        torch_dtype=LLMConfig.LOCAL_TORCH_DTYPE
                    )
                    if not success:
                        raise RuntimeError("L1 LocalLLMEngine 初始化失败")
                if not self.finetuned_model.is_lora_loaded:
                    raise LoRAUnavailableError("L1 LoRA 适配器未加载，请检查适配器路径及加载日志")
                logger.info(f"[L1] 统一引擎就绪 (基础模型 + LoRA适配器): {self.finetuned_model.device_info}")
            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "ollama":
                import openai
                self.finetuned_model = openai.OpenAI(
                    base_url=LLMConfig.L1_FINETUNED_API_URL,
                    api_key="ollama"  # Ollama 不需要真实 API key
                )
                logger.info(f"[L1] 微调模型初始化成功 (Ollama): {LLMConfig.L1_FINETUNED_MODEL_NAME}")
            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "vllm":
                import openai
                self.finetuned_model = openai.OpenAI(
                    base_url=LLMConfig.L1_FINETUNED_API_URL,
                    api_key="vllm"  # vLLM 不需要真实 API key
                )
                logger.info(f"[L1] 微调模型初始化成功 (vLLM): {LLMConfig.L1_FINETUNED_MODEL_NAME}")
            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "transformers":
                # 使用 Transformers 原生加载
                from transformers import AutoModelForCausalLM, AutoTokenizer
                self.finetuned_tokenizer = AutoTokenizer.from_pretrained(
                    LLMConfig.L1_FINETUNED_MODEL_PATH
                )
                self.finetuned_model = AutoModelForCausalLM.from_pretrained(
                    LLMConfig.L1_FINETUNED_MODEL_PATH,
                    device_map=LLMConfig.TRANSFORMERS_DEVICE
                )
                logger.info(f"[L1] 微调模型初始化成功 (Transformers): {LLMConfig.L1_FINETUNED_MODEL_PATH}")
            else:
                logger.warning(f"[L1] 未知的微调模型提供商: {LLMConfig.L1_FINETUNED_MODEL_PROVIDER}")
        except LoRAUnavailableError:
            raise
        except Exception as e:
            logger.error(f"[L1] 微调模型初始化失败: {e}")
            if (not LLMConfig.FORCE_LLM_MODE):
                logger.warning("[L1] 将回退到 prompt 模式")
            else:
                raise

    def execute(
        self,
        user_input: str,
        canonical_request: Optional[Any] = None,
        enable_rag: bool = True,
        previous_accident_card: Optional[AccidentCard] = None,
        stream_callback: Optional[callable] = None
    ) -> Dict[str, Any]:
        """
        执行第一层数据建模（支持信息补全对话）

        Args:
            user_input: 用户输入
            canonical_request: L0预处理结果（可选）
            enable_rag: 是否启用RAG
            previous_accident_card: 之前提取的部分事故卡片（用于信息补全）

        Returns:
            Dict: 包含 accident_card 的字典，如果信息不完整会返回询问问题
        """
        logger.debug("[L1] 数据建模层")

        from railway_agent.rag.evidence import retrieve_context, evidence_record
        knowledge_context = retrieve_context("L1", user_input, enabled=enable_rag)

        # 如果有L0预处理结果，直接使用
        if canonical_request and canonical_request.scene_type_code:
            result = self._use_preprocessed_result(canonical_request)
            result["knowledge_context"] = evidence_record(knowledge_context)
            return result

        fact_evidence = self._retrieve_fact_evidence(user_input)
        accident_card, response = self._extract_incident(
            user_input, enable_rag, stream_callback, fact_evidence, knowledge_context)

        if accident_card is None:
            return {"accident_card": None, "needs_more_info": True,
                    "missing_questions": ["请重新提供事故信息"], "error": "实体提取失败",
                    "llm_response": response.raw_response if response else "",
                    "llm_response_type": response.model_used if response else "",
                    "knowledge_context": evidence_record(knowledge_context)}

        self._anchor_explicit_entities(accident_card, user_input)
        accident_card, fact_evidence, merged_previous_card = self._resolve_incident_context(
            accident_card, user_input, previous_accident_card, fact_evidence)
        accident_card, grounded_card_dict, knowledge_trace = self._ground_incident(
            accident_card, user_input, merged_previous_card=merged_previous_card)
        card_fact_evidence = self._validate_incident_evidence(
            accident_card, user_input, fact_evidence, knowledge_trace,
            merged_previous_card=merged_previous_card)

        # 构建返回结果
        result = {
            "accident_card": accident_card,
            "knowledge_context": evidence_record(knowledge_context),
            "fact_evidence": self._fact_record(
                fact_evidence, "merged_card" if merged_previous_card else "current_input"),
            "event_context_mode": "supplement" if merged_previous_card else "current_input",
            "card_fact_evidence": self._fact_record(card_fact_evidence, "validated_card"),
            "llm_response": response.raw_response,
            "llm_response_type": response.model_used,
            "response_source": "llm" if response.is_valid and not response.parsed_output.get("_response_source", "").startswith("rule_based") else "fallback_rule"
        }

        # ── 附加知识适配器结果 ──
        if grounded_card_dict is not None:
            result["grounded_card"] = grounded_card_dict
        if knowledge_trace is not None:
            result["knowledge_trace"] = knowledge_trace

        # 如果信息不完整，生成询问问题
        if not accident_card.is_complete:
            logger.debug("[L1] 信息不完整，需要补充: %s", accident_card.missing_fields)
            result["needs_more_info"] = True
            result["clarification_question"] = accident_card.clarification_question
            result["missing_questions"] = self._generate_missing_questions(
                accident_card.missing_fields,
                accident_card.clarification_question
            )
        else:
            result["needs_more_info"] = False
            result["missing_questions"] = []

        # 检索调度员操作指南（Prompt+RAG）
        operations_guide = self.operations_retriever.retrieve_operations(
            scene_category=accident_card.scene_category or "",
            fault_type=accident_card.fault_type or "",
            user_input=user_input
        )
        if operations_guide:
            result["dispatcher_operations"] = operations_guide
            # 记录日志（精简为单行）
            logger.info(f"[L1] 调度指南: {operations_guide['scene_name']} (匹配度{operations_guide['match_score']})")

        # 精简事故卡片日志
        logger.info(f"[L1] 事故卡片: {accident_card.scene_category}/{accident_card.fault_type} @ {accident_card.location_name}, "
                   f"延误{accident_card.expected_duration}分钟, 影响{len(accident_card.affected_train_ids or [])}列车")

        return result

# 再导出面（第二十四迭代 skill_impl 同形制）：绑定层在上方 import 中保证
# 原单模块的模块级名一个不少；__all__ 只祝福有契约意义者。
__all__ = [
    'DispatcherOperationGuideRetriever',
    'Knowledge',
    'L1_SYSTEM_PROMPT',
    'Layer1DataModeling',
    'RAW_FIELDS',
    'apply_grounding',
    'logger',
]
