# 铁路调度系统 — 多求解器对比框架

## 概述

本模块提供8种差异化调度算法的统一接口、多算法对比评估与Pareto最优分析。所有求解器通过`SchedulerRegistry`统一注册和调用。

## 模块结构

```
scheduler_comparison/
├── __init__.py            # 模块入口
├── metrics.py             # 评估指标定义与权重体系
├── scheduler_interface.py # 调度器统一接口与注册表（8求解器）
└── comparator.py          # 多求解器对比框架与Pareto分析
```

## 支持的求解器

| 注册名 | 求解器类 | 类型 | 求解时间 |
|--------|---------|------|:--------:|
| `fcfs` | FCFSScheduler | 启发式基线 | 0.1s |
| `mip` | MIPScheduler | 精确优化 | 1.6s |
| `hierarchical` | HierarchicalSchedulerAdapter | 混合策略 | 1.1s |
| `max-delay-first` | MaxDelayFirstScheduler | 贪心构造 | 0.2s |
| `ils` | ILSSolver | 元启发式(ILS+SA) | 49s |
| `alns` | ALNSSolver | 元启发式(ALNS+SA) | 11s |
| `ga` | GASolver | 种群智能(排列GA) | ~120s |
| `pso` | PSOSolver | 种群智能(连续PSO) | ~75s |

## 快速开始

```python
from scheduler_comparison.scheduler_interface import SchedulerRegistry
from scheduler_comparison.comparator import create_comparator

# 方式1：创建单个调度器
scheduler = SchedulerRegistry.create("ils", trains, stations)
result = scheduler.solve(delay_injection, objective="min_total_delay")

# 方式2：全量对比
comparator = create_comparator(trains, stations)
comparison_result = comparator.compare_all(delay_injection)
print(comparison_result.get_ranking_table())
```

## 评估指标

| 指标 | 说明 |
|------|------|
| `max_delay_seconds` | 最大延误（秒）— 所有受影响列车中的最大延误 |
| `avg_delay_seconds` | 平均延误（秒）— 各受影响列车最大延误的平均值 |
| `total_delay_seconds` | 总延误（秒）— 所有受影响站点的延误总和 |
| `affected_trains_count` | 受影响列车数 |
| `computation_time` | 求解时间（秒） |

## 参考文献

- 详细求解器文档：`solver/README.md`
- 算法规范：`docs/ALGORITHM_SPEC.md`
- 求解器选择手册：`knowledge/l3_strategy/solver_selection_guide.md`
