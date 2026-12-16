# Portfolio v2 经验库：离线穷举与在线数据驱动决策

本文件区分产品接线与冻结实验口径；当前接口以 [接口契约](INTERFACE_CONTRACTS.md) 为准。

---

## 摘要

Portfolio v2 是 KARail 系统 L2 的求解器推荐数据源。核心思想源自 **Algorithm Portfolio Selection**（Rice 1976）：在 540 个离线基准场景上穷举全部 8 个官方求解器，构建场景特征向量库；在线时将当前任务经「在线真实 FCFS」条件化，提取唯一七维特征，在 **Portfolio-Train** 内按场景族 KNN 检索，返回历史求解器表现证据供 LLM 规划。该模块零模型训练、增量可扩展，为 LLM Agent 提供可解释的定量数据支撑。调度员在环验证推荐方案。

---

## 1. Portfolio v2 冻结事实（`knowledge/portfolio/published/v2/`）

| 属性 | 值 |
|---|---|
| 版本 | `portfolio_v2`（2026-08-03 发布，readonly） |
| 场景总数 | 540 |
| 场景族 | TSL（`temporary_speed_limit_abstract_v0`）=180，SF（`sudden_failure_abstract_v1`）=180，SB（`section_blockage_abstract_v1`）=180 |
| 基础物理条件 | 180 unique（继承 `benchmark_results_exp2_v9_salvaged.json`），每条件派生三类简化约束 |
| 官方求解器 | fcfs, mip, max-delay-first, hierarchical, ils, alns, ga, pso |
| Solver profiles | 4320（100% success，0 fail/timeout/infra） |
| Split | train/validation/test = 360/90/90（120/30/30 bases，物理条件指纹零交叉） |
| 特征维度 | 7 维（求解器无关，全部来自在线 FCFS 或静态计算） |

---

## 2. 在线 FCFS→Portfolio v2 适配器（运行时单源上移产品）

**运行时实现单源** `railway_agent/portfolio/adapter.py`（权威，release `portfolio_v2_online_fcfs_adapter_v1`）；`experiments/portfolio_adapter/src/adapter.py` 为 **re-export shim**（指向产品实现，实验 runner 引用点零改动）。编译核心 `constraint_compiler.py` 由 `experiments/tii_experiments/portfolio_expansion_v2/src/` 逐字迁入产品 `railway_agent/portfolio/`（同一函数、产品 import）。

```
Grounded 事故卡片（实时）
  → bridge.query_portfolio 按族编译（constraint_compiler）
  → 在线真实运行 FCFS（solver/fcfs_scheduler.py::FCFSScheduler；支持 SIGALRM 的主线程采用 30 秒超时，Windows/后台线程不强制中断）
  → 唯一 v2 七维特征适配器
  → 仅 Portfolio-Train 内按场景族检索（k=3）
  → OOD 门控 → 确定性排序证据（生产 L2 观测；匹配返回 matched=True）
  → 不可编译/越族/OOD → matched=False 降级（reason 透出，不抛异常）
```

### 2.1 七维特征（求解器无关）

| 维度 | 含义 | 权重 | 来源 |
|------|------|:---:|------|
| `affected_trains` | 受影响列车数 | 1.0 | 在线 FCFS 输出 |
| `total_delay_fcfs_min` | FCFS 总延误（分钟） | 2.0 | 在线 FCFS 输出 |
| `max_delay_fcfs_min` | FCFS 最大延误（分钟） | 1.5 | 在线 FCFS 输出 |
| `propagation_depth` | 延误传播最深站数 | 1.0 | FCFS/静态 |
| `station_centrality` | 事故站在线路中心度(0-1) | 0.5 | 静态拓扑 |
| `traffic_density` | 事故站发车密度 | 0.5 | 时刻表统计 |
| `network_scope` | 影响范围（受影响/总列车 147） | 0.5 | FCFS/静态 |

- 距离：**加权标准化欧氏距离**（weights 1.0/2.0/1.5/1.0/0.5/0.5/0.5）；标准化用发布 scalers（SF/SB）+ TSL DP6 重推导。
- **k=3**；OOD = 族内 train LOO 最近距离 95 分位。
- 检索池：仅 `split=train`，按场景族硬隔离。

