# KARail：L4 评价层与 PolicyEngine 功能分工（冻结实验口径）

**版本**：1.0
**日期**：2026-08-28
**用途**：面向初稿撰写。以**冻结实验口径**（Exp4）为主叙事，说明 L4 评价层与 PolicyEngine 的分工、诊断规则、决策模式、LLM 权限边界与顺序语义；生产完整功能实现（`Layer4Evaluation`）作为参考附后。
**关联文档**：四层工作流见 [LLM_AGENT_WORKFLOW.md](LLM_AGENT_WORKFLOW.md)；算法规范见 [ALGORITHM_SPEC.md](ALGORITHM_SPEC.md)；文档索引见 [README.md](README.md)。

---

## 0. 口径说明

| 口径 | 实现 | 论文表述 |
|------|------|------|
| **冻结实验（主）** | `experiments/exp4/src/policy.py::L4PolicyAdapter` + 复用 `railway_agent/policy_engine.py::PolicyEngine` | **按此表述** |
| 生产完整功能（参考） | `railway_agent/workflow/layer4_evaluation.py::Layer4Evaluation` | 不作论文方法表述 |

冻结实验的 L4 仅消费**运行时信息**（执行状态/验证器 reason code/目标匹配度），不读注入标签（exp4 §3.11.5）。实验环境下 PolicyEngine 的输入全为确定性信号，`llm_suggestion=None`，无 LLM 参与。

---

## 1. 架构位置（冻结实验）

```
L3 求解执行 → 硬约束验证（assess_candidate，fail-closed）→ winner（仅 verified 候选）
    → L4 评价/诊断（内部调用 PolicyEngine 决策）→ decide_action 动作分流 → ARDO 下一尝试
```

- **PolicyEngine 位于 L4 诊断内**：`L4PolicyAdapter.diagnose` 第三步调用 `PolicyEngine.make_decision`（`policy.py:84`）。
- **不是** L3/L4 之间的独立层，**不是** L4 之后。
- L3 硬约束验证在前（`experiments/exp3/validation.py::assess_candidate`），winner 仅在 verified 候选中选择。

---

## 2. L4 评价层职责（冻结实验，`L4PolicyAdapter.diagnose`）

按序执行 4 步：

| 步 | 诊断 | 条件 | 输出 | 动作 |
|:---:|------|------|------|:---:|
| 1 | **F1 执行失败** | `status ∈ {TIMEOUT,ERROR,FAILED}` 或 `schedule_nonempty=False` | failure_type=F1 | none |
| 2 | **F3 目标失配** | 硬约束 PASS 且 `winner_cost > best_executed_cost + tau_q(0.5)` | failure_type=F3, policy=FALLBACK | replan |
| 3 | **PolicyEngine 三模式决策** | 调用 `make_decision`（信号全部确定性） | policy_decision | — |
| 4 | **失败分类** | ACCEPT→clean；`hc=VIOLATION`→F2；其余→F1 | failure_type | — |

**诊断输入**（仅运行时信息）：`status`、`assess`（`hard_constraint_status`/`admission_status`/`violated_constraints`/`schedule_nonempty`）、`winner_cost`、`best_executed_cost`、`max_delay_min`。

**动作分流**（`decide_action`，按方法开关 A0-A3）：

| 方法 | attempt2 动作 |
|------|------|
| A0/A1 | none（无评价 / 评价无恢复） |
| A2 | 一律 replan（LLM 重规划，无 fallback） |
| A3 | **F1 → next_solver**（下一可用求解器）；**F2/F3 → replan**；attempt3 全部类型统一 terminal FCFS |

---

## 3. PolicyEngine 职责（三模式规则决策，实验复用）

**定位**：独立于 LLM 的规则安全层，输出最终决策；LLM 无权覆盖决策结果（类 docstring）。

### 3.1 实验口径下的输入构造（`policy.py:73-92`，全确定性）

| 信号 | 构造 | 说明 |
|------|------|------|
| `is_successful` | `status == "SUCCESS"` | 执行状态 |
| `validation_result.is_valid` | `hard_constraint_status != "VIOLATION"` | 硬约束结果（来自 L3 assess_candidate） |
| `evaluation_result.is_feasible` | `hc==PASS` 且 `admission_status==PASS` | 准入 + 硬约束 |
| `evaluation_result.feasibility_score` | `1.0`（hc==PASS）否则 `0.0` | **确定性**，非 LLM |
| `evaluation_result.max_delay_minutes` | L3 指标 | 确定性 |
| `risk_warnings` | `violated_constraints` | 确定性 |
| `llm_suggestion` | `None` | 无 LLM |

### 3.2 决策规则（`make_decision`，优先级自上而下）

| 优先级 | 规则 | 触发条件 | 输出 | confidence |
|:---:|------|------|:---:|:---:|
| 1 | 求解失败 | `is_successful=False` | RERUN | 1.0 |
| 2 | 硬约束验证失败 | `validation_result.is_valid=False` | FALLBACK | 0.95 |
| 3 | 评估不可行 | `is_feasible=False` | FALLBACK | 0.9 |
| 4 | 可行评分过低 | `feasibility_score < min_feasibility_score` | RERUN | 0.8 |
| 5 | 质量门控拒绝 MIP | `solver_mode=fcfs_only` | FALLBACK | 0.9 |
| 6 | 最大延误超硬阈值 | `max_delay > max_delay_threshold` | FALLBACK | 0.85 |
| 7 | 严重风险警告 | 含「严重/危险/critical/danger」 | FALLBACK | 0.9 |
| 8 | LLM 建议 | 任意 | 仅记录 | — |
| 10 | 默认 | 均未触发 | ACCEPT | 0.8 |

