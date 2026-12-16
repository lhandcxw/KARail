# Harness 实际调用验证

本文件保留 v3 阶段证据。后续 v4 已接入任务台账及短摘要，新增真实执行与退出恢复结果见 [任务执行记录](HARNESS_TASK_EXECUTION.md)；不将后续通过结果回写成 v3 草稿也通过。

日期：2026-11-04。状态：实际求解矩阵及最终 v3 真实模型主路径核验完成；候选准入通过，生成说明使用程序事实回退。事故为明确的测试输入，采用当前运营数据，不将它表述为现场事故记录。

## 实际求解器矩阵

证据：[组合汇总](validation/snapshot_solvers_20261104_boundary/summary.json)、[原生状态及口径](validation/snapshot_solvers_20261104_boundary/native_statuses.json)。命令入口为 scripts/validate_snapshot_solvers.py。

- 使用原实际 L1 输出及标准请求重新构建当前快照；没有替换求解器或伪造求解结果。
- 8 个实际求解器 × 3 个优化目标，共 24 个目标组合，全部通过独立宏观约束检查、共同约束指纹及窗口外冻结事件核对。
- 本次背景为 147 列、13 站；局部候选 61 列、7 站，规划窗 14:56–15:31，共 24 个可调事件、1461 个冻结事件。这些数字仅对应本次测试输入。
- 原生状态：VALID_MACRO_MODEL 10 个、OPTIMAL_FIXED_ORDER 3 个、OPTIMAL_RESTRICTED_FIXED_ORDER 1 个、FEASIBLE_TIMEOUT 10 个。预算内返回已验证可行候选不等于已完成搜索或证明最优。最优性结论只适用于该次共同约束模型，不外推为全网运行最优。
- 24 个组合耗时之和约 1366.65 秒；包括每次快照约束准备、FCFS 基线及 L3 调度／检查成本，不是单个算法的耗时。

共同约束指纹：a3a4cacd557656f6fa60678d56bd2edf6ea6697d6bf90922717e08e87514e252。

## 参考差异及解释范围

冻结参考为经过独立约束检查的、包含本次扰动的 FCFS 候选。552 个窗口外事件与原计划不同；这不是原图错误数，也不是纯事故影响数。用户已确认本轮单列参考差异、继续仿真验证，后续有效图初始化／人工确认时处理基线准入。不能将“冻结事件未偏离参考”写成“窗口外与原图完全相同”。

生成说明的质量与候选准入分别记录。生成草稿不通过事实检查时沿用既有程序事实说明，不以生成评分改变程序验证及 PolicyEngine 决定。跨场景模型能力【未经验证】；模型输出观察仅为本次运行记录，基于模型行为观测总结。

## 真实模型运行的版本区分

| 记录 | 实际调用范围 | 当前解释 |
|---|---|---|
| [早期运行](validation/harness_live_20261104_run1/summary.json) | 普通场景 3 次生成；受控工厂故障回流 4 次生成 | 当时尚未接入完整边界上下文；故障注入单列，不能当作最终无替身验收 |
| [v2 主路径](validation/harness_live_20261104_boundary_actual/summary.json) | 实际 L1／L2／L3／L4，3 次生成，824.118 秒，停在待人工确认 | 已验证边界快照；显式全量回退及 v3 契约在此后加入 |
| [最终 v3 主路径](validation/harness_live_20261104_v3_final/summary.json) | 3600 秒预算，实际本地模型和求解器；3 次生成，1229.587 秒 | 候选通过项目约束与 PolicyEngine，停在 awaiting_confirmation；说明草稿被拒，使用程序事实说明 |

两个已中止的阶段性运行目录各有 interruption.json；不计入通过结果。最终运行保存选定源码 SHA-256、逐阶段原始返回、物理生成事件、完整状态和 SQLite 检查点。scripts/verify_harness_live.py 对记录另行核对，不重跑模型。

[最终记录核验](validation/harness_live_20261104_v3_final/verification.json)的 11 项检查通过，11 个选定源码指纹与验收结束时文件一致。真实 L3 中 FCFS、MIP、hierarchical 均成功，选中首轮获准入候选。计时从案例开始，包含推理、求解及持久化，不包含模型初始化。

最终物理生成：L1 为 80 token／43.216 秒，L2 为 245 token／193.456 秒，L4 为 1024 token／977.473 秒。L4 草稿达到配置上限，事实检查报告“输出不是完整JSON对象”，返回 grounded_fallback。候选准入与说明草稿通过是两项不同结论；本次不能表述为生成说明也通过。该输出长度／生成耗时问题保留为后续 L4 输出契约优化项，不通过跳过事实检查处理。

## 其他实际验证

- [63 项 Python 回归](validation/harness_v3_regressions.txt)通过；既有检查含明确的确定性替身，不能用该数字代替实际模型调用。新增边界／回退检查直接使用运营数据和实际构建器／求解器。[原 LH 环境](validation/harness_original_lh_boundary.txt)另行复核 8 项边界／回退检查通过；这不是额外 8 个独立场景。
- 显式全量回退：无 monkeypatch，向实际构建器提供非法窗口参数产生真实构建异常，再实际构建全量快照并执行 FCFS；范围扩大、原失败原因和实际模型人口均核对通过。原始数据及权重未因该检查修改。
- [实际本机 HTTP](validation/web_http_v3_20261104.json)：最终改动后，原 LH 环境临时绑定 127.0.0.1 端口，首页及证据脚本 HTTP 200，随后关闭服务器；不是 Flask test_client 请求。
- [运行期间检查点读取](validation/harness_live_20261104_v3_final/live_checkpoint_observation.json)：最终 v3 在执行 L4 时，独立进程实际读取到 L1／snapshot／L2／L3，快照约束指纹与 24 组合矩阵一致；观察进程未导入 torch 或调用图。

## 复现环境

Windows PowerShell，工作目录 D:/my-project/railway_dispatch；使用已有隔离环境及当前本地权重，未新增通用 Agent 平台。

```powershell
$env:TEMP = 'D:\my-project\.tools\harness-tmp'
$env:TMP = $env:TEMP
$env:PYTHONIOENCODING = 'utf-8'
$env:HF_HUB_OFFLINE = '1'
& 'D:\my-project\.tools\harness-env\Scripts\python.exe' -u -B -m scripts.validate_harness_live --output docs/validation/new_unique_run --cases normal --seconds 3600
& 'D:\my-project\.tools\harness-env\Scripts\python.exe' -B -m scripts.verify_harness_live docs/validation/new_unique_run
```

输出目录必须不存在，避免覆盖既有证据。每次命令会实际加载和调用本机模型。3600 秒是本次调试预算，不是修改后的生产时延承诺。

Web 主入口仍为旧编排；持久业务任务队列、后台执行归属、人工业务命令、断线续看和确认提交尚未接入。当前图的待确认状态不代表已发布有效图，测试未提交运行图或写入案例库。
