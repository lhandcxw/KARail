# -*- coding: utf-8 -*-
"""
铁路调度系统 - 调度方法比较模块
已注册求解器的统一接口、指标与候选比较。
"""

from .metrics import MetricsDefinition, EvaluationMetrics, HighSpeedMetricsWeight
from .comparator import (
    SchedulerComparator, 
    ComparisonResult, 
    MultiComparisonResult,
    ComparisonCriteria,
    create_comparator
)
from .scheduler_interface import (
    BaseScheduler, 
    SchedulerRegistry, 
    SchedulerResult,
    SchedulerType,
    SchedulerIdentifier,
    FCFSSchedulerAdapter, 
    MIPSchedulerAdapter
)
__all__ = [
    # 指标定义
    'MetricsDefinition',
    'EvaluationMetrics',
    'HighSpeedMetricsWeight',
    # 比较器
    'SchedulerComparator',
    'ComparisonResult',
    'MultiComparisonResult',
    'ComparisonCriteria',
    'create_comparator',
    # 调度器类型
    'SchedulerType',
    'SchedulerIdentifier',
    'SchedulerResult',
    # 调度器接口
    'BaseScheduler',
    'SchedulerRegistry',
    'FCFSSchedulerAdapter',
    'MIPSchedulerAdapter',
]
