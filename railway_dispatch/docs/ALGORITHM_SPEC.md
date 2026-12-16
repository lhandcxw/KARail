# KARail：算法规范（冻结系统）

**文档版本**：5.0
**日期**：2026-08-07
**用途**：8 种官方求解器（FCFS/MIP/MaxDelayFirst/Hierarchical/ILS/ALNS/GA/PSO）的正式算法描述、Exp3 候选集构造、winner 选择与约束验证。适用于 IEEE TII 论文 Methods 章节。
**v5.0 更新（2026-08-07）**：对齐冻结系统。删除早期 SolverSelector 评分/Pareto 推荐/多算法对比框架作为执行路径的表述（实验 L3 直接经 `solver_runner` 执行候选集）；新增 E0-E3 候选集与 Q/E winner 冻结口径；验证器 fail-closed 语义；硬超时负路径。

---

## 1. 问题建模

### 1.1 符号体系

| 符号 | 说明 |
|------|------|
| $\mathcal{T}$ | 列车集合，$|\mathcal{T}| = n$（运行图 147 列） |
| $\mathcal{S}$ | 车站集合，$|\mathcal{S}| = m$（13 节点） |
| $t_i$ / $s_j$ | 列车 $i$ / 车站 $j$ |
| $a_{ij}, d_{ij}$ | 计划到达/发车时间（自午夜起秒） |
| $A_{ij}, D_{ij}$ | 实际到达/发车时间（决策变量） |
| $h$ | 最小追踪间隔，$h = 180$ 秒 |
| $\tau^{\min}_{j,j+1}$ | $s_j \to s_{j+1}$ 最小区间运行时间 |
| $\sigma^{\min}_{j}$ | $s_j$ 最小停站时间（停车站 120s / 通过站 0s） |
| $c_j$ | $s_j$ 股道数 |
| $\delta_{ij}$ | 注入列车 $t_i$ 在 $s_j$ 的初始延误（秒） |

### 1.2 目标函数（Exp2—Exp6 冻结）

求解器统一以 `min_total_delay` 运行；Q/E 仅为评价/选择口径（§3.11.2）：

- **Q**：$O1 = \min \sum_{i,j} \left( \Delta^{\text{arr}}_{ij} + \Delta^{\text{dep}}_{ij} \right)$（总延误）
- **E**：$O1$ 质量门内最小化求解时间（质量门 `total_delay ≤ 1.15 × min`）

---

## 2. 官方求解器白名单

`OFFICIAL_SOLVERS = ["fcfs", "mip", "max-delay-first", "hierarchical", "ils", "alns", "ga", "pso"]`
（`experiments/exp2/src/methods.py`、`experiments/exp3/src/solver_runner.py` 同源，kebab-case 注册名）

| 求解器 | 类型 | 实现文件 | 描述 |
|--------|------|----------|------|
| **FCFS** | 启发式 | `solver/fcfs_scheduler.py` | 先到先服务，仅延误传播，无主动优化，强制安全基线 |
| **MIP** | 精确 | `solver/mip_scheduler.py` | 混合整数规划，全局最优性强 |
| **MaxDelayFirst** | 启发式 | `solver/max_delay_first_scheduler.py` | 最大延误优先，快速缓解极端延误 |
| **Hierarchical** | 混合 | `solver/hierarchical_scheduler.py` | 分层调度，兼顾质量与速度 |
| **ILS** | 元启发式 | `solver/ils_scheduler.py` | 迭代局部搜索，强邻域扰动 |
| **ALNS** | 元启发式 | `solver/alns_scheduler.py` | 自适应大邻域搜索，鲁棒性好 |
| **GA** | 种群 | `solver/ga_scheduler.py` | 遗传算法，全局探索 |
| **PSO** | 种群 | `solver/pso_scheduler.py` | 粒子群优化，连续解空间搜索 |

---

## 3. MIP 调度器

### 3.1 决策变量

- $A_{ij} \in \mathbb{Z}_{\geq 0}$：实际到达；$D_{ij} \in \mathbb{Z}_{\geq 0}$：实际发车
- $\Delta^{\text{arr}}_{ij}, \Delta^{\text{dep}}_{ij} \in \mathbb{Z}_{\geq 0}$：到发延误
- $M$：最大延误

### 3.2 完整约束集

**C1 初始延误注入**：$A_{ij} \geq a_{ij} + \delta_{ij}$

**C2 区间运行时间下限**：$A_{i,j+1} - D_{ij} \geq \tau^{\min}_{j,j+1} \times 0.8$

**C3 追踪间隔**：同股道相邻列车 $D_{kj} - D_{ij} \geq h$（股道轮询分配 $\text{track}(t_i) = \text{sort\_index}(t_i) \bmod c_j$）

**C4 最小停站**：停车列车 $D_{ij} - A_{ij} \geq \sigma^{\min}_j$

**C5 延误定义**：$\Delta^{\text{arr}}_{ij} \geq A_{ij} - a_{ij}$，$\Delta^{\text{dep}}_{ij} \geq D_{ij} - d_{ij}$，$M \geq \Delta_{ij}$

**C6 时间单调性**：$A_{ij} \leq D_{ij} \leq A_{i,j+1}$

### 3.3 求解配置（冻结）

- 引擎：PuLP + HiGHS
- `time_limit = budget_s`（由硬超时预算传入，MIP 显式传 time_limit）
- 最优性间隙：1%（求解器内部默认）
- 超时 → TIMEOUT 负路径，不参与 winner

---

## 4. FCFS 调度器

确定性启发式，模拟调度员行为：按计划顺序行进，追踪间隔被违反时延误向前传播。

