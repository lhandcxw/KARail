# KARail 铁路调度系统

KARail 的本机网页提供 Light 查询、聊天调度和滚动调度。聊天 Heavy、滚动和人工时刻表核验由同一个 DispatchService 管理，分别使用原生 LangGraph 图与 SQLite 检查点。KARail 的 L1–L4、求解器、项目约束和 PolicyEngine 提供领域计算与准入。

## 本机启动

在产品目录使用已配置的 `lh` 环境，运行 `python web/app.py`。依赖入口为 `requirements.txt`，可选 MCP 依赖见 `requirements-mcp.txt`。地址、端口及 HTTPS 以启动日志为准。基础配置为 `config/dispatch_env.yaml`，本机覆盖为 `config/dispatch_env.local.yaml`。模型路径按工作区根目录解析。详见[启动](docs/STARTUP.md)和[运行资产](../RUNTIME_ASSETS.md)。

## 网页操作

- 智能调度通过聊天登记 Heavy 任务。其他会话可提交 Light 查询，滚动表单使用同一有效图和后台队列。
- 两个页面共享任务工作台，展示后端返回的待补充、恢复、人工接管、候选确认和历史状态。可以查看诊断、工具及模型用量、记忆来源、时刻表和运行图。
- 确认提交更新当前有效图。恢复基准以新版本保留历史。服务退出后按后端恢复摘要显式继续。

## MCP

在配置了可选依赖的环境中运行 `python -m railway_agent.adapters.mcp_server`，由客户端连接 stdio。入口提供五个运行图查询工具、分层知识检索和 L1 事实检索，独立记录服务级事件。见 [MCP 契约](docs/HARNESS_MCP_TOOL_BOUNDARY.md)。

## 维护入口

- [当前架构与运行资产](docs/ARCHITECTURE_AND_ASSETS.md)
- [五项 Harness 能力](docs/HARNESS_CAPABILITIES.md)
- [Web 与人在环工作台](web/README.md)
- [产品文档索引](docs/README.md)
- [本机真实验收](docs/HARNESS_FINAL_ACCEPTANCE_20261109.md)

### 提交前检查

在 Windows PowerShell 中进入 `railway_dispatch`，启用项目 Python 环境，并将 Node.js 加入 PATH。

```powershell
python -B -m scripts.check_project
python -B -m scripts.check_project --full --mcp-python ..\.tools\mcp-env\Scripts\python.exe
```

第一条检查依赖方向、循环、必需资产路径和前端组件，并回归聊天停止、工具契约、工作区、编解码、调度图、滚动恢复和指标计算。第二条将 Python 范围扩展到整个 `tests/`，并在指定环境补跑 MCP 检索契约。未安装独立 MCP 环境时可省略 `--mcp-python`，主环境缺少 jsonschema 时该模块会显示为跳过。

任何步骤失败都会中止并返回非零退出码。添加 `--output` 并指定一个新目录可保留架构清单、资产路径和步骤结果。资产清单含本机路径，仅供本地核查。真实 HTTP、跨进程 MCP 和完整推理验收另行执行，见[系统边界与验收](docs/ARCHITECTURE_AND_ASSETS.md#依赖方向与工程检查)。
