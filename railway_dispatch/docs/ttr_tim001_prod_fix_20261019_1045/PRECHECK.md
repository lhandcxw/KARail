# 启动核验

根AGENTS、新任务书已全文读取；当前分支 `codex/ttr-solvers-correctness-20261013`、HEAD `9301b066d1c257e6fd71424c78d31cd9879d3589`。git status --short完整1301行（GIT_STATUS_BEFORE.txt），逐项含未跟踪6809行（B004），两种口径不混用。原暂存与非暂存差异原始日志B005/B006保留。

base.py当前40272bytes / SHA256 `d19f5ea32de734656e1b0c9f7685172aa742f36f9883bdf5be2db47ba951d88c`；与任务书和旧审计比对见BASELINE_COMPARISON.json。目标方法当前行号763—809；原RuntimeStop/ProblemError处理、Schedule.update复制.orders实现均已读取。

旧六个审计产物全文及前轮实际命令、原stdout/stderr已读取；测试/夹具/runner源复制到本任务目录时字节完全相同，未改断言。这里只适配独立输出根（新control.py），原工作区不复用旧产物目录。

Python3.10.20 / E:\Anaconda3\envs\lh\python.exe；unittest可用，pytest实际False。MIP回归依赖HiGHS与CBC，API检测见environment.json，实际可执行性由本轮194/旧核心后端用例确认，不重跑无关benchmark、不安装依赖。

已保护11114个既有railway_dispatch文件，包括旧审计和隔离副本；仅允许目标三行异常处理增量。任何无法解释的其他文件漂移停止，不自动恢复。

首次任务书读取工具chunk bbe446未预捕获完整起止；此后命令均记录。当前仅完成启动，Gate0红灯未执行。
