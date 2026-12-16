# -*- coding: utf-8 -*-
"""
Portfolio v2 — 自寻优层（产品单源包）
=====================================
v1 权重余弦 KNN 查询代码已移除，旧基准与生成模块仅保留为实验依赖；
产品运行时唯一入口为 v2 真实验编译链路：

- `contracts.py`            冻结契约单源（常量/族别/白名单/等价容差）
- `constraint_compiler.py`  compiled_delay_injection ↔ DelayInjection
- `fingerprints.py`         语义 SHA-256 指纹（确定性 instance_id）
- `adapter.py`              OnlineFcfsAdapter（在线真实 FCFS→七维特征→族内 KNN+OOD→排序）
- `bridge.py`               L2 在线查询桥（实时 AccidentCard → v2 查询 → matched/降级）

顶层 `query_portfolio(card, planner_ctx=None, trains=None, stations=None)` 为 bridge
薄封装，供外部一致调用。冻结基准 JSON（`knowledge/portfolio/published/v2/` 与
`benchmark_results*.json`）为只读实验溯源，不由此包修改。
"""
from railway_agent.portfolio import adapter
from railway_agent.portfolio import bridge
from railway_agent.portfolio import constraint_compiler
from railway_agent.portfolio import contracts
from railway_agent.portfolio import fingerprints
from railway_agent.portfolio.adapter import OnlineFcfsAdapter, AdapterError
from railway_agent.portfolio.constraint_compiler import compile_to_delay_injection

# 顶层薄封装：实时卡 → v2 族内 KNN（matched=False 为 fail-closed 降级，不抛异常）
query_portfolio = bridge.query_portfolio

__all__ = [
    "adapter", "bridge", "constraint_compiler", "contracts", "fingerprints",
    "query_portfolio",
    # 常用公开名（blessed re-export，跨模块调用避免重复 import）
    "OnlineFcfsAdapter", "AdapterError", "compile_to_delay_injection",
]
