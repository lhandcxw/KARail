# KARail：数据集与铁路环境建模

**文档版本**：5.0
**日期**：2026-08-07
**用途**：真实数据集、网络拓扑、列车特性、约束标定与数据角色隔离。供 IEEE TII 论文的可复现性与数据贡献声明。
**v5.0 更新（2026-08-07）**：对齐 Exp1—Exp6 冻结数据口径；新增数据角色隔离（§6）；约束参数与 `config/dispatch_env.yaml` 逐项核对；删除早期 UAO/L1-L4 工作流关联描述。

---

## 1. 数据来源与范围

### 1.1 来源

京广高速铁路（京广高铁）实际运营时刻表。系统建模北段：

- **起点**：北京西（BJX）
- **终点**：安阳东（AYD）
- **走廊**：13 节点、12 区间

### 1.2 规模（已核实）

| 指标 | 数值 |
|------|------|
| 列车总数 | 147 列（G 字头高速动车组） |
| 车站总数 | 13（12 车站 + 1 线路所 DJK） |
| 区间总数 | 12 |
| 时间覆盖 | 全日运营时段 |
| 数据文件 | `data/plan_timetable.csv`、`data/stations.json`、`data/trains.json`、`data/train_id_mapping.csv`、`data/min_running_time_matrix.csv`、`data/station_alias.json` |

### 1.3 数据真实性声明

本数据**非合成**。到发时间、车次号、车站序列与区间运行时间均来自已发布运营时刻表。区别于随机实例、简化小网络、人工延误场景的先前工作。

---

## 2. 网络拓扑

### 2.1 车站列表（`data/stations.json`，13 站）

| 序号 | 代码 | 名称 | 类型 | 股道数 |
|-----|------|------|------|--------|
| 1 | BJX | 北京西 | station | 7 |
| 2 | DJK | 杜家坎线路所 | line_post | 0（无停站功能） |
| 3 | ZBD | 涿州东 | station | 4 |
| 4 | GBD | 高碑店东 | station | 4 |
| 5 | XSD | 徐水东 | station | 4 |
| 6 | BDD | 保定东 | station | 6 |
| 7 | DZD | 定州东 | station | 4 |
| 8 | ZDJ | 正定机场 | station | 4 |
| 9 | SJP | 石家庄 | station | 11 |
| 10 | GYX | 高邑西 | station | 4 |
| 11 | XTD | 邢台东 | station | 6 |
| 12 | HDD | 邯郸东 | station | 7 |
| 13 | AYD | 安阳东 | station | 4 |

### 2.2 建模特点

- **线路所（DJK）**：`node_type=line_post`、`track_count=0`，无停站，纳入区间运行时间，排除追踪/停站约束。
- **多股道车站**：SJP(11)/BJX(7)/HDD(7)/BDD(6)/XTD(6) 具备并行发车能力。

### 2.3 区间运行时间

标准时间来自 `min_running_time_matrix.csv`；最小安全时间 = 标准 × 0.8（`section_compression_ratio=0.85` 允许压缩，MIP/FCFS 使用 min × 0.8 作为下限）。

---

## 3. 列车数据

### 3.1 特性

- 全部 G 字头（CRH/CRH380/CR400 系列）；长途与中途混合；非所有列车跑完整 13 站。
- 停站模式：大站（SJP/BDD）近乎必停；小站部分通过（arrival == departure）。

### 3.2 数据格式

**`plan_timetable.csv`**（主数据源，147 行 × 13 站 A/D 列）：
```csv
train_id,station_1_A,station_1_D,station_2_A,station_2_D,...
1,06:00,06:05,06:15,06:17,...
```

**`train_id_mapping.csv`**：`numeric_id,train_number`（如 `1,G1215`）。

**`trains.json`**：`{train_id, train_type, schedule:{stops:[{station_code, arrival_time, departure_time, ...}]}}`。

**`stations.json`**：`{station_id, station_code, station_name, track_count}`。

---

## 4. 约束标定（与 `config/dispatch_env.yaml` 核对）

