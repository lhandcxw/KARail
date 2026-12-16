# 铁路调度项目

产品入口：[railway_dispatch/README.md](railway_dispatch/README.md)。架构和稳定接口见 [文档索引](railway_dispatch/docs/README.md)。

在已安装项目依赖的 Python 环境中运行：

```text
cd railway_dispatch
python web/app.py
```

运行参数集中在 `railway_dispatch/config/dispatch_env.yaml`，机器覆盖放在同目录 `dispatch_env.local.yaml`。更改后重启进程。模型及实验产物保留原路径。

维护与验证见[产品架构及资产](railway_dispatch/docs/ARCHITECTURE_AND_ASSETS.md)。在产品目录使用已配置的 `lh` 环境执行 `python -B -m unittest discover -s tests -t .`。MCP 的可选依赖见 [requirements-mcp.txt](railway_dispatch/requirements-mcp.txt)。
