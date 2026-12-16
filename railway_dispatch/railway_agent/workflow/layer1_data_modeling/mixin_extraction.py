# -*- coding: utf-8 -*-
"""L1 事故卡字段抽取与操作指南检索。

FT / prompt / LLM 三路抽取 + RAG 上下文 + 调度指南桥接。零 __init__、零 super()。
"""

import re
from datetime import datetime
from typing import Any, Dict, Optional

from config import LLMConfig, DEFAULT_VLLM_TIMEOUT
from models.workflow_models import AccidentCard
from railway_agent.prompts.models import PromptContext
from railway_agent.adapters.errors import LoRAUnavailableError

from ._core import L1_SYSTEM_PROMPT, logger, positive_duration

class ExtractionMixin:

    def _extract_incident(self, user_input, enable_rag, stream_callback, fact_evidence, knowledge_context):
        if self._is_simple_input(user_input) and not enable_rag:
            logger.info("[L1] 简单输入，使用规则提取（跳过LLM）")
            accident_card = self._fallback_extraction(user_input)
            # 包装为与 LLM 路径一致的格式
            from railway_agent.prompts.models import PromptResponse
            import uuid
            request_id = str(uuid.uuid4())
            template_id = "l1_data_modeling_rule"
            response = PromptResponse(
                request_id=request_id,
                template_id=template_id,
                is_valid=True,
                parsed_output={"accident_card": accident_card.model_dump(), "_response_source": "rule_fast_path"},
                raw_response="规则快速提取",
                model_used="rule_fast_path"
            )
            return accident_card, response

        if LLMConfig.L1_EXTRACTION_MODE == "finetuned" and self.finetuned_model is not None:
            logger.info("[L1] 使用微调模型进行实体提取")
            return self._extract_with_finetuned_model(
                user_input,
                enable_rag=enable_rag,
                fact_evidence=fact_evidence,
                knowledge_context=knowledge_context,
            )
        logger.info("[L1] 使用Prompt进行实体提取")
        return self._extract_with_prompt(
            user_input,
            enable_rag,
            stream_callback,
            fact_evidence=fact_evidence,
            knowledge_context=knowledge_context,
        )

    @staticmethod
    def _parse_card_response(text, parser):
        parsed = parser(text)
        if not isinstance(parsed, dict):
            return None
        card = parsed.get("accident_card", parsed)
        if not isinstance(card, dict) or not {"fault_type", "scene_category"}.issubset(card):
            return None
        return parsed

    def _extract_with_finetuned_model(
        self,
        user_input: str,
        enable_rag: bool = False,
        fact_evidence: Any = None,
        knowledge_context: Optional[Dict] = None,
    ):
        """
        使用微调模型提取事故信息

        Args:
            user_input: 用户输入
            enable_rag: 是否启用分层知识增强（作为参考数据注入用户上下文）

        Returns:
            tuple: (AccidentCard, response) 提取的事故卡片和响应对象，如果失败返回(None, None)
        """
        runtime_user_context = self._render_l1_user_context(user_input, fact_evidence)
        try:
            logger.debug(f"[L1] 使用微调模型提取事故信息 (RAG={'ON' if enable_rag else 'OFF'})")

            from railway_agent.rag.evidence import retrieve_context, evidence_prompt
            if knowledge_context is None:
                knowledge_context = retrieve_context("L1", user_input, enabled=enable_rag)
            from railway_agent.prompts.prompt_loader import PromptLoader
            runtime_user_context = (evidence_prompt(knowledge_context, structured=False) + "\n\n"
                + runtime_user_context + "\n\n"
                + PromptLoader.get_prompt("evidence_policy")["l1_extraction_instruction"])

            system_prompt = L1_SYSTEM_PROMPT

            output_text = None

            if LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "local":
                # 使用本地 LoRA 模型推理
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": runtime_user_context}
                ]
                generated_text, model_tag = self.finetuned_model.generate_chat(
                    messages=messages,
                    use_lora=True,
                    temperature=LLMConfig.L1_FINETUNED_TEMPERATURE,
                    max_new_tokens=LLMConfig.L1_FINETUNED_MAX_TOKENS
                )
                output_text = generated_text
                # 解析 JSON 输出
                parsed = self._parse_card_response(output_text, self.finetuned_model._parse_json_output)
                # 创建响应对象
                llm_response = type('obj', (object,), {
                    'raw_response': output_text,
                    'model_used': model_tag,
                    'is_valid': bool(parsed),
                    'parsed_output': parsed if parsed else {}
                })()
                # 如果解析成功，直接构建 AccidentCard
                if parsed:
                    # 兼容 v2 wrapped 和 v3 flat 两种 JSON 格式
                    card_data = parsed.get("accident_card", parsed)
                    accident_card = self._build_accident_card(card_data, user_input)
                    return accident_card, llm_response
                else:
                    logger.warning(f"[L1] 微调模型 JSON 解析失败, 回退到规则提取")
                    # fallback 到规则提取
                    accident_card = self._fallback_extraction(user_input)
                    return accident_card, llm_response

            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "vllm":
                # 尝试 vLLM，失败时回退到本地 LoRA 引擎
                try:
                    response = self.finetuned_model.chat.completions.create(
                        model=LLMConfig.L1_FINETUNED_MODEL_NAME,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": runtime_user_context}
                        ],
                        temperature=LLMConfig.L1_FINETUNED_TEMPERATURE,
                        max_tokens=LLMConfig.L1_FINETUNED_MAX_TOKENS,
                        timeout=DEFAULT_VLLM_TIMEOUT,
                        # L1 微调模型要求 enable_thinking=False 以输出结构化 JSON（与 Exp01 一致）
                        extra_body={"chat_template_kwargs": {"enable_thinking": False}}
                    )
                    output_text = response.choices[0].message.content
                    llm_response = type('obj', (object,), {
                        'raw_response': output_text,
                        'model_used': f"vllm:{LLMConfig.L1_FINETUNED_MODEL_NAME}",
                        'is_valid': True,
                        'parsed_output': {}
                    })()
                except Exception as e:
                    logger.warning(f"[L1] vLLM 调用失败 ({e})，回退到本地引擎")
                    from railway_agent.adapters.local_llm import get_local_engine
                    engine = get_local_engine()
                    if not engine.is_initialized:
                        engine.initialize(
                            base_model_path=LLMConfig.LOCAL_BASE_MODEL_PATH,
                            lora_adapter_path=LLMConfig.LOCAL_LORA_ADAPTER_PATH,
                            device=LLMConfig.LOCAL_DEVICE,
                            torch_dtype=LLMConfig.LOCAL_TORCH_DTYPE
                        )
                    generated_text, model_tag = engine.generate_chat(
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": runtime_user_context}
                        ],
                        use_lora=True,
                        temperature=LLMConfig.L1_FINETUNED_TEMPERATURE,
                        max_new_tokens=LLMConfig.L1_FINETUNED_MAX_TOKENS
                    )
                    output_text = generated_text
                    # 解析 JSON 输出
                    parsed = self._parse_card_response(output_text, engine._parse_json_output)
                    llm_response = type('obj', (object,), {
                        'raw_response': output_text,
                        'model_used': model_tag,
                        'is_valid': bool(parsed),
                        'parsed_output': parsed if parsed else {}
                    })()
                    if parsed:
                        card_data = parsed.get("accident_card", parsed)
                        accident_card = self._build_accident_card(card_data, user_input)
                        return accident_card, llm_response
                    else:
                        accident_card = self._fallback_extraction(user_input)
                        return accident_card, llm_response
            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "ollama":
                # 使用 OpenAI 兼容接口调用 Ollama
                response = self.finetuned_model.chat.completions.create(
                    model=LLMConfig.L1_FINETUNED_MODEL_NAME,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": runtime_user_context}
                    ],
                    temperature=LLMConfig.L1_FINETUNED_TEMPERATURE,
                    max_tokens=LLMConfig.L1_FINETUNED_MAX_TOKENS
                )
                output_text = response.choices[0].message.content
                llm_response = type('obj', (object,), {
                    'raw_response': output_text,
                    'model_used': LLMConfig.L1_FINETUNED_MODEL_NAME,
                    'is_valid': True,
                    'parsed_output': {}
                })()
            elif LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "transformers":
                # 使用 Transformers 原生加载
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": runtime_user_context}
                ]
                input_text = self.finetuned_tokenizer.apply_chat_template(
                    messages,
                    tokenize=False,
                    add_generation_prompt=True
                )
                inputs = self.finetuned_tokenizer(input_text, return_tensors="pt")
                if LLMConfig.TRANSFORMERS_DEVICE == "cuda":
                    inputs = {k: v.cuda() for k, v in inputs.items()}

                outputs = self.finetuned_model.generate(
                    **inputs,
                    max_new_tokens=LLMConfig.L1_FINETUNED_MAX_TOKENS,
                    temperature=LLMConfig.L1_FINETUNED_TEMPERATURE
                )
                output_text = self.finetuned_tokenizer.decode(
                    outputs[0][inputs['input_ids'].shape[1]:],
                    skip_special_tokens=True
                )
                # 创建简化的响应对象
                llm_response = type('obj', (object,), {
                    'raw_response': output_text,
                    'model_used': LLMConfig.L1_FINETUNED_MODEL_NAME,
                    'is_valid': True,
                    'parsed_output': {}
                })()
            else:
                logger.error(f"[L1] 未知的微调模型提供商: {LLMConfig.L1_FINETUNED_MODEL_PROVIDER}")
                return None, None

            # 解析输出
            accident_card = self._parse_finetuned_output(output_text, user_input)
            llm_response.is_valid = accident_card is not None
            return accident_card, llm_response

        except TimeoutError:
            raise
        except LoRAUnavailableError:
            raise
        except Exception as e:
            logger.error(f"[L1] 微调模型提取异常: {str(e)}")
            return None, None

    def _parse_finetuned_output(self, output_text: str, user_input: str) -> Optional[AccidentCard]:
        """
        解析微调模型的输出

        Args:
            output_text: 模型输出的文本
            user_input: 原始用户输入

        Returns:
            AccidentCard: 解析后的事故卡片，如果失败返回None
        """
        try:
            # 清理输出文本，提取 JSON 部分
            output_text = output_text.strip()
            if output_text.startswith("```json"):
                output_text = output_text[7:]
            if output_text.startswith("```"):
                output_text = output_text[3:]
            if output_text.endswith("```"):
                output_text = output_text[:-3]
            output_text = output_text.strip()

            # 解析 JSON
            import json
            data = self._parse_card_response(output_text, json.loads)
            if data is None:
                return None
            return self._build_accident_card(data.get("accident_card", data), user_input)

        except json.JSONDecodeError as e:
            logger.error(f"[L1] 微调模型输出 JSON 解析失败: {e}, 输出: {output_text[:200]}")
            return None
        except Exception as e:
            logger.error(f"[L1] 解析微调模型输出异常: {str(e)}")
            return None

    def _extract_with_prompt(
        self,
        user_input: str,
        enable_rag: bool = True,
        stream_callback: Optional[callable] = None,
        fact_evidence: Any = None,
        knowledge_context: Optional[Dict] = None,
    ):
        """
        使用 Prompt 方式提取事故信息（原有实现）

        Args:
            user_input: 用户输入
            enable_rag: 是否启用RAG

        Returns:
            tuple: (AccidentCard, response) 提取的事故卡片和响应对象，如果失败返回(None, None)
        """
        try:
            logger.debug("[L1] 使用 Prompt 方式提取事故信息")

            from railway_agent.rag.evidence import retrieve_context, evidence_prompt
            if knowledge_context is None:
                knowledge_context = retrieve_context("L1", user_input, enabled=enable_rag)
            # 同一上下文用于提示和返回记录，不重复执行全库检索。
            context = PromptContext(
                request_id="",
                user_input=evidence_prompt(knowledge_context, structured=False) + "\n\n" + self._render_l1_user_context(user_input, fact_evidence),
                source_type="natural_language"
            )

            # 调用LLM提取事故卡片
            response = self.prompt_adapter.execute_prompt(
                template_id="l1_fact_extraction",
                context=context,
                enable_rag=False,
                stream_callback=stream_callback
            )

            # 处理响应（兼容 v2 wrapped 格式和 v3 flat 格式）
            if (response.is_valid and response.parsed_output
                    and self._parse_card_response("", lambda _: response.parsed_output)):
                # v2 格式: {"accident_card": {...}}
                # v3 格式: {"task_type": "incident_extraction", "scene_category": "...", ...}
                if "accident_card" in response.parsed_output:
                    acc_card_data = response.parsed_output["accident_card"]
                else:
                    acc_card_data = response.parsed_output  # v3 flat format
                return self._build_accident_card(acc_card_data, user_input), response
            else:
                logger.warning(f"[L1] Prompt 提取失败: {response.error}")
                return None, response

        except TimeoutError:
            raise
        except Exception as e:
            logger.error(f"[L1] Prompt 提取异常: {str(e)}")
            return None, None

    def _llm_extraction(self, user_input: str) -> Optional[AccidentCard]:
        """
        使用LLM提取事故信息（L0功能）

        Args:
            user_input: 用户输入

        Returns:
            AccidentCard: 提取的事故卡片，如果失败返回None
        """
        try:
            logger.debug("[L0] 使用LLM提取事故信息")

            # 构建Prompt上下文
            context = PromptContext(
                request_id="",
                user_input=user_input,
                source_type="natural_language"
            )

            # 调用LLM提取
            response = self.prompt_adapter.execute_prompt(
                template_id="l0_preprocess_extractor",
                context=context,
                enable_rag=False  # L0阶段不启用RAG，提高速度
            )

            if response.is_valid and response.parsed_output:
                llm_result = response.parsed_output
                logger.debug(f"[L0] LLM提取成功: {llm_result}")

                # 解析LLM结果
                scene_type_mapping = {
                    "TEMP_SPEED_LIMIT": "临时限速",
                    "SUDDEN_FAILURE": "突发故障",
                    "SECTION_INTERRUPT": "区间封锁"
                }
                fault_type_mapping = {
                    "WIND": "大风",
                    "RAIN": "暴雨",
                    "SNOW": "大雪",
                    "EQUIPMENT_FAILURE": "设备故障",
                    "SIGNAL_FAILURE": "信号故障",
                    "CATENARY_FAILURE": "接触网故障",
                    "DELAY": "预计晚点"
                }

                scene_category = scene_type_mapping.get(llm_result.get("scene_type", ""), "突发故障")
                fault_type = fault_type_mapping.get(llm_result.get("fault_type", ""), "未知")
                location_code = llm_result.get("station_code", "")
                delay_seconds = positive_duration(llm_result.get("delay_seconds"))
                duration = delay_seconds / 60 if delay_seconds is not None else None

                # 提取列车号（从用户输入中提取，因为LLM可能不返回）
                train_matches = re.findall(r'([GCDZ]\d+)', user_input)
                affected_train_ids = train_matches if train_matches else []

                # 查找车站名称
                station_name = self._get_station_name(location_code)

                # 使用统一的完整性判定逻辑
                accident_card_data = {
                    "affected_train_ids": affected_train_ids,
                    "location_code": location_code,
                    "location_name": station_name,
                    "scene_category": scene_category,
                    "fault_type": fault_type,
                    "expected_duration": duration,
                }
                is_complete, missing_fields = self._check_completeness(accident_card_data)

                # 检索调度员操作指南
                dispatcher_guide = self._retrieve_dispatcher_guide(scene_category, fault_type)
                if dispatcher_guide:
                    logger.debug(f"[L1] 检索到调度员操作指南: {len(dispatcher_guide)} 条")

                return AccidentCard(
                    fault_type=fault_type,
                    scene_category=scene_category,
                    affected_section=f"{location_code}-{location_code}" if location_code else "",
                    location_code=location_code,
                    location_name=station_name,
                    affected_train_ids=affected_train_ids,
                    is_complete=is_complete,
                    missing_fields=missing_fields,
                    expected_duration=duration,
                    start_time=datetime.now()
                )
            else:
                logger.warning(f"[L0] LLM提取失败: {response.error}")
                return None

        except Exception as e:
            logger.error(f"[L0] LLM提取异常: {str(e)}")
            return None

    def _retrieve_dispatcher_guide(self, scene_category: str, fault_type: str) -> Optional[Dict[str, Any]]:
        """检索调度员操作指南"""
        return self.operations_retriever.retrieve_operations(scene_category, fault_type, "")

    def _get_station_name(self, station_code: str) -> str:
        """根据车站代码获取车站名称"""
        from config import STATION_NAME_MAP
        return STATION_NAME_MAP.get(station_code, "")
