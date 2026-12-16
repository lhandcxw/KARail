# TTR-TIM-001 生产修复与求解器基线冻结：Codex 可执行任务书

**任务编号：** `TTR-TIM001-PROD-FIX-01`  
**优先级：** P0  
**项目根目录：** `D:\my-project`  
**代码目录：** `D:\my-project\railway_dispatch`  
**审计基线：** `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/`  
**授权范围：** 仅允许对 `railway_dispatch/solver/base.py` 中 `BaseSolver.try_reorder()` 的 TIM-001 普通异常回滚缺陷做最小生产修改，并运行规定回归；只有求解器验收门通过后，才准备阶段 C（基础模型层审计）的计划和材料清单。本任务不授权直接修改建模代码。

---

## 0. 任务目标

关闭已被复现、并在隔离副本中完成红—绿验证的生产缺陷 TIM-001；在当前真实工作区中重新复现、实施最小补丁、运行规定回归并记录结果。随后冻结求解器能力基线，为阶段 C 的建模层审计准备入口材料。

本任务的成功标准不是“代码改完”，而是：

1. 生产中的最小反例在补丁前可复现，在补丁后通过；
2. 换序事务发生普通异常时，候选的时刻与资源队列恢复到调用前状态；
3. 原异常仍被向上传播，不被吞掉或伪装成求解成功；
4. 相关新增回归、既有核心测试和既有顺序专项通过；
5. 生产修改仅限目标异常分支，所有其他用户既有改动保持不变；
6. 所有未通过项如实分类，不把 `UNSUPPORTED_AS_DECLARED`、`BLOCKED_ENVIRONMENT` 或 `NOT_RUN` 算作 PASS；
7. 只有求解器验收门通过后，才生成阶段 C 的审计准备包；本任务不修改模型、编译器、约束参数或目标函数。

## 1. 必须先遵守项目规则与保护工作区

### 1.1 先读规则和核对实际状态

执行前必须重新读取 `D:\my-project\AGENTS.md` 全文，并遵守其中规则。不得假定本任务书可以覆盖项目规则。

记录：

- 当前分支与 HEAD；
- `git status --short` 的完整结果和 changed-path 数量；
- 暂存区与非暂存区是否已有改动；
- `railway_dispatch/solver/base.py` 的字节大小与 SHA-256；
- 审计目录是否存在、旧产物是否完整；
- Python 版本、当前可用测试运行器和 MIP 后端状态（后端只需确认本任务回归是否依赖它，不要重跑无关 benchmark）。

审计报告记录的参考基线为：

- 分支：`codex/ttr-solvers-correctness-20261013`
- HEAD：`9301b066d1c257e6fd71424c78d31cd9879d3589`
- `railway_dispatch/solver/base.py`：40,272 bytes，SHA-256 `d19f5ea32de734656e1b0c9f7685172aa742f36f9883bdf5be2db47ba951d88c`

以上仅是报告中的参照值，不代表当前状态必然相同。

**若当前分支、HEAD、源文件哈希或目标代码上下文与报告不同：不得覆盖文件、不得直接应用整文件副本、不得重置工作区。先分析差异并将结果写入报告；若无法证明最小修改仍适用，暂停修改并返回用户确认。**

### 1.2 工作区保护要求

- 不执行 `git reset`、`git clean`、`git checkout --`、批量格式化、批量重命名或自动 stash。
- 不删除、覆盖、重命名或清理任何已有文件。
- 不提交、不暂存、不推送。
- 所有新报告、日志和新测试只写入本次新建且唯一的目录，例如：
  `railway_dispatch/docs/ttr_tim001_prod_fix_<YYYYMMDD_HHMM>/`
- 若目录已存在，创建新目录，不复用、不覆盖。
- 只允许修改 `railway_dispatch/solver/base.py` 中 TIM-001 对应的异常处理分支。任何其他生产文件差异都必须停止并报告。
- 不安装依赖；优先使用项目现有测试运行器和当前 Python 环境。

### 1.3 执行前文件清单

在任务目录保存 `PRECHECK.md`、`SOURCE_HASHES_BEFORE.json`、`GIT_STATUS_BEFORE.txt`。至少对以下文件计算哈希：

- `railway_dispatch/solver/base.py`
- `railway_dispatch/solver/problem.py`
- `railway_dispatch/solver/contract.py`
- `railway_dispatch/rules/ttr_validator.py`
- `railway_dispatch/solver/mip_scheduler.py`
- `railway_dispatch/solver/fcfs_scheduler.py`
- `railway_dispatch/solver/max_delay_first_scheduler.py`
- `railway_dispatch/solver/ils_scheduler.py`
- `railway_dispatch/solver/alns_scheduler.py`
- `railway_dispatch/solver/ga_scheduler.py`
- `railway_dispatch/solver/pso_scheduler.py`
- `railway_dispatch/railway_agent/hierarchical_scheduler.py`
- `railway_dispatch/scheduler_comparison/scheduler_interface.py`

