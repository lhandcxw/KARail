# -*- coding: utf-8 -*-
"""
求解器参数网格定义
===================
为 Portfolio 离线基准测试提供多参数组合，支持 LLM 推荐时
选择最优参数配置（而非仅默认参数）。

每个文献求解器定义 3 个变体：
- fast:   快速模式（低迭代/小种群）— 适用于硬实时场景
- default: 标准模式（论文推荐值）— 通用场景
- deep:   深度模式（高迭代/大种群）— 适用于重大延误场景

用法：
  from knowledge.portfolio.parameter_grids import get_solver_variants
  variants = get_solver_variants("ils")  # → {"ils_fast": {...}, "ils": {...}, "ils_deep": {...}}
"""

from typing import Dict, List, Any, Optional
import copy

# ═══════════════════════════════════════════════════════════════════════════
# 文献求解器参数网格
# ═══════════════════════════════════════════════════════════════════════════

ILS_VARIANTS = {
    "ils_fast": {
        "base_solver": "ils",
        "label": "ILS-Fast",
        "description": "ILS快速模式：30轮迭代，适合硬实时场景(<60s)",
        "params": {
            "max_ils_iterations": 30,
        },
        "expected_time_s": 20,
    },
    "ils": {
        "base_solver": "ils",
        "label": "ILS-Default",
        "description": "ILS标准模式：100轮迭代，论文推荐值(Lourenco et al. 2019)",
        "params": {
            "max_ils_iterations": 100,
        },
        "expected_time_s": 70,
    },
    "ils_deep": {
        "base_solver": "ils",
        "label": "ILS-Deep",
        "description": "ILS深度模式：200轮迭代，适合大延误恢复场景",
        "params": {
            "max_ils_iterations": 200,
        },
        "expected_time_s": 140,
    },
}

ALNS_VARIANTS = {
    "alns_fast": {
        "base_solver": "alns",
        "label": "ALNS-Fast",
        "description": "ALNS快速模式：100轮迭代，Segment=30",
        "params": {
            "max_alns_iterations": 100,
        },
        "expected_time_s": 8,
    },
    "alns": {
        "base_solver": "alns",
        "label": "ALNS-Default",
        "description": "ALNS标准模式：200轮迭代，论文推荐值(Ropke & Pisinger 2006)",
        "params": {
            "max_alns_iterations": 200,
        },
        "expected_time_s": 15,
    },
    "alns_deep": {
        "base_solver": "alns",
        "label": "ALNS-Deep",
        "description": "ALNS深度模式：500轮迭代，适合多车协调重大场景",
        "params": {
            "max_alns_iterations": 500,
        },
        "expected_time_s": 35,
    },
}

GA_VARIANTS = {
    "ga_fast": {
        "base_solver": "ga",
        "label": "GA-Fast",
        "description": "GA快速模式：Pop=20, Gen=50",
        "params": {
            "pop_size": 20,
            "max_generations": 50,
        },
        "expected_time_s": 15,
    },
    "ga": {
        "base_solver": "ga",
        "label": "GA-Default",
        "description": "GA标准模式：Pop=50, Gen=100 (Goldberg 1989; Nitisiri et al. 2019)",
        "params": {
            "pop_size": 50,
            "max_generations": 100,
        },
        "expected_time_s": 45,
    },
    "ga_deep": {
        "base_solver": "ga",
        "label": "GA-Deep",
        "description": "GA深度模式：Pop=100, Gen=200",
        "params": {
            "pop_size": 100,
            "max_generations": 200,
        },
        "expected_time_s": 120,
    },
}

PSO_VARIANTS = {
    "pso_fast": {
        "base_solver": "pso",
        "label": "PSO-Fast",
        "description": "PSO快速模式：Swarm=15, Iter=50",
        "params": {
            "swarm_size": 15,
            "max_iterations": 50,
        },
        "expected_time_s": 10,
    },
    "pso": {
        "base_solver": "pso",
        "label": "PSO-Default",
        "description": "PSO标准模式：Swarm=30, Iter=100 (Kennedy & Eberhart 1995; Shi & Eberhart 1998)",
        "params": {
            "swarm_size": 30,
            "max_iterations": 100,
        },
        "expected_time_s": 30,
    },
    "pso_deep": {
        "base_solver": "pso",
        "label": "PSO-Deep",
        "description": "PSO深度模式：Swarm=50, Iter=200",
        "params": {
            "swarm_size": 50,
            "max_iterations": 200,
        },
        "expected_time_s": 80,
    },
}

# 确定性求解器 — 参数固定不变
DETERMINISTIC_SOLVERS = {
    "fcfs": {"base_solver": "fcfs", "label": "FCFS", "params": {}, "expected_time_s": 0.01},
    "max-delay-first": {"base_solver": "max-delay-first", "label": "MDF", "params": {}, "expected_time_s": 0.05},
    "mip": {"base_solver": "mip", "label": "MIP", "params": {}, "expected_time_s": 1.5},
    "hierarchical": {"base_solver": "hierarchical", "label": "Hierarchical", "params": {}, "expected_time_s": 0.5},
}

# ═══════════════════════════════════════════════════════════════════════════
# 聚合
# ═══════════════════════════════════════════════════════════════════════════

ALL_VARIANTS: Dict[str, Dict] = {}
ALL_VARIANTS.update(DETERMINISTIC_SOLVERS)
ALL_VARIANTS.update(ILS_VARIANTS)
ALL_VARIANTS.update(ALNS_VARIANTS)
ALL_VARIANTS.update(GA_VARIANTS)
ALL_VARIANTS.update(PSO_VARIANTS)


def get_solver_variants(solver_name: str) -> Dict[str, Dict]:
    """获取指定基础求解器的所有参数变体"""
    if solver_name in DETERMINISTIC_SOLVERS:
        return {solver_name: DETERMINISTIC_SOLVERS[solver_name]}

    variants = {}
    for name, info in ALL_VARIANTS.items():
        if info.get("base_solver") == solver_name:
            variants[name] = info
    return variants if variants else {solver_name: {"base_solver": solver_name, "label": solver_name, "params": {}, "expected_time_s": 0}}


def get_all_literature_variants() -> List[str]:
    """获取所有文献求解器变体名称（含 fast/default/deep）"""
    result = []
    for name in ALL_VARIANTS:
        if name not in DETERMINISTIC_SOLVERS:
            result.append(name)
    return result


def get_variant_config(variant_name: str) -> Optional[Dict]:
    """获取特写变体的配置"""
    return ALL_VARIANTS.get(variant_name)


def resolve_kwargs(variant_name: str) -> Dict[str, Any]:
    """将变体参数解析为 SchedulerRegistry.create 的 kwargs"""
    config = ALL_VARIANTS.get(variant_name)
    if config is None:
        return {}
    return copy.deepcopy(config.get("params", {}))