### 3.3 阈值（按场景，实验冻结于 train/validation）

| 场景 | max_delay_minutes | min_feasibility_score | max_risk_level |
|------|:---:|:---:|:---:|
| TEMP_SPEED_LIMIT | 30 | 0.5 | medium |
| SUDDEN_FAILURE | 45 | 0.4 | medium |
| SECTION_INTERRUPT | 60 | 0.3 | high |
| UNKNOWN | 30 | 0.5 | medium |

### 3.4 软边界机制

延误在阈值 90%~100% 区间：不直接 FALLBACK，按 `soft_confidence = 0.5 + 0.3×(1−Δ/区间宽)` 降低 ACCEPT 置信度。

### 3.5 输出

`PolicyDecision`：`decision`（ACCEPT/FALLBACK/RERUN）、`reason`（中文原因，含实际值/阈值）、`confidence`、`suggested_fixes`。

---

## 4. 分工边界（冻结实验口径）

| 工作 | 归属 | 说明 |
|------|------|------|
| **硬约束核验** | **L3**（`assess_candidate`，5 项 fail-closed） | winner 前执行；结果作 PolicyEngine 规则2 输入 |
| **候选 winner 选择** | **L3**（仅 verified 候选，Q/E 目标） | 在约束验证之后 |
| **目标评价** | **L4**（F3 目标失配：`winner_cost > best_executed_cost + tau`） | 目标维度诊断 |
| **规则裁决** | **PolicyEngine**（三模式决策） | L4 诊断内调用 |
| **动作分流** | **L4**（`decide_action`） | F1→next_solver；F2/F3→replan；attempt3→FCFS |

**要点**：硬约束在 L3 先验（fail-closed，winner 仅在 verified 中选）；目标评价在 L4 后验（F3 + PolicyEngine 延误阈值）。顺序为「硬约束 → winner → 目标评价」。

---

## 5. LLM 权限边界

1. **冻结实验中无 LLM 参与 L4 决策**：`llm_suggestion=None`，`feasibility_score` 由硬约束结果确定性构造，全部输入为运行时信息。
2. **生产口径声明**：类 docstring「LLM 无权覆盖决策结果」；规则8 仅日志记录。生产 L4 的 LLM 产出的 `feasibility_score`/`risk_warnings` 可**间接影响**规则3/4/7，但不能直接指定或推翻决策。
3. **论文表述建议**：L4 决策为确定性规则，可复现、可审计；不将 LLM 评估表述为决策主体。

---

## 6. 顺序语义（冻结实验，论文表述用）

```
L3 求解 → 硬约束验证（assess_candidate，fail-closed）
       → winner（仅 verified 候选，Q=argmin total_delay tie-aware / E=质量门 1.15 内 argmin time）
       → L4 diagnose：F1 执行 → F3 目标 → PolicyEngine 三模式 → 分类 F2/F1
       → decide_action：F1→next_solver / F2,F3→replan / attempt3→terminal FCFS
```

ARDO 三次尝试：attempt1=primary；attempt2=反馈动作（按失败类型分流）；attempt3=terminal FCFS。

---

## 7. 论文初稿表述建议

1. **L4 定义**（冻结口径）：评价与诊断层——检测执行失败（F1）、约束违规（F2）、目标失配（F3），经 PolicyEngine 规则裁决输出三模式决策，并按失败类型触发 ARDO 动作。
2. **PolicyEngine 定义**：独立于 LLM 的规则安全层，输出 ACCEPT/FALLBACK/RERUN；阈值按场景冻结于 train/validation。
3. **决策-动作映射**：RERUN/FALLBACK → 触发 ARDO；安全类（约束违规）→ 重规划；质量类 → 重规划/下一求解器；ACCEPT → 采用 verified 最优解。
4. **顺序表述**：硬约束先验（fail-closed）→ winner → 目标评价（F3 + PolicyEngine）。
5. **生产完整功能差异**（如论文相关工作/未来工作提及）：生产 L4 含 LLM 评估（feasibility_score/risk_warnings/NL 方案）与 `validate_schedule` 约束验证，为完整功能口径，未纳入 Exp1—Exp6 验证。

---

## 8. 边界

1. 本文档以冻结实验口径为准；生产完整功能（`Layer4Evaluation`）仅作参考，未纳入实验验证，论文不得表述为实验结论。
2. 无定量性能声称。


## 9. 2026-10-06 当前产品路径（与上述冻结实验分开）

本节更新产品实现，不改写Exp4实验方法或结果；以上涉及旧生产LLM评分顺序的描述仅保留为历史口径。

`Layer4Evaluation.execute` 先选择一致的优化时刻表，检查原始/调整后到发字段、延误和关键指标，运行 `rules.validator.validate_schedule`，再调用 PolicyEngine。兼容字段 `feasibility_score` 在该路径是程序准入标志0/1，不是LLM预测或概率；模型评分不会影响Policy。

未获准入仅返回诊断与RollbackFeedback，用于reflect/replan，不调用解释模型。硬约束验证通过且PolicyEngine=accept之后，才检索L4参考、调用原基座生成说明，并检查JSON、日期、车次、展示时刻归属与覆盖、数值、引用及约束结论。检查未通过时采用程序事实说明。该有限检查不构成任意自然语言语义正确性的证明。

ARDO不再以“仅硬约束通过的fallback”返回成功；终端FCFS也执行同一L4规则门，拒绝时返回success=False。对冻结实验复现和新产品终局的比较必须明确区分版本。指标缺失保留null、评级unknown，前端显示待确认。

当前证据见本轮报告（历史路径 `datasets/task_routing_l4_20261006/REPORT.md`，本工作区缺失）。未在现场、全线、全部求解器或远程vLLM上验收。