### 2.2 冻结契约（fail-closed）

| 契约项 | 值 |
|---|---|
| FCFS 身份 | `solver/fcfs_scheduler.py::FCFSScheduler` |
| 实例编译器 | `experiments/tii_experiments/portfolio_expansion_v2/src/constraint_compiler.py::compile_to_delay_injection` |
| fail-closed | fcfs_fail_or_incomplete / feature_noncomputable / unknown_or_ambiguous_family / instance_compile_fail / index_load_validation_fail |
| 禁用 | 代理值、常数回退、当前任务预存 solver 结果、Common-Test profile 回填 |
| 隔离 | Common-Test 不进标准化/索引/OOD/特征选择/Golden 期望值构造 |

### 2.3 生产 L2 在线桥（`railway_agent/portfolio/bridge.py`）

- 判定流：`AccidentCard.scene_category` → 三族（临时限速/突发故障/区间封锁）→ 站归一化（走廊 13 站 code）→ affected_train 仅保留经停候选 → 时长 `int(duration_min*60)` → 族相关编译（TSL 全部受影响经停列车、SF 仅最早到达候选、SB 区间上游端 hold）→ `validate_roundtrip` → `adapter.query`。
- 降级（fail-closed，不抛异常、不伪造）：`unknown_family / station_unresolved / section_unresolved / no_valid_train / no_duration / compile_failed / adapter_unavailable / no_neighbor / ood / adapter_error / internal` → `matched=False`（reason 透出）。
- **OOD 不背书**（与冻结 M3/M4 对 OOD 仍给结果不同，生产越分布拒绝排序，写入论文口径）。
- `instance_id = live_{familycode}-{sha16}`（语义指纹，确定性）。
- adapter 进程级懒加载单例；首次查询重算 train 库 ~120 次在线 FCFS（耗时取决于环境，未给出通用性能保证）。

---

## 3. 数据角色与隔离

| 数据角色 | 用途 | 禁止 |
|---|---|---|
| Portfolio-Train（120 bases/360 条） | 构建可检索经验池 | 充当确认测试 |
| Validation（30 bases/90 条） | 冻结 Prompt/阈值/预算选择 | 报告最终主结论 |
| Common-Test（30 bases/90 条） | Exp2—Exp6 冻结方法最终重评估 | 训练/调参/选择模型/修改指标 |

- 统计独立单位 = base_condition_fingerprint；同一 base 的 TSL/SF/SB 重复测量成块统计。
- 指纹零交叉（Exp2 独立复算确认）。

---

## 4. 规划方法（Exp2 M1-M4）

| 方法 | LLM | Portfolio | 计划 |
|------|:---:|:---:|------|
| M1 GlobalBest | ❌ | ❌ | train 平均代价（Q）或质量门内平均 time（E）前二 + fcfs |
| M2 LLM-only | ✅ | ❌ | LLM 上下文判断 |
| M3 Portfolio-only | ❌ | ✅ | 邻居 KNN 确定性聚合排名前二 + fcfs |
| **M4 LLM+Portfolio** | ✅ | ✅ | LLM 依据 KNN 观测 + 事故卡片综合决策 |

**M4 冻结结果**：M4>>M2 +0.344（Top2 Oracle Hit，Holm p=0.0002）；M4≈M3（NS，诚实负结果）。M4 vs M2 估计「在线 FCFS 条件化 Portfolio 工具链」整体增量，非纯历史检索独立因果。

### 4.1 M4 两阶段工具调用（`methods.py::m4_llm_portfolio`）

```
阶段一：LLM 输出 {"action": "query_portfolio"}（tool_calls=1）
  → 真实执行 adapter.query → observation {
      n_neighbors, is_ood, q_rankings, e_rankings, neighbor_distances}
  → observation_hash = sha256(json)
阶段二：注入观测 → LLM 输出 preference_ranking（top-2 不同 + fcfs）
  → _normalize_plan 归一化
```

### 4.2 确定性聚合（M3）

- Q：邻居 solver profiles 平均 total_delay 升序。
- E：质量门 `total_delay ≤ 1.15 × min` 后平均 time_s 升序。
- 取前二 + 强制 fcfs。