根据实际测试依赖可增加文件，但不得把哈希清单当成恢复/覆盖文件的依据。

---

## 2. 只修 TIM-001：生产最小补丁

### 2.1 缺陷证据

审计文件：

- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/FINAL_REPORT.md`
- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/FINDINGS.md`
- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/PATCH_VALIDATION.md`
- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/isolated_patch.diff`
- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/FINAL_INTEGRITY.json`
- `railway_dispatch/docs/ttr_timing_capability_audit_20261019_1008/TEST_RESULTS.json`

报告中的缺陷定位为 `railway_dispatch/solver/base.py` 的 `BaseSolver.try_reorder()`，约第 763–809 行。换序候选先修改显式资源队列，再传播和验证；原代码对 `RuntimeStop`、`ProblemError` 有恢复逻辑，但普通 `Exception` 会绕过恢复分支。故障注入时可能留下“新队列 + 旧时刻”的不一致候选。

### 2.2 修改要求

在重新读取当前代码并确认上下文一致后，只在现有 `except RuntimeStop` 与 `except ProblemError` 分支之后、`return True` 之前，增加普通异常的恢复后重抛分支。逻辑与已经验证的隔离补丁一致：

```python
except Exception:
    schedule.clear()
    schedule.update(backup)
    raise
```

注意：

1. 保留现有 `RuntimeStop` 和 `ProblemError` 的行为与顺序；
2. 恢复后使用裸 `raise`，保留原异常类型和 traceback；
3. 不吞异常，不返回 `True`，不将异常转换为成功；
4. 不修改 validator，不放宽任何约束；
5. 不修改搜索、传播、目标、配置、`ProblemSpec`、数据、公开 schema 或其他求解器；
6. 不扩大为 `except BaseException`；本次证据只支持普通 `Exception` 路径；
7. 修改后检查 `Schedule.update(backup)` 是否仍按当前 `Schedule` 实现恢复 `.orders`，不能只检查时间字典；
8. 生产 diff 必须仅包含这一处逻辑。如果需要改其他文件才能通过测试，停止并提交分析报告，不自行扩大范围。

修改后保存 `PRODUCTION_PATCH.diff` 和 `SOURCE_HASHES_AFTER_PATCH.json`。人工可读 diff 必须能清楚看出只有这三行新增；不得用整文件替换。

---

## 3. 测试执行顺序

必须按顺序执行，并逐项保存命令、退出码、stdout、stderr、测试记录和环境信息。先查看审计目录的 `logs/`、测试脚本及 `TEST_RESULTS.json`，复用原有用例和断言；不得凭文件名猜命令。若旧脚本依赖特定工作目录或导入路径，按原记录运行并在 `COMMANDS.md` 记明。

### Gate 0：修复前最小复现（当前生产代码）

使用原报告中的 TIM-001 最小反例/故障注入方式，在本次补丁前执行一次；不要为了复现而修改生产源文件。

需要确认：

- 初始 `Schedule`（时刻与 `.orders`）合法；
- validator 在候选发布前抛出普通 `RuntimeError`；
- 异常向上传播；
- 当前旧实现出现已知不一致：队列已变更但时刻未对应变更，或等价的已记录失败状态；
- 将原始候选、故障注入点、时刻快照、队列快照、异常类型和独立检查结果写入 JSON。

若无法复现，不能直接宣称修复完成。先对照源文件哈希、测试 runner 和故障注入位置；若基线与旧报告不一致，报告原因并暂停后续验收。

### Gate 1：补丁后 TIM-001 最小回归

补丁后执行同一反例至少两次。每次都必须断言：

1. 原异常仍被抛出，异常类型没有被吞掉或替换；
2. `schedule` 中全部到发时刻与调用前快照一致；
3. `schedule.orders` 与调用前快照完全一致；
4. 独立 checker 对恢复后的候选给出与调用前一致的判定；
5. 没有半更新的队列、时刻或目标元数据被作为有效候选发布。

如果失败，停止后续全量测试；保存失败证据，不继续修改其他逻辑。

### Gate 2：本轮 194 项调时与调序联合测试

复用 `ttr_timing_capability_audit_20261019_1008` 中对应的原测试脚本、夹具和断言。不得删除测试、改弱断言、改测试期望或将失败改标通过。

上一轮生产基线为：

- 194 项：186 PASS、5 FAIL、3 `UNSUPPORTED_AS_DECLARED`；
- 5 FAIL 是 TIM-001 在五个共享 `BaseSolver.try_reorder()` 的启发式上的重复观测；
- 3 个不支持项对应 FCFS、MIP、Hierarchical 的 `P_ORDER`，不应强行改成支持。

本轮预期：

- TIM-001 五项重复观测全部转为 PASS；
- 原本适用的其他断言仍通过；
- 三个 `UNSUPPORTED_AS_DECLARED` 保持独立分类；
- 没有新的 FAIL；
- 不得仅凭总数符合预期就通过，必须检查每个 test ID 的状态和证据路径。

若新增 FAIL，先判断是否由本补丁导致；不允许在本轮顺手修复其他缺陷。

### Gate 3：旧核心和顺序回归

按上一轮实际命令重跑：

- 原样旧核心 16 项；
- 原样旧顺序专项 41 项。

测试正文和断言必须保持不变。若测试入口/导入路径适配需要新 runner，只能在本任务目录创建 runner；不能修改原测试断言。明确区分实际重新执行的测试与仅引用历史结果的测试。

### Gate 4：目标范围内附加检查

只在上述测试通过后，进行以下检查：

- `P_FIXED` 下资源队列不被改动；
- `P_ORDER` 的许可局部换序仍能发生，异常路径不会留下半更新状态；
- 最终公开接口在 validator 抛普通异常时返回明确失败，不把非法方案报告为 `success=true`；
- 三类目标的既有独立重算结果不因补丁变化；
- 不支持 `P_ORDER` 的算法仍按声明拒绝；
- 不运行大规模历史 benchmark，不做性能排名，不修改模型参数。

### Gate 5：生产完整性

保存 `SOURCE_HASHES_AFTER.json`、`GIT_STATUS_AFTER.txt`、`FINAL_INTEGRITY.json`。

必须核对：

- `base.py` 除指定异常分支外无其他变化；
- 本任务未修改其他生产文件；
- 其他受保护文件的前后哈希一致；
- 原有 dirty/暂存状态未被清理、覆盖或重置；
- 没有提交、暂存、推送、安装依赖；
- 新增测试产物都在本任务目录；
- 生产文件哈希变化与本次三行补丁相符。

任何无法解释的差异都应判为 Gate 失败，不得自动还原。

---

## 4. 求解器最终验收标准

最终报告按每项测试的实际状态统计，至少包含 `PASS`、`FAIL`、`BLOCKED_ENVIRONMENT`、`UNSUPPORTED_AS_DECLARED`、`NOT_RUN` 和 `TEST_DESIGN_BLOCKED`。不允许只报一个通过率。

只有同时满足以下条件，才允许将本轮求解器修复标记为 `PASS`：

1. TIM-001 补丁前红灯、补丁后绿灯证据完整；
2. 194 项调时/联合测试没有未解释的 FAIL，3 项不支持保持原分类；
3. 旧核心 16 项与旧顺序 41 项重新执行并通过；
4. 独立回滚断言覆盖时刻和显式资源队列；
5. 目标文件之外无意外生产修改；
6. 测试日志、命令、退出码、源文件哈希完整；
7. 没有把未运行、阻塞或不支持项目计入通过项。

如果测试数与历史报告不同，逐项解释差异；不得为匹配历史计数而重复计数或删项。

最终状态按以下规则填写：

- `PASS`：全部适用门通过，没有未解释的失败；
- `PARTIAL_BLOCKED`：存在环境阻塞、未运行或无法核验的关键项；
- `FAIL`：补丁后仍有确定的合同违反、回归失败或工作区完整性问题。

本轮 PASS 的含义仅为“当前受测求解器能力与异常回滚合同通过指定回归”，不代表任意输入全局正确，也不代表基础数学模型或真实铁路物理资源模型已被证明正确。

---

## 5. 阶段 C 准备包：只准备，不改模型

**只有求解器最终状态为 `PASS` 时才执行本节。** 如果是 `PARTIAL_BLOCKED` 或 `FAIL`，仅报告阻塞原因，不进入阶段 C 的实际审计。

在本次新任务目录下创建 `stage_c_preparation/`，输出以下材料。此步骤是资料盘点和任务设计，不允许改动模型、编译器、资源合同、求解器或真实输入。

### 5.1 `SOLVER_BASELINE.md`

固定以下已验证边界：

- 八个求解器各自支持的传播、主动调时、主动压缩、调序和 profile；
- 目标函数的现行定义；
- 当前异常回滚修复与回归证据；
- 已知差异：FCFS 时长语义、启发式额外压缩阈值、MIP 与启发式搜索空间差异；
- 当前不能声称的能力：真实闭塞、进路、股道占用、物理越行安全认证；
- 本次代码版本、哈希、测试计数与限制。

### 5.2 `STAGE_C_SCOPE.md`

把阶段 C 限定为基础 TTR 模型与数据编译核验，暂不扩展临时限速、区间临停、中断或双向列车。

阶段 C 必须按以下顺序推进：

1. 输入数据及事件映射；
2. 原始运行图到 `ProblemSpec` 的编译链；
3. 资源队列与 326 个车对差异的来源、口径和影响；
4. 变量、目标函数、硬约束与各算法实际使用语义的逐项映射；
5. 小规模手算实例的可行/不可行及目标值核验；
6. 基础模型冻结条件；
7. 只有基础模型通过后，才设计场景扩展。

不先调参、不先做性能实验、不增加新场景。

### 5.3 `DATA_AND_COMPILER_INVENTORY.csv`

依据项目真实代码和现有数据建立清单，至少包含：

- 数据/文件名与路径；
- 来源与是否真实线路数据（只记录已有证据，不推测）；
- 原始字段；
- 标准化后的字段；
- station1–13 与实际站名映射；
- 列车 ID、站序、到达/出发时刻、运行/停站时间；
- 资源/股道数来源；
- 资源队列编译入口；
- `ProblemSpec` 相关字段；
- 当前缺失或口径不一致；
- 证据文件与代码行号。

不得把未读到的数据字段编造成已存在；缺失项填 `UNKNOWN/NOT_AVAILABLE` 并说明核验方式。

### 5.4 `CONSTRAINT_TRACEABILITY.csv`

逐项列出当前模型实际存在的约束，并把以下各层对应起来：

`论文/来源（如已核实） → 数学表达 → 输入参数/字段 → 编译位置 → 求解器实现 → validator → 现有测试`

至少盘点：

- 到达/发车事件关系；
- 区间运行时间下限；
- 停站时间下限；
- 延误注入事件下限；
- 资源间隔；
- 固定资源顺序；
- 许可局部换序；
- 冻结事件；
- 时间单位、整数秒与延长服务日；
- 三类目标函数。

若来源论文尚未核实，必须标记 `SOURCE_NOT_VERIFIED`，不得凭记忆编造文献或页码。数学表达与代码不一致时记录差异，不在此步骤直接修正。

### 5.5 `STAGE_C_TEST_PLAN.md`

只设计、不执行建模变更。测试设计至少包括：

- 单列车、无扰动基线；
- 单列车正延误传播；
- 两列车固定顺序与资源间隔；
- 许可局部换序与禁止边界换序；
- 停站/区间时长下限；
- 冻结事件与注入冲突；
- 可行与不可行实例；
- 三类目标的手算对照；
- 原始数据到编译模型的事件/资源一致性；
- 独立 checker 与产品 validator 的共同依赖风险。

每个用例写明输入、预期、独立判据、代码入口、数据来源和失败归因规则。

---

## 6. 最终交付物

本任务唯一目录下必须包含：

1. `PRECHECK.md`
2. `GIT_STATUS_BEFORE.txt`
3. `GIT_STATUS_AFTER.txt`
4. `SOURCE_HASHES_BEFORE.json`
5. `SOURCE_HASHES_AFTER.json`
6. `PRODUCTION_PATCH.diff`
7. `COMMANDS.md`
8. `logs/`
9. `TIM001_REPRO_BEFORE.json`
10. `TIM001_REGRESSION_AFTER.json`
11. `TEST_RESULTS.json`
12. `FINAL_INTEGRITY.json`
13. `FINAL_REPORT.md`
14. `stage_c_preparation/SOLVER_BASELINE.md`（仅求解器 Gate 通过后）
15. `stage_c_preparation/STAGE_C_SCOPE.md`（仅求解器 Gate 通过后）
16. `stage_c_preparation/DATA_AND_COMPILER_INVENTORY.csv`（仅求解器 Gate 通过后）
17. `stage_c_preparation/CONSTRAINT_TRACEABILITY.csv`（仅求解器 Gate 通过后）
18. `stage_c_preparation/STAGE_C_TEST_PLAN.md`（仅求解器 Gate 通过后）

`FINAL_REPORT.md` 必须包含：修复前后最小反例、精确 diff、逐测试结果、异常类型、时刻/队列快照、工作区完整性、最终状态，以及是否达到阶段 C 准入条件。

## 7. 给研究者的最终摘要格式

Codex 完成后先给不超过 15 行摘要：

1. 最终状态；
2. 实际任务目录；
3. `base.py` 是否只增加目标三行；
4. TIM-001 补丁前后最小回归结果；
5. 194 项调时/联合测试逐类计数；
6. 16 项旧核心测试结果；
7. 41 项旧顺序专项结果；
8. 不支持项和未运行项；
9. 生产工作区是否存在其他意外变化；
10. 是否生成阶段 C 准备包；
11. 阶段 C 是否仅准备、尚未修改模型；
12. 最重要的 3 个证据文件路径。

不要用“所有求解器已经完全正确”作为结论。准确表述应限于已声明能力、当前宏观约束合同和实际执行的测试范围。
