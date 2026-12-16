# KARail 本机启动与中断诊断

Windows PowerShell，在已配置的lh环境执行：

```powershell
Set-Location -LiteralPath 'D:\my-project\railway_dispatch'
python web/app.py
```

当前配置端口8081；以终端实际输出地址为准，存在配置证书时为HTTPS。不要仅依据“正常”健康标记认定推理权重就绪。

启动依次显示计划运行图加载、调度器/配置初始化、开始监听。运行图阶段打印列车/停站数量和耗时；HTTP健康增加`data_load_seconds`、`agent_initialized`、`inference_load_policy=on_demand`。`agent_initialized`仅表示调度对象存在，不表示权重已加载，也不表示任何方案已获准入。原健康字段保留。

原启动日志中的“预加载LLM模型和Embedding模型”实际上只调用延迟初始化的Agent构造，未实际载入推理权重；现移除该声明。日志明确L1、通用任务和领域QA三种配置路径：本机L1为v5/checkpoint-150，领域QA为v7/checkpoint-162，通用任务为配置基座。这些是配置身份，不是本轮推理成功证明。

`KeyboardInterrupt`表示Python执行收到了中断；用户已确认当时按过Ctrl+C或停止进程，因此该traceback由主动停止触发。此前等待时间我无法验证此信息。本机2026-10-09原生复测147列/1485停站/13节点，原Pydantic转换一次0.159秒；实际app.py入口另一次启动准备3.342秒。仅是该次本机观察，不承诺每次启动耗时。

命令行在运行图加载阶段收到中断时，显示“启动已收到中断并退出；不是运行图解析异常”，退出码130；重跑命令重新启动。模块导入时仍传播KeyboardInterrupt，不吞掉中断或将部分运行图标为成功。Ctrl+C仍用于停止服务。

【未经验证；基于模型行为观测总结】首次相关请求可能包含本机权重读取、预热与推理。当前HTTP启动没有提前执行这些步骤；应以该请求日志与实际返回结果核对，不能把延长预算或健康检查成功解释为推理性能通过。当前本机配置保留既有请求预算，本轮没有修改模型参数、量化设置或权重。