### 4.3 完整知识工具：Oracle 规则引擎 + 案例检索（生产 L2 能力）

> 冻结实验（Exp2 M4）仅用 `query_portfolio`。生产 L2 ReAct 还具备以下两个求解器推荐工具（详见 [工作流文档](LLM_AGENT_WORKFLOW.md) 的 L2 工具与协议部分），作为 Portfolio 失效时的冷启动兜底与历史经验参考。

**OracleRuleEngine（`workflow/oracle_rule_engine.py`）**：
- 27 个场景桶 = 3 场景 × 3 延误桶 × 3 规模桶；另有 9 个通用桶。
- 推荐来自代码中的预置规则表，本轮未核验百分比标签的统计来源及概率含义，不作为已复算的实验统计引用。`confidence` 是前两项优势比经截断得到的启发式分值，不是 Gini 系数或校准概率。
- 工具 `query_oracle_stats`：`(场景类型, 延误, 列车数) → 求解器胜率排名`，L2 冷启动安全网 + 交叉验证。

**CaseRetriever（`case_retriever.py`）**：
- 场景指纹按类型、故障、位置、时长、列车数量、时段及高峰标志加权计算相似度，无模型调用。
- 返回 Top-K 历史成功案例（含求解策略 decision_trace 与效果 outcome），工具 `query_similar_cases` 注入 L2。
- 写入端：CaseManager 认证后持久化（7 层安全门禁），`knowledge/l4_cases/`。

**论文表述**：冻结实验验证的是 `query_portfolio`（Portfolio v2）链路；Oracle/案例工具为系统完整功能，未纳入实验主链路，论文按冻结口径描述。

---

## 5. 关键文件

| 文件 | 位置 | 类型 |
|------|------|------|
| `portfolio_v2.json` | `knowledge/portfolio/published/v2/` | 冻结数据（4320 profiles） |
| `feature_scalers_v2.json` | 同上 | 族别标准化 |
| `split_manifest_v2.json` | 同上 | 360/90/90 划分 |
| `adapter.py` | `railway_agent/portfolio/` | 运行时权威实现（在线 FCFS + KNN；`experiments/portfolio_adapter/src/` 为 shim） |
| `constraint_compiler.py` | `railway_agent/portfolio/` | 实例编译器产品单源（实验 `portfolio_expansion_v2/src/` 原样留作冻结溯源） |
| `bridge.py` | `railway_agent/portfolio/` | 生产 L2 在线桥（实时卡→编译→查询→matched/降级） |
| `contracts.py` / `fingerprints.py` | `railway_agent/portfolio/` | 冻结契约常量单源 / 语义指纹 |
| `query.py`（v1） | — | **已删除**（v1 权重余弦 KNN 废除，旧基准与生成模块因实验依赖保留；无调用方的 `_legacy/` 已删除） |
| `methods.py` | `experiments/exp2/src/` | M1-M4 规划 |
| `scenario_generator.py` / `benchmark_runner.py` | `knowledge/portfolio/` | 离线构建（历史资产，审计再生成） |

---

## 6. 学术定位

### 6.1 相关文献

- Algorithm Selection: Rice (1976)。
- Solver Portfolio: Gomes & Selman (2001)。
- Meta-Learning: Hutter et al. (2011) SMAC。
- 铁路调度：Tornquist & Persson (2007)、Sama et al. (2017)。

### 6.2 论文贡献边界

1. Portfolio 是 L2 知识增强来源，**不单独承担论文核心贡献**（§1.2 总纲）。
2. 核心贡献在完整 Agent 链路与可验证闭环；Portfolio 提供可解释的数据驱动推荐。
3. 不得用最近邻查表结果证明超出 Portfolio 支持范围的极端规模/新故障/跨线路泛化（§2.4 禁止）。

---

## 7. 论文表述边界

- M4 vs M2 是「在线 FCFS 条件化 Portfolio 工具链」整体增量（含在线 FCFS、特征、KNN、LLM 决策），不做组件分离因果声明（除非预注册补充消融）。
- 结果须报告 Top2 Oracle Hit、Cost Excess、Cost Excess Q/E 与铁路延误指标（Exp2 冻结）。
- 身份：Common-Test=LOCKED_REEVALUATION 如实披露。
