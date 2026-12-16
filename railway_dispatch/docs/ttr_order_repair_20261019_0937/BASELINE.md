# 执行基线

任务书 TTR-ORDER-REPAIR-01 明确授权本轮相关生产代码与测试最小整改，替代前轮只读审计限制。根 AGENTS 已完整读取。历史审计文件只读。

本机 Windows / PowerShell，解释器 E:/Anaconda3/envs/lh/python.exe。当前分支 codex/ttr-solvers-correctness-20261013，HEAD 9301b066d1c257e6fd71424c78d31cd9879d3589，已通过 B001/B002 实测，与历史快照相同。

执行前 Git 全量状态含未跟踪文件见 logs/B003.stdout.log，相关差异 B004，全工作区 diffstat B005。baseline_hashes.json 保存全部既有 railway_dispatch 文件 SHA256（排除本任务目录）；baseline_bytes 保存相关源码逐字节原件。已有大量无关用户变更，不恢复、不删除、不暂存。

旧审计七项必读文件已完整载入，哈希及大小见 prior_artifacts_read.json；旧 test_results 的 10 个 FAIL 是同一 ORD-001 重复验证，不能解释为十个独立缺陷。

B006 原样运行旧 reproduce_boundary.py，退出 0：产品 valid=true，独立 checker valid=false；输入 A/B，候选 B/A，只有终点 S1 许可。原始输出完整保留。

新 fixtures、验收脚本、日志均留在本任务唯一目录，旧测试原样运行。预计生产改动仅 rules/ttr_validator.py；若出现必须改变公开 schema、ProblemSpec 语义或搜索空间的情况，停止对应工作。

初始只读工具命令精确起止时间未预先捕获，工具 chunk 保留在 task_plan.md。B001 起重要执行命令逐项保存起止、环境、退出码、原始输出。辅助读取中的 PowerShell glob 路径 rg 报错（f2a3ad，退出1）不属于产品故障；后续使用目录 + -g。
