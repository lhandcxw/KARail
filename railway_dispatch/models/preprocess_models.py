# -*- coding: utf-8 -*-
"""
预处理模型层
定义工作流各阶段间的数据传递结构（CanonicalDispatchRequest, WorkflowResponse 等）
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from models.common_enums import (
    PolicyDecisionType,
    RequestSourceType,
    SceneTypeCode,
    FaultTypeCode,
)


class LocationInfo(BaseModel):
    """位置信息（车站或区间）"""

    station_code: Optional[str] = Field(default=None, description="车站编码")
    station_name: Optional[str] = Field(default=None, description="车站名称")
    section_id: Optional[str] = Field(default=None, description="区间ID")


class CompletenessInfo(BaseModel):
    """信息完整性评估"""

    can_enter_solver: bool = Field(default=False, description="是否可进入求解器")
    missing_fields: List[str] = Field(default_factory=list, description="缺失字段列表")


class CanonicalDispatchRequest(BaseModel):
    """
    标准化调度请求

    由 L1 数据建模层从自然语言或表单输入中提取，
    作为 L2/L3/L4 各层之间的统一数据传递格式（Canonical Data Model）。
    """

    source_type: RequestSourceType = Field(description="请求来源")
    raw_text: Optional[str] = Field(default=None, description="原始自然语言输入")
    scene_type_code: Optional[str] = Field(default=None, description="场景类型编码")
    scene_type_label: Optional[str] = Field(default=None, description="场景类型标签")
    fault_type: Optional[str] = Field(default=None, description="故障类型编码")
    location: LocationInfo = Field(default_factory=LocationInfo, description="位置信息")
    affected_train_ids: List[str] = Field(default_factory=list, description="受影响列车ID列表")
    event_time: Optional[str] = Field(default=None, description="事件发生时间")
    expected_duration_minutes: Optional[float] = Field(default=None, description="预计持续时长(分钟)")
    reported_delay_seconds: Optional[int] = Field(default=None, description="报告的延误秒数")
    fault_severity: Optional[str] = Field(default=None, description="故障严重级别")
    corridor_hint: Optional[str] = Field(default=None, description="走廊提示")
    completeness: CompletenessInfo = Field(default_factory=CompletenessInfo, description="信息完整性")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="附加元数据")


class PolicyDecision(BaseModel):
    """策略引擎决策"""

    decision: PolicyDecisionType = Field(description="决策类型")
    reason: str = Field(default="", description="决策理由")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="置信度")
    suggested_fixes: List[str] = Field(default_factory=list, description="建议修复方案")


class WorkflowResponse(BaseModel):
    """
    工作流响应

    L1-L4 完整工作流执行后的统一响应格式，
    返回给 Web 层 / API 调用方。
    """

    success: bool = Field(default=False, description="是否成功")
    session_id: Optional[str] = Field(default=None, description="会话ID")
    # L1 输出
    accident_card: Optional[Dict[str, Any]] = Field(default=None, description="事故卡片")
    completeness: Optional[CompletenessInfo] = Field(default=None, description="信息完整性")
    # L2 输出
    planner_decision: Optional[Dict[str, Any]] = Field(default=None, description="规划决策")
    # L3 输出
    solver_result: Optional[Dict[str, Any]] = Field(default=None, description="求解结果")
    optimized_schedule: Optional[Dict[str, Any]] = Field(default=None, description="优化后时刻表")
    # L4 输出
    evaluation_report: Optional[Dict[str, Any]] = Field(default=None, description="评估报告")
    policy_decision: Optional[Dict[str, Any]] = Field(default=None, description="策略决策")
    natural_language_plan: Optional[str] = Field(default=None, description="自然语言调度方案")
    # 元信息
    workflow_trace: List[Dict[str, Any]] = Field(default_factory=list, description="工作流执行轨迹")
    elapsed_seconds: float = Field(default=0.0, description="总耗时(秒)")
    message: str = Field(default="", description="消息")
    error: Optional[str] = Field(default=None, description="错误信息")
