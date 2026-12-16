# -*- coding: utf-8 -*-
"""技能工厂与派发（第二十四迭代自 adapters/skills.py 拆出，行为零变）

create_skills 汇聚全部 11 个技能实现（本包唯一扇入点）；execute_skill 按技能名派发，
未知名仍返回 DispatchSkillOutput(success=False) 而非抛异常。"""
from typing import Dict, List, Any

from .contracts import DispatchSkillOutput, BaseDispatchSkill
from .notice_skill import GenerateDispatchNoticeSkill
from .awareness_skills import AssessImpactSkill
from .query_skills import (GetTrainStatusSkill, QueryTimetableSkill, QuickLineOverviewSkill, 
                           CheckImpactCascadeSkill, NetworkStatusSkill)
from .solver_skills import (DispatchSolveSkill, MultiSolverComparisonSkill, RunSolverSkill, 
                            SolverRecommendationSkill)


# ============================================
# 工厂函数
# ============================================

def create_read_skills(trains, stations):
    """Fresh read-only instances for a single version-bound tool invocation."""
    return {skill.name: skill(trains, stations) for skill in (
        GetTrainStatusSkill, QueryTimetableSkill, QuickLineOverviewSkill,
        CheckImpactCascadeSkill, NetworkStatusSkill)}

def create_skills(trains=None, stations=None) -> Dict[str, BaseDispatchSkill]:
    """
    创建 Skills 工厂函数

    Skills 列表：
      - dispatch_solve_skill: 通用调度求解
      - compare_strategies_skill: 多策略对比
      - assess_impact: 影响评估
      - quick_line_overview: 快速全线概览
      - check_impact_cascade: 连锁反应检查
      - generate_dispatch_notice: 生成需人工复核的事故信息草稿
      - run_solver: 运行求解器
      - compare_strategies: 策略推荐
    """
    # 支持传入包含 trains/stations 属性的对象（如 scheduler 实例）
    if stations is None and hasattr(trains, 'stations'):
        stations = trains.stations
    if hasattr(trains, 'trains'):
        trains = trains.trains

    return {
        # 求解类技能
        "dispatch_solve_skill": DispatchSolveSkill(trains, stations),
        "compare_strategies_skill": MultiSolverComparisonSkill(trains, stations),
        # 查询工具单一工厂，独立读取时也复用相同实现。
        **create_read_skills(trains, stations),
        # L2 Agent 工具类技能（统一迁入 SkillRegistry）
        "assess_impact": AssessImpactSkill(trains, stations),
        "generate_dispatch_notice": GenerateDispatchNoticeSkill(trains, stations),
        "run_solver": RunSolverSkill(trains, stations),
        "compare_strategies": SolverRecommendationSkill(trains, stations),
    }


def execute_skill(
    skill_name: str,
    skills: Dict[str, BaseDispatchSkill],
    train_ids: List[str],
    station_codes: List[str],
    delay_injection: Dict[str, Any],
    optimization_objective: str = "min_total_delay",
    **kwargs
) -> DispatchSkillOutput:
    """执行指定的 Skill"""
    if skill_name not in skills:
        return DispatchSkillOutput(
            optimized_schedule={}, delay_statistics={},
            computation_time=0.0, success=False,
            message=f"Skill '{skill_name}' 不存在", skill_name=skill_name
        )

    skill = skills[skill_name]
    return skill.execute(
        train_ids=train_ids, station_codes=station_codes,
        delay_injection=delay_injection,
        optimization_objective=optimization_objective, **kwargs
    )
