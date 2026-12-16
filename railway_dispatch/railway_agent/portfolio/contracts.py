# -*- coding: utf-8 -*-
"""
Portfolio v2 — 产品冻结契约（单源）
==================================
集中定义 OnlineFcfsAdapter / L2 在线桥共享的不可变常量。数值来自实验
`experiments/portfolio_adapter/src/adapter.py`（冻结镜像，adapter_manifest.json
为事实源）与 `experiments/tii_experiments/portfolio_expansion_v2/src/contracts.py`
中运行期相关子集。修改此文件即视为数据版本变更（行为由 M3 等价门守护）。
"""
from enum import Enum
from typing import Dict, List

# ─────────────────────────────────────────────────────────────────────────────
# 场景族
# ─────────────────────────────────────────────────────────────────────────────

class ScenarioFamily(str, Enum):
    TSL = "temporary_speed_limit_abstract_v0"
    SF = "sudden_failure_abstract_v1"
    SB = "section_blockage_abstract_v1"

FAMILY_CODE = {
    ScenarioFamily.TSL: "tsl0",
    ScenarioFamily.SF: "sf1",
    ScenarioFamily.SB: "sb1",
}

FAMILIES: List[str] = [
    "temporary_speed_limit_abstract_v0",
    "sudden_failure_abstract_v1",
    "section_blockage_abstract_v1",
]

# 族 → 场景类型英文（与 models.data_models.ScenarioType.value 一致）
FAMILY_TO_SCENARIO_TYPE = {
    "temporary_speed_limit_abstract_v0": "temporary_speed_limit",
    "sudden_failure_abstract_v1": "sudden_failure",
    "section_blockage_abstract_v1": "section_interrupt",
}
SCENARIO_TYPE_TO_FAMILY = {v: k for k, v in FAMILY_TO_SCENARIO_TYPE.items()}

# 族 ↔ 中文场景类别（L1 AccidentCard.scene_category 值；exp2 methods
# FAMILY_TO_SCENE_CATEGORY 反向，产品在线桥路由用）
FAMILY_TO_SCENE_CATEGORY = {
    "temporary_speed_limit_abstract_v0": "临时限速",
    "sudden_failure_abstract_v1": "突发故障",
    "section_blockage_abstract_v1": "区间封锁",
}
SCENE_CATEGORY_TO_FAMILY = {v: k for k, v in FAMILY_TO_SCENE_CATEGORY.items()}

# ─────────────────────────────────────────────────────────────────────────────
# 正式求解器白名单 / 车站顺序
# ─────────────────────────────────────────────────────────────────────────────

OFFICIAL_SOLVERS: List[str] = [
    "fcfs", "mip", "max-delay-first", "hierarchical", "ils", "alns", "ga", "pso",
]

# 车站顺序（京广高铁北京西→安阳东，含线路所 DJK）
STATION_ORDER: List[str] = [
    "BJX", "DJK", "ZBD", "GBD", "XSD", "BDD",
    "DZD", "ZDJ", "SJP", "GYX", "XTD", "HDD", "AYD",
]
REAL_STATION_CODES: List[str] = [c for c in STATION_ORDER if c != "DJK"]

# ─────────────────────────────────────────────────────────────────────────────
# 七维特征 / 权重 / 等价容差
# ─────────────────────────────────────────────────────────────────────────────

FEATURE_KEYS: List[str] = [
    "affected_trains", "total_delay_fcfs_min", "max_delay_fcfs_min",
    "propagation_depth", "station_centrality", "traffic_density", "network_scope",
]
WEIGHTS: Dict[str, float] = {
    "affected_trains": 1.0, "total_delay_fcfs_min": 2.0, "max_delay_fcfs_min": 1.5,
    "propagation_depth": 1.0, "station_centrality": 0.5,
    "traffic_density": 0.5, "network_scope": 0.5,
}
# 特征等价容差（DP1）：count 精确；delay 1 个舍入格；ratio 10×舍入格
EQUIV_TOLERANCE: Dict[str, float] = {
    "affected_trains": 0, "total_delay_fcfs_min": 0.1, "max_delay_fcfs_min": 0.1,
    "propagation_depth": 0, "station_centrality": 0.01,
    "traffic_density": 0.01, "network_scope": 0.01,
}

# ─────────────────────────────────────────────────────────────────────────────
# 检索 / OOD / 探针
# ─────────────────────────────────────────────────────────────────────────────

K = 3
OOD_PERCENTILE = 95
FCFS_TIMEOUT_S = 30  # 探针级硬超时（主线程 signal）
FCFS_STATUS_MISSING = "MISSING"  # fail-closed 标记，永不填入数值