| 参数 | 值 | 来源/文件 |
|------|-----|----------|
| 最小追踪间隔 | 180s（3min） | CTCS-3；`headway_time: 180` |
| 最小停站时间 | 120s（2min） | `min_stop_time: 120` |
| 多股道发车间隔 | 180 / `multi_track_headway_factor=3` | 咽喉区能力 |
| 停站冗余可用比例 | 0.8 | `stop_time_redundancy_ratio: 0.8` |
| 区间冗余可用比例 | 0.85 | `running_time_redundancy_ratio: 0.85` |
| 区间压缩下限 | 标准 × 0.8 | MIP C2 `τ_min × 0.8` |

### 4.1 延误分级（统一）

| 等级 | 范围 | 响应特征 |
|------|------|---------|
| 微延误 | [0, 5) 分钟 | 缓冲吸收，可能无需调整 |
| 小延误 | [5, 30) 分钟 | FCFS/快速启发式 |
| 中等延误 | [30, 100) 分钟 | 传播显著；分层求解器 |
| 大延误 | [100, +∞) 分钟 | 重大扰动；取消/绕行评估 |

---

## 5. 延误注入模型

`DelayInjection` 由一个或多个 `InjectedDelay` 组成：

```python
class InjectedDelay(BaseModel):
    train_id: str                    # 如 "G1563"
    location: DelayLocation          # 车站或区间
    initial_delay_seconds: int
    delay_type: str                  # "primary" / "propagated"

class DelayInjection(BaseModel):
    scenario_type: ScenarioType      # 临时限速 / 突发故障 / 区间封锁
    injected_delays: List[InjectedDelay]
    description: str
```

- **传播机制**：非预计算。初始延误加到受影响列车后续所有车站；追踪间隔强制执行导致级联传播。
- **场景类型**：

| 类型 | 典型原因 | Portfolio v2 场景族 |
|------|---------|---------------------|
| 临时限速 | 天气/维护 | `temporary_speed_limit_abstract_v0` (TSL) |
| 突发故障 | 信号/接触网/设备 | `sudden_failure_abstract_v1` (SF) |
| 区间封锁 | 异物/施工/事故 | `section_blockage_abstract_v1` (SB) |

---

## 6. 数据角色隔离（Exp2—Exp6 冻结）

| 数据角色 | 规模 | 用途 | 禁止 |
|---|---|---|---|
| Portfolio-Train | 120 bases（360 条） | 构建可检索经验池 | 充当确认测试 |
| Validation | 30 bases（90 条） | 冻结 Prompt/阈值/预算/扰动等级 | 报告最终主结论 |
| Common-Test | 30 bases（90 条） | Exp2—Exp6 冻结方法最终重评估 | 训练/调参/选择模型/修改指标 |

- 统计独立单位 = **base_condition_fingerprint**（物理调度条件）；同一 base 的 TSL/SF/SB 为重复测量。
- 三角色指纹零交叉（Exp2 独立复算确认）。
- Common-Test 身份 LOCKED_REEVALUATION；Exp4=AMENDED_POST_HOC、Exp5/6=AMENDED_POST_TEST_EXPLORATORY。
- Exp1 数据：480 条受控自然语言样本（24 任务族×20），用于验证 18 字段 Schema 与 grounding；不表述为真实历史事故日志。

---

## 7. 与公开数据集对比

| 数据集 | 规模 | 真实世界 | 备注 |
|--------|------|---------|------|
| **KARail（本工作）** | 147 列、13 站 | 是 | 京广高铁北京—安阳段 |
| Rotterdam | ~50 列、10 站 | 是 | TR Part B 论文 |
| 常见合成 | 10-50 列 | 否 | 随机生成 |

本数据集特性：纯高速（300-350km/h）；高峰最小追踪间隔 5-6 分钟（世界最密之一）；混合停站模式；线路所精确建模；多股道容量真实。

---

## 8. 数据隐私与伦理

- 已发布运营时刻表，公开信息；无个人/专有/实时数据。
- 局限：静态单日时刻表、单走廊（北京—安阳段）。
- 论文可复现性：数据文件在仓库内、指纹隔离、独立复算一致（Exp2—6 审计全量吻合）。
