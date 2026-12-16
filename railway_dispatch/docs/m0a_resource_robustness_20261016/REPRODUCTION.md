# 第二轮诊断复现与封存说明

适用环境：Windows PowerShell；已有解释器E:/Anaconda3/envs/lh/python.exe。只写本新审计目录，原始数据、生产和第一轮目录只读；不安装依赖。固定时间、模型口径和参数来源见COMMON_INPUT.json，源码及环境见SCRIPT_MANIFEST.json和INPUT_MANIFEST.json。

## 完整新复跑

为每次运行选择尚不存在的目录。以下run_03为下一次候选；如已存在，继续使用新编号，禁止覆盖历史证据。

```powershell
$env:PYTHONFAULTHANDLER='1'
& 'E:/Anaconda3/envs/lh/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/run_all.py' --output 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/replays/run_03'
```

run_all.py依次捕获输入、执行516组矩阵、执行22项Fixture、检查保护文件并生成报告。任一子进程非零退出即停止，不能按部分结果通过验收。独立目录的RUN_EXECUTION.json和各阶段日志保留退出码；最终迁移门禁结果看DECISION.json。

## 与主运行对照并封存

只有完整新复跑成功后，才能将实际新目录作为下列参数；此命令更新本轮REPLAY_COMPARISON、FINAL_VERIFICATION和OUTPUT_MANIFEST，不改生产或第一轮。

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/seal_results.py' 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/replays/run_03'
```

对照保留两轮源代码、受保护输入、场景与分配哈希；比较所有516份完整时刻表和非计时结果。实测耗时与gzip封装时间不要求相同。若用户另行修改模型输入、原图或源代码，应建立新的审计版本，不能将不同合同复跑混为同一验收。

## 已发生的异常

首次独立复跑replays/run_01的diagnosis子进程退出码3221225477（0xC0000005），日志停在第96组后，无Python异常堆栈；该次运行不计为通过。原因待确认，我无法验证其具体成因。原目录及RUN_EXECUTION.json保留；未覆盖失败证据。随后以PYTHONFAULTHANDLER=1启动新目录复跑；实际完成状态及采用的复跑路径以REPLAY_COMPARISON.json为准。

最终研究状态BLOCKED_FOR_PRODUCTION_MIGRATION与复现检查PASS可以同时成立：前者针对模型迁移证据，后者仅针对同一研究合同的计算结果一致性。二者都不等于现场运营认证。
