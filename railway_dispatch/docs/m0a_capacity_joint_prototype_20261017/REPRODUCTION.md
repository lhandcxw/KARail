# 第四阶段运行与临时文件清理

Windows PowerShell；使用已存在的bundled Python，不安装依赖。新复跑目录必须为空或尚不存在；不覆盖旧结果。

```powershell
& 'C:/Users/luhang/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_capacity_joint_prototype_20261017/run_all.py' --output 'D:/my-project/railway_dispatch/docs/m0a_capacity_joint_prototype_20261017/replays/run_02'
```

run_02若已存在，使用新编号。入口依次捕获输入、冻结候选合同与96行矩阵、执行F/C/J、永久测试、清理本轮scratch、保护核验并生成报告。无论测试成功或失败，均尝试执行定向清理；失败日志及结果不会删除。每个子进程命令、退出码、耗时、故障信息见RUN_EXECUTION.json和各阶段日志，PYTHONFAULTHANDLER=1已启用。

完整新复跑成功后，才可比较并封存本轮结果：

```powershell
& 'C:/Users/luhang/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_capacity_joint_prototype_20261017/seal.py' 'D:/my-project/railway_dispatch/docs/m0a_capacity_joint_prototype_20261017/replays/run_02'
```

比较全部时刻、资源证书、枚举状态、独立验证、源数据与代码哈希；实测耗时不要求相同。源文件或研究K变化必须使用新的实验版本，不能覆盖为同一模型结果。

临时范围仅为本轮scratch目录及本轮__pycache__，删除前验证解析后绝对路径仍在本轮审计目录内。CLEANUP_REPORT.json记录被删文件名称、大小和SHA。永久test_prototype.py、日志、合同、时刻表、证书、前三轮证据及experiments不在清理范围。

过去第二轮出现过0xC0000005异常，原因仍未知；本轮使用现有另一解释器或复跑成功不等于已定位、处理该历史崩溃。没有随机过程，因而没有抽样seed。
