# KARail：网络快照切割（Network Snapshot Cutting）

**日期**：2026-10-03
**用途**：描述 `snapshot_builder.py::SnapshotBuilder` 的现有裁剪规则及 L2/L3 接口。
**关联文档**：模块边界见 [架构与资产](ARCHITECTURE_AND_ASSETS.md)；L1-L4 工作流见 [LLM_AGENT_WORKFLOW.md](LLM_AGENT_WORKFLOW.md)；文档索引见 [README.md](README.md)。

---

## 当前产品边界

原生 Heavy 和滚动图按任务输入绑定的有效图生成快照。快照保存局部调整窗口及完整边界上下文，L3 各求解器共用相应约束和冻结事件。局部构建失败时可显式尝试全量快照。窗口外时刻以已核验的冻结参考为准，原始计划与参考差异另行报告。见[共享工作区](HARNESS_SHARED_WORKSPACE.md)及[实际求解矩阵](HARNESS_FINAL_ACCEPTANCE_20261109.md#结果与证据)。

以下为初始裁剪规则及适用范围记录。

## 0. 口径说明

本文档功能为生产代码实现、可运行，**未纳入 Exp1—Exp6 冻结实验验证**。全部切割逻辑为**确定性规则**（无 LLM 行为），不涉及【推测】标注；但切割质量（候选集覆盖准确性、窗口充分性）无基准评测，不可声称定量性能。

---

## 1. 定位与验证范围

- **唯一构建 `NetworkSnapshot` 的入口**：`SnapshotBuilder`（v5.0），单例经 `get_snapshot_builder()` 获取，数据缓存支持 `invalidate_cache()`。
- **功能**：从 `CanonicalDispatchRequest` 切出「空间 + 时间 + 径路」三维观察窗口，输出可直接供求解器使用的完整列车/车站 Dict 数据。
- 候选集由当前规则生成；有限接口测试不证明传播范围完整或所有场景裁剪均充分。

---

## 2. 输入与输出

**输入**：`CanonicalDispatchRequest` + 可选 `time_window`（`{"start","end"}`）/ `window_size`（前后扩展区间数，缺省自动计算）。

**输出** `NetworkSnapshot` 字段：

| 字段 | 内容 |
|------|------|
| `snapshot_time` | 解析请求的 `event_time`，缺失或解析失败时取当前时间 |
| `solving_window` | `{observation_corridor, planning_time_window, window_size, headway_seconds}` |
| `candidate_train_ids` | 三维筛选后的候选列车（已排除时间过滤者） |
| `excluded_train_ids` | 事件前已通过事故位置的排除列车 |
| `trains` / `train_count` | 窗口内列车完整 Dict / 候选数 |
| `stations` | 窗口内车站完整 Dict（按线路顺序） |
| `sections` | 相邻区间信息（`status=normal`, `remaining_capacity=1`） |
| `headways` | 逐区间追踪间隔（源自配置，非硬编码） |
| `current_delays` | 当前初始延误（仅受影响列车） |

---

## 3. 构建流水线

| 步 | 操作 | 函数 |
|:---:|------|------|
| 1 | 读取追踪间隔（`DispatchEnvConfig.headway_time()`，回退 180s） | `_get_headway_seconds` |
| 2 | 动态计算空间窗口（未显式指定时） | `_calculate_dynamic_window_size` |
| 3 | 确定观察走廊 | `_determine_observation_corridor` |
| 4 | 从走廊提取窗口站码 | `_extract_station_codes_from_corridor` |
| 5 | 三维筛选候选列车 | `_filter_candidate_trains` |
| 6 | 时间过滤（已通过列车排除并移出候选集） | `_determine_excluded_trains` |
| 7 | 确定规划时间窗口（显式或默认计算） | `_determine_default_time_window` |
| 8 | 构建窗口内列车/车站/区间/追踪间隔/当前延误 | `_build_trains_in_window` 等 |
| 9 | 组装 `NetworkSnapshot` | `build` |

---

## 4. 动态空间窗口

- **公式**：`propagation_chain = expected_duration_seconds / headway_seconds`；`window_size = int(propagation_chain) + 2`（+2 为安全缓冲：上游 + 下游额外缓冲）。
- **钳制**：`[min_window_size=2, max_window_size=8]`（配置 `snapshot.*`）。
- **示例**：10 分钟延误（600s）→ 传播链 ≈3.3 → 窗口 5；30 分钟（1800s）→ 传播链 ≈10 → 上限 8；5 分钟（300s）→ 传播链 ≈1.7 → 窗口 3。
- **语义**：窗口以事故位置为中心，前后各扩展 `window_size` 站，覆盖延误沿追踪间隔向下游传播的链长。

---

## 5. 观察走廊确定（规则优先级）

| 优先级 | 依据 | 说明 |
|:---:|------|------|
| 1 | `corridor_hint` | 显式走廊，直接采用 |
| 2 | `location.station_code` | 以事故车站为中心，`±window_size` 站构建走廊 |
| 3 | `affected_train_ids` | 取受影响列车径路的**共同车站**，按线路顺序排，首尾 `±window_size` 扩展 |
| 4 | `location.section_id` | 含 `-` 的区间标识直接作为走廊 |
| 5 | 默认 | 全走廊 `station_codes[0]-station_codes[-1]`；无法确定时 `"UNKNOWN"` |

---

## 6. 候选列车三维筛选

**空间维度（基础筛选）**：所有在窗口站码内**有停靠/通过记录**的列车进入基础候选集。

**径路维度（传播边界扩展，`_expand_propagation_boundary`）**：
- 指定 `affected_train_ids` 时，先**强制加入**不在空间窗口内的指定列车（告警提示走廊可能过小）。
- 对每个受影响列车在窗口内各站的到发时刻，扫描其他列车同一车站到发时刻，时间差 `≤ 2×headway`（`time_tolerance`）者判为**延误传播高风险列车**并入候选集。
- 定位：动态窗口已覆盖大部分传播链，本扩展为**第二层安全网**。

**时间维度（排除已通过列车，`_determine_excluded_trains`）**：
- 规则：候选列车在 `location.station_code` 的**发车时刻 < 事件时刻** → 已通过事故位置，不受当前事件影响，**移出候选集**。
- 事件时间解析失败时**保守不排除**（宁留勿漏）。

**输出**：候选集去重排序；日志记录「基础空间 / 传播扩展 / 排除」计数。

---

## 7. 规划时间窗口

默认计算（未显式传入 `time_window`）：
- **起始**：`event_time`。
- **结束**：`event_time + expected_duration + buffer`，`buffer = max(30, int(expected_duration × 0.5))` 分钟。
- 缺失 `expected_duration` 时抛错（无法构建快照）；计算失败回退窗口。

---

## 8. 当前延误构建

- **仅**对 `reported_delay_seconds > 0` 的**受影响列车**分配初始延误，**不**赋给窗口内全部候选列车。
- 其余候选列车（窗口内但不受直接影响）的延误由求解器在传播过程中计算，避免双重计入。

---

## 9. 配置参数

| 配置键 | 值 | 含义 |
|--------|:---:|------|
| `constraints.headway_time` | 180 | 追踪间隔（秒），读取失败回退 180 |
| `snapshot.min_window_size` | 2 | 动态窗口下限（站） |
| `snapshot.max_window_size` | 8 | 动态窗口上限（站） |

---

## 10. 流水线接入

- **构建点**：`llm_workflow_engine.py::execute_full_workflow` 内 `SnapshotBuilder.build(canonical_request)`（完整系统功能路径）。
- **L2 注入**：快照信息（候选列车数 / 走廊）辅助 L2 规模判断与理由生成。
- **L3 注入**：`snapshot.trains/stations` 为 FCFS 基线和全部推荐求解器的共同输入；hierarchical 传入 `external_snapshot=True`，跳过其内部二次裁剪。独立调用且未提供快照时，原有求解器路径保留。
- 请求标识仅从 `metadata.request_id` 读取，不要求新增顶层字段。事故卡到请求的转换保留小数分钟，区间写入 `location.section_id`。

---

## 11. 边界

1. 本模块为**确定性规则**，无 LLM 行为；属完整系统功能，未纳入 Exp1—Exp6 验证，论文不得表述为实验结论。
2. 切割质量（候选集覆盖准确性、窗口充分性）无基准评测，不可声称定量性能。
3. 快车经过走廊但不在窗口内停靠时，列车记录仍保留（避免 L3 误报「0 列受影响」）；停靠站过滤仅限窗口内站点。
4. 快照缺失、构建失败或筛选为空时，现有全量回退仍保留。事件的日内时刻与时区语义、跨日运行图及指定受影响列车和时间排除规则的冲突，未作为本轮裁剪质量结论。
