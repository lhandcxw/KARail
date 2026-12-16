# 复核与重放说明（Windows本机）

执行环境见environment.json，命令及cwd见command_log.md；解释器为E:/Anaconda3/envs/lh/python.exe，均使用-B及PYTHONDONTWRITEBYTECODE=1，临时目录限制为本审计目录tmp/。

无需修改任何源文件，可重复运行只打印结果的最小反例：

```powershell
$env:PYTHONIOENCODING='utf-8'
& 'E:/Anaconda3/envs/lh/python.exe' -B 'D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/reproduce_boundary.py'
```

该脚本当前断言“产品接受、独立检查拒绝”。未来整改后断言不成立应解释为反例状态已改变，不能把此脚本当作期望通过的生产回归。

其他脚本会生成命名证据，设计用于全新审计目录；禁止在此封存目录反复执行并覆盖结果。完整执行顺序在C010/C019/C020/C022/C023/C024/C025/C026中，首次辅助失败C018/C021单列。新轮审计须先重新建立Git/文件基线，再将辅助脚本复制到新的docs/order_logic_audit_时间戳/目录运行；不得照搬本轮HEAD或结论。

原始既有测试是tests/ttr_acceptance/test_core.py，未编辑。run_existing_tests.py原样调用并记录结果；demonstrate_coverage_gap.py则为明确进程内故障注入，只说明现有能力测试的覆盖不足。run_order_audit.py及supplement_order_audit.py里的公开入口故障注入同样不代表原生算法生成非法解。

报告汇总仅将早期native_calls机器字段改名public_solve_cases；同步更新辅助程序的字段名，测试判据没有变化，未重复求解。最终230条分项的原始证据及每项entry_kind保持可追溯。

所有新增文件留在本新目录。没有执行生产整改、格式化、重命名、删除、Git提交/暂存/清理操作。FINDINGS.md与findings.md在本机为同一个大小写不敏感路径，交付链接可直接访问，无需重命名。