```
算法：FCFS
1  S_opt ← 计划时刻表
2  for (train_id, station, delay) in DI:          # 初始延误
3      for 后续车站 s：S_opt[t, s] += delay
4  for 车站 s（径路顺序）：                          # 追踪间隔传播
5      if track_count == 0: continue
6      按 original_departure 排序；last = [0]*c_j
7      for (idx, train): 
8          track = idx % c_j
9          required = max(dep, last[track] + headway)
10         if 需要延误: 传播到后续所有车站
11         last[track] = S_opt[train, s].departure
12 for 列车 t, 车站 s：                               # 冗余恢复
13     停站压缩：recover = min(stop_redundancy, current_delay)
14     区间压缩：recover = min(section_redundancy, interval - min, current_delay)
15     恢复传播到后续车站
```

- 复杂度：$O(m \cdot n \log n)$
- 冗余恢复系数：停站冗余 × 0.8、区间冗余 × 0.8（`dispatch_env.yaml`）

---

## 5. MaxDelayFirst / Hierarchical / ILS / ALNS / GA / PSO

| 求解器 | 核心策略 | 说明 |
|--------|----------|------|
| MaxDelayFirst | 按最大延误贪心优先处理 | 关键列车保障、MIP 热启动 |
| Hierarchical | FCFS 基线 → 自适应 MIP 窗口 → 质量门 → 合并 | 大规模通用推荐；窗口按延误等级动态半径（±3/4/5/6 站） |
| ILS | 迭代局部搜索 + SA 接受准则 | 单点大延误恢复 |
| ALNS | 自适应大邻域搜索 | 大规模速度-质量平衡 |
| GA | 排列编码 + PMX 交叉 + 锦标赛选择 + 精英保留 | 大规模组合优化 |
| PSO | 连续优先级编码 + 时变惯性权重 + 停滞重启 | 大规模快速收敛 |

实验口径：GA/PSO/ILS/ALNS 用求解器默认迭代参数（不降档），超时由外部 OS 级硬超时截断——有限预算下启发式不可靠是 RQ3 核心实证。

---

## 6. 候选集构造（Exp3 冻结，`solver_runner.py`）

| method_id | 候选集 | 预算（s） |
|-----------|--------|-----------|
| E0 `EXP3_FCFS_ONLY` | {fcfs} | fcfs 30 |
| E1 `EXP3_PRIMARY` | {fcfs, primary} | fcfs 30 + primary 120 |
| **E2 `EXP3_PRIMARY_SECONDARY`** | **{fcfs, primary, secondary}** | fcfs 30 + 其余 60 |
| E3 `EXP3_ALL_8_REFERENCE` | {8 个官方求解器} | fcfs 30 + 其余 120 |

- 候选按 canonical ID 去重，保持 OFFICIAL_SOLVERS 顺序；fcfs 强制首位。
- 串行执行；`observed_solver_work = Σ candidate wall-clock`。
- fcfs_cache：同一 (scene, objective) 的 fcfs 物理执行一次，其余含 fcfs 方法共享（raw 记 `computed_reuse`）。

---

## 7. Winner 选择（Exp3 冻结，`winner.py`）

输入：仅 **verified 候选**（通过 §8 验证器）。

- **Q**：`argmin total_delay_min`；tie（`≤ tie_tolerance_q = 0.5 min`）按官方顺序取小 index。
- **E**：先质量门 `total_delay_min ≤ 1.15 × min(verified)`，再 `argmin time_s`；tie 同 Q。
- 无 verified 候选 → `winner = None, reason="no_verified_candidate"`（缺失不填 0）。

---

## 8. 约束验证（fail-closed）

`validation.py::assess_candidate`（独立于 metric_engine 的规则验证器），任一失败 → 未验证：

1. **时间单调性**：$A_{ij} \leq D_{ij}$，$D_{ij} \leq A_{i,j+1}$
2. **追踪间隔**：同股道相邻发车间隔 $\geq h$
3. **区间运行时间**：$A_{i,j+1} - D_{ij} \geq 0.8 \times \tau^{\min}$
4. **通过站排除**：$a_{ij} = d_{ij}$ 车站免于停站检查
5. **schedule 非空**：成功候选必须产出非空时刻表

**语义**：求解器 SUCCESS 但未通过验证 = **硬失败**（不可恢复为有效方案）；此语义是 Exp5/6「B4 净恢复=0」与 Exp6 contradictory 失效的结构性基础。

---

## 9. 执行语义：OS 级硬超时

`hard_timeout.py::run_with_hard_timeout`（subprocess + 信号）：

- 超时 → `ST_TIMEOUT`（记 `hard_timeout:{budget_s}`），负路径，不计入 verified/winner，计入 observed_solver_work。
- 异常 → `ST_ERROR`；求解器返回失败 → `ST_FAILED`；成功 → `ST_SUCCESS`。

---

## 10. 完整功能模块（非冻结执行路径）

以下模块保留在完整产品框架中；其功能不等同于 Exp1–Exp6 的实验验证结论，当前职责见 [架构与资产](ARCHITECTURE_AND_ASSETS.md)：

- `railway_agent/solver_selector.py`：规则推荐基线，用于 `SolverRecommendationSkill`（技能名 `compare_strategies`）；当前 L3 校验推荐并按既有 FCFS 基线执行。
- `scheduler_comparison/`（comparator/metrics/scheduler_interface）：多算法对比、指标与适配注册，接口见 [INTERFACE_CONTRACTS.md](INTERFACE_CONTRACTS.md)。
- `solver/rolling_horizon/`（同名包，6 文件）：滚动时域编排器，独立模块，未纳入 Exp1-6 主线，详见 [ROLLING_HORIZON_SCHEDULER.md](ROLLING_HORIZON_SCHEDULER.md)。
