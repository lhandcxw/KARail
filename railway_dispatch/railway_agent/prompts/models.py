# -*- coding: utf-8 -*-
"""
Prompt数据模型模块
定义Prompt工程相关的数据模型类
"""

from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any, Literal
from enum import Enum
from datetime import datetime


class PromptTemplateType(str, Enum):
    """Prompt模板类型枚举"""
    L0_PREPROCESS = "l0_preprocess"
    L1_DATA_MODELING = "l1_data_modeling"
    L2_PLANNER = "l2_planner"
    L3_SOLVER = "l3_solver"
    L4_EVALUATION = "l4_evaluation"
    INTENT_ROUTER = "intent_router"
    DISPATCH_NOTICE = "dispatch_notice"
    LIGHT_MODE = "light_mode"
    LLM_ADAPTER = "llm_adapter"
    DATA_MODELING = "data_modeling"
    PREPROCESS_EXTRACTOR = "preprocess_extractor"
    SCHEDULING_DECISION = "scheduling_decision"
    EVALUATION = "evaluation"


class PromptContext(BaseModel):
    """
    Prompt上下文
    封装调用LLM时所需的上下文信息
    """
    request_id: str = Field(default="", description="请求ID")
    user_input: str = Field(default="", description="用户输入")
    source_type: str = Field(default="natural_language", description="输入来源类型")
    
    # 场景相关
    scene_type: str = Field(default="", description="场景类型")
    scene_category: str = Field(default="", description="场景分类")
    
    # RAG相关
    rag_documents: List[Dict[str, Any]] = Field(default_factory=list, description="RAG检索文档")
    
    # 工作流各层数据（可选）
    canonical_request: Optional[Dict[str, Any]] = Field(default=None, description="规范化请求")
    accident_card: Optional[Dict[str, Any]] = Field(default=None, description="事故卡片")
    network_snapshot: Optional[Dict[str, Any]] = Field(default=None, description="网络快照")
    dispatch_context: Optional[Dict[str, Any]] = Field(default=None, description="调度上下文")
    solver_result: Optional[Dict[str, Any]] = Field(default=None, description="求解器结果")
    execution_result: Optional[Dict[str, Any]] = Field(default=None, description="执行结果")
    
    # 额外变量（用于模板渲染）
    variables: Dict[str, Any] = Field(default_factory=dict, description="额外变量")
    
    # 额外上下文（可选，保留向后兼容）
    extra_context: Dict[str, Any] = Field(default_factory=dict, description="额外上下文信息")


class PromptTemplate(BaseModel):
    """
    Prompt模板
    定义一个完整的Prompt模板结构
    """
    template_id: str = Field(description="模板唯一标识")
    template_name: str = Field(description="模板名称")
    template_type: PromptTemplateType = Field(description="模板类型")
    system_prompt: str = Field(description="系统提示词")
    user_prompt_template: str = Field(description="用户提示词模板（支持变量替换）")
    temperature: float = Field(default=0.7, description="温度参数")
    max_tokens: int = Field(default=2048, description="最大token数")
    output_format: str = Field(default="json", description="输出格式要求")
    description: str = Field(default="", description="模板描述")
    version: str = Field(default="1.0.0", description="模板版本")
    created_at: datetime = Field(default_factory=datetime.now, description="创建时间")
    updated_at: datetime = Field(default_factory=datetime.now, description="更新时间")
    required_output_fields: List[str] = Field(default_factory=list, description="输出验证必需的字段列表")
    output_schema: Optional[Dict[str, Any]] = Field(default=None, description="输出的JSON Schema定义")
    tags: List[str] = Field(default_factory=list, description="标签列表")


class PromptRequest(BaseModel):
    """
    Prompt请求
    封装发送给LLM的完整请求
    """
    request_id: str = Field(description="请求ID")
    template_id: str = Field(description="使用的模板ID")
    messages: List[Dict[str, str]] = Field(description="消息列表（system + user）")
    temperature: float = Field(default=0.7, description="温度参数")
    max_tokens: int = Field(default=2048, description="最大token数")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(), description="时间戳")


class PromptResponse(BaseModel):
    """
    Prompt响应
    封装LLM返回的响应及处理结果
    """
    request_id: str = Field(description="请求ID")
    template_id: str = Field(description="使用的模板ID")
    raw_response: str = Field(description="原始响应文本")
    parsed_output: Dict[str, Any] = Field(default_factory=dict, description="解析后的输出")
    is_valid: bool = Field(default=False, description="是否有效")
    validation_errors: List[str] = Field(default_factory=list, description="验证错误列表")
    
    # 元数据
    model_used: str = Field(default="unknown", description="使用的模型")
    response_type: str = Field(default="unknown", description="响应类型")
    tokens_used: Optional[int] = Field(default=None, description="使用的token数")
    latency_ms: Optional[float] = Field(default=None, description="延迟（毫秒）")
    
    # 错误信息
    error: Optional[str] = Field(default=None, description="错误信息")
    error_type: Optional[str] = Field(default=None, description="错误类型")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(), description="时间戳")

    # 扩展字段
    structured_output: Optional[Dict[str, Any]] = Field(default=None, description="结构化输出（与parsed_output的关系待梳理）")
    response_time_ms: Optional[float] = Field(default=None, description="响应时间（毫秒）")
    prompt_used: Optional[str] = Field(default=None, description="实际使用的prompt文本")
    rag_documents_used: List[str] = Field(default_factory=list, description="使用的RAG文档内容列表")
    fallback_reason: Optional[str] = Field(default=None, description="回退原因")


class FineTuningSample(BaseModel):
    """
    微调样本
    用于收集训练数据，支持模型微调
    """
    sample_id: str = Field(description="样本唯一标识")
    template_id: str = Field(description="使用的模板ID")
    input_text: str = Field(description="输入文本（Prompt）")
    expected_output: str = Field(description="期望输出")
    actual_output: Optional[str] = Field(default=None, description="实际输出")
    quality_score: Optional[float] = Field(default=None, description="质量评分（0-1）")
    tags: List[str] = Field(default_factory=list, description="标签列表")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="元数据")
    annotation_status: Literal["pending", "in_progress", "completed"] = Field(
        default="pending", exclude=True, description="内存中的人工标注状态，不写入训练 JSONL")
    created_at: datetime = Field(default_factory=datetime.now, description="创建时间")
