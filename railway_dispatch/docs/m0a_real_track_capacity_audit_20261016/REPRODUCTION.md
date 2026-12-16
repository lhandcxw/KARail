# 第三轮复现入口

本轮目录沿用启动日期20261016，工作于2026-10-17继续完成。原件工作簿、输入时刻表、前两轮证据和生产只读。使用已经存在的bundled Python 3.12.14与openpyxl 3.1.5，不安装依赖。

PowerShell完整新复跑；run_02为下一次候选，若已存在应使用新编号，不覆盖历史证据：

```powershell
& 'C:/Users/luhang/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_real_track_capacity_audit_20261016/run_all.py' --output 'D:/my-project/railway_dispatch/docs/m0a_real_track_capacity_audit_20261016/replays/run_02'
```

只有完整复跑成功后，才对照主运行并重新封存本轮文件：

```powershell
& 'C:/Users/luhang/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_real_track_capacity_audit_20261016/seal.py' 'D:/my-project/railway_dispatch/docs/m0a_real_track_capacity_audit_20261016/replays/run_02'
```

RUN_EXECUTION.json记录所有子进程命令、退出码、实测耗时和日志；故障处理器PYTHONFAULTHANDLER=1由入口传给子进程。任一步非零退出不计验收通过。若发生失败复跑，其目录、完整日志和退出码须保留，不覆盖删除。

第二轮曾发生0xC0000005退出；其原因仍未知。本轮使用另一现有解释器不等于已定位或纠正该异常。第一次依赖检查发现原lh环境没有openpyxl，随后使用已安装的bundled环境，未联网安装。

输入哈希变化后不能沿用原结果；源代码变化后应建立新实验版本。只重跑test_capacity.py属于Fixture核对，不等于完整F/C/J矩阵复现。
