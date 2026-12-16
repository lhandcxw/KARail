# L4 摘要与程序事实的输出治理

更新：2026-11-06。范围：C51 既定的后端摘要质量与故障覆盖。当前源码与测试见[本轮证据](validation/summary_governance_20261106/summary.json)。本文描述产品代码，不调整冻结实验口径。

| 模块 | 职责 | 依赖边界 |
|---|---|---|
| `railway_agent/workflow/l4_summary_contract.py` | 检查两字段摘要的形状、长度、定量信息和声明边界；返回问题与草稿指纹 | 仅标准库；不导入模型、求解器、存储或 HTTP |
| `railway_agent/workflow/l4_summary.py` | 解析 JSON、提供状态事实，组合摘要与程序明细 | 调用契约检查及既有完整事实检查；不决定准入或提交 |
| `railway_agent/workflow/l4_grounding.py` | 时刻表／指标核对、确定性事实说明及组合结果的事实检查 | 保留领域验证接口，不接管模型调用或工作区提交 |
| `railway_agent/workflow/layer4_evaluation.py` | 组织领域验证、PolicyEngine、解释调用与拒绝回退 | 通过上述模块完成摘要治理；不增加另一套调度流程 |

新契约模块属于产品源码，来源为本项目实现；JSON 形状仍为 `l4_compact_summary_v1`。本次收紧既有“不生成定量摘要”的检查，不改任务库 DDL 或领域图契约，不批量重写历史候选。旧数字摘要夹具保留为历史记录，并明确测试其在当前规则下的回退。

2026-11-07 将 `workflow/__init__.py` 的五个公开名称改为按需导出。冷进程导入摘要契约时，加载的工作流子模块由 15 个降至 1 个。兼容测试核对了原公开名称和实现类的对象身份。见[本轮验收](validation/workflow_import_isolation_20261107/summary.json)和[变更前导入记录](validation/summary_governance_20261106/package_import.json)。

摘要检查作用于模型草稿，具体数值、时刻、车次和比较仍由程序提供。`L1`–`L4` 为阶段名称，可用于说明；该例外不允许数值、百分比或车次进入定量摘要。未通过检查时使用程序事实说明，原候选准入决定不因摘要拒绝而变化。求解失败、输入不完整、硬约束失败或指标不一致仍在解释调用前处理。

主摘要呈现总延误、最大延误、求解耗时和固定列车集合平均最大出发延误，并说明统计口径及项目准点阈值。L3 原始平均字段及其口径保留在结构化结果中，不将其与上述平均值混合展示，不改变目标函数或求解结果。

摘要校验回执保留拒绝原因；形状有效的草稿记录 `model_draft_sha256`，组合结果沿用 `draft_sha256`。两者分别关联模型草稿文本和组合后的说明文本。声明拦截是有界规则检查，不能据此证明任意自然语言语义成立；完整人工时刻表、程序验证、PolicyEngine 和独立人工确认继续承担原职责。

本轮实际检查发现并处理了两项误报：阶段名称 `L4` 被当成数量；单候选结果被要求提供多方案比较。原始失败报告分别保留于 `actual_l4/` 和 `actual_l4_final/`；后续收据另存，未覆盖原记录。多候选仍须展示全部候选，车次／时刻／数值及引用等原有检查保留。

复验使用 Windows PowerShell 与现有 `lh` 环境，从项目目录执行：

```powershell
$env:PYTHONUTF8 = '1'
& E:/Anaconda3/envs/lh/python.exe -m unittest discover -s tests/harness -p test_l4_summary.py -v
& E:/Anaconda3/envs/lh/python.exe -m scripts.validate_l4_governance_live --output docs/validation/l4_governance_manual
& E:/Anaconda3/envs/lh/python.exe -m scripts.validate_l4_live --input-state docs/validation/l4_governance_manual/actual_l3.json --output docs/validation/l4_governance_manual_model --seconds 3600
```

输出目录必须尚不存在。第一项包含明确编写的对抗摘要；第二项真实运行 FCFS、TTR 和 PolicyEngine，但输入损坏、依赖不可用及摘要故障均为显式注入；第三项记录真实本机生成。各类证据分别登记，不将故障摘要冒充实际模型输出。所有工作区、任务和检查点存放于指定证据目录，不提交用户有效运行图。
