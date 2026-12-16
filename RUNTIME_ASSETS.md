# KARail 运行资产入口

当前产品目录为 `railway_dispatch/`。整理后的职责和验证范围见 [系统架构与资产说明](railway_dispatch/docs/ARCHITECTURE_AND_ASSETS.md)。

| 位置 | 用途 | 处理规则 |
|---|---|---|
| `qwen/` | 当前基础模型权重 | 产品必需；不当作下载缓存删除 |
| `models/bge-m3/` | 当前嵌入模型权重 | 检索资产；与产品 Python 模型代码不同 |
| `models/adapters/` | 当前部署的 L1／领域 QA 适配器及指纹清单 | 产品必需；与 `output/` 的训练历史分离 |
| `railway_dispatch/config/` | 默认配置及本机覆盖 | 配置变更后需重启；环境变量可能覆盖文件 |
| `railway_dispatch/data/` | 运营参考数据、L1 冻结参考快照；会话／入口观测及历史调试操作数据库 | 不可整目录清空；会话与操作台账是用户状态，旧调试入口退役不删除历史数据 |
| `railway_dispatch/data/harness/` | 任务／事件、后台命令输入与回执、纠正／人工方案、已确认经验、不可变基准及有效图版本、Heavy／滚动／人工检查点和 OS 锁 | 用户运行状态，不能按缓存清空；tasks.sqlite3 v3 包含 task_commands；memory_episodes 是已确认经验，memory_vectors 为可重建嵌入缓存；任务与三个检查点库协调备份，活动命令须结束或核对中断，锁文件存在不等于执行中 |
| 配置的 harness 运行目录内 `service_observations.sqlite3` | C48 本机服务级 MCP 工具调用原参数、事件与持久回执，独立 schema v1 | 持久观测资产，不是缓存；不挂靠网页用户／任务，不注入经验检索；存在时加入协调备份，活动请求先结束或核对中断 |
| `rolling_checkpoints.sqlite3` 内的 `karail_stage_artifacts` | 可选滚动引用格式的阶段内容 | 与检查点行同库持久化及协调备份。恢复检查引用内容和摘要，已写引用的文件须由支持该格式的当前版本读取 |
| 原数据库旁 `*.pre-v*-*.sqlite3`、维护人员指定的备份／恢复目录 | 升级前单库快照（含既有 v2 与新增 v3）、带 manifest 的协调备份及恢复副本 | 属于运行回退材料，不能按缓存删除；恢复只写新目录，操作见状态维护文档 |
| `railway_dispatch/knowledge/` | 产品知识、QA 原文、Portfolio 数据和检索索引 | 原文／发布数据须保留；索引可再生成但不能与原文一起删除 |
| `railway_dispatch/models/` | Python 领域数据模型源码 | 与根目录 `models/` 的模型权重不同 |
| `datasets/` | 研究来源、训练数据及历史验收记录 | 当前配置的产品启动与本轮知识核验已脱离它；仍有研究和复现价值，不代表可整体删除 |
| `output/` | 原训练检查点、优化器状态及训练记录 | 当前部署适配器已有受保护副本；历史训练恢复仍可能需要原文件 |
| `railway_dispatch/experiments/` | 实验代码与复现材料 | 保持原样；已解除本轮发现的 L1 产品导入依赖 |
| `.tools/` | 本机隔离环境及工具临时目录 | 依赖可重建；不是模型、知识或用户数据的归档位置 |

只读盘点命令（Windows PowerShell，在 `D:/my-project/railway_dispatch`）：

```powershell
& 'E:\Anaconda3\envs\lh\python.exe' -B -m scripts.audit_runtime_assets --strict
```

该命令检查有效配置中的资产根是否存在，不授权删除，也不代替文件指纹、模型推理和业务验收。复制部署时，代码仓库以外的模型与本机配置须一起部署。
