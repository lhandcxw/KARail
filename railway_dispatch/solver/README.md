# 项目时刻表求解器

公开入口为 `scheduler_comparison.scheduler_interface.BaseScheduler.solve`。八个适配器共享输入校验、完整输出检查、实际时刻指标计算和结构化失败结果；原始 `solver/` 类供内部算子使用。

```python
from models.data_loader import get_trains_pydantic, get_stations_pydantic
from models.data_models import DelayInjection
from scheduler_comparison.scheduler_interface import SchedulerRegistry

scheduler = SchedulerRegistry.create("mip", get_trains_pydantic(), get_stations_pydantic())
request = DelayInjection.create_sudden_failure("example", "G1563", 900, "SJP")
result = scheduler.solve(request, "min_avg_delay", {"backend": "highs", "optimality_gap": 0})
print(result.success, result.message, result.metadata)
```

以上代码从 `railway_dispatch/` 工作目录执行。支持本机已验收的 Windows / Python 环境。输入可为 `DelayInjection` 或其 `model_dump()` 字典；列车、车站同样接受模型或字典。时间使用整数秒及扩展服务日时刻，例如 `24:05:00`；原始跨午夜数据须先明确日期并转换，接口不猜测日期。

## 统一接口与扩展

`solve(delay_injection, objective="min_total_delay", solver_config=None) -> SchedulerResult`

`SchedulerResult` 包含 `success`、`scheduler_name`、`scheduler_type`、`optimized_schedule`、`metrics`、`message`、`metadata`。输出时刻表为 `{train_id: [站点记录]}`，记录含实际及原始到发时刻和 `delay_seconds`。内部算子格式 `{(train_id, station_code): [arrival_seconds, departure_seconds]}` 不作为外部结果格式。

新适配器继承 `BaseScheduler`，实现 `_solve`、`scheduler_type`，并用 `solver_options` 声明算法参数。扩展类型可返回新的小写字符串标识，由 `SchedulerIdentifier` 规范化并保留 `.value` 访问，不必修改内置枚举。使用 `SchedulerRegistry.register(name, adapter_class)` 注册；替换已注册项需显式 `replace=True`。基类不按算法名称分派。请求配置通过新适配器执行，避免同一实例配置跨请求残留；同一实例调用串行化。

共同参数为 `headway_time`、`min_stop_time`；各算法额外参数通过 `supported_options` 获取。未知请求参数返回失败，不静默忽略。MIP 支持 `backend`、`time_limit`、`optimality_gap`、`warm_start_schedule`；迭代搜索的迭代次数、种群大小和随机种子以实际声明为准。CBC 的热启动通过 PuLP 转交；HiGHS 路径不声称已经应用热启动。具体安装版本行为须以运行记录核对。

## 目标与统计

令 `delta[i,s]` 为列车 i 在站点 s 的实际发车相对原计划的非负延误。

| 名称 | 定义 |
| --- | --- |
| `min_total_delay` | 所有输入列车、所有节点的发车延误之和 |
| `min_max_delay` | 所有节点的最大相对发车延误 |
| `min_avg_delay` | 固定输入列车集合各自最大延误的平均值，含零延误列车 |
| `fixed_population_avg_max_delay_seconds` | 新平均目标的公开统计字段 |
| `avg_delay_seconds`（公开 metrics） | 历史累计节点延误 / 受影响列车数；保留兼容，不用于新平均目标 |

原始 `BaseSolver.delay_statistics.avg_delay_seconds` 是受影响列车最大延误均值；`rules.validator` 的历史均值为正延误节点均值。三个旧字段不互换。公开接口重算实际时刻，使用 `metrics` 和新平均字段。对比优选先比较请求目标的未舍入值，综合得分仅作并列时的次级指标。

## 已实现算法

| 注册名 | 实现范围 |
| --- | --- |
| `fcfs` | 注入后的就绪发车时刻排序，保持原停站及区间时长，差分约束传播基线 |
| `mip` | 固定图定发车顺序的整数时刻优化；HiGHS / CBC；等式定义节点延误，无二进制换序、进路选择或真实股道分配 |
| `max-delay-first` | 按请求目标选择延误列车，执行冗余压缩与传播，返回搜索中的最佳方案 |
| `hierarchical` | FCFS 基线 + 窗口 MIP + 完整合并方案约束检查 + 质量门控；门控关闭也需通过可行性检查 |
| `ils` | 局部搜索、扰动和 Metropolis 接受；搜索当前状态与历史最佳分开保存 |
| `alns` | 竞争破坏/修复算子、自适应权重和 Metropolis 接受；项目调度编码，不等同于原论文完整复现 |
| `ga` | 连续优先级基因、BLX-alpha 交叉、高斯变异、锦标赛及精英保留；不是排列编码或 PMX |
| `pso` | 连续优先级、惯性权重及个体/全局最佳更新，位置/速度边界裁剪 |

GA/PSO 的编码列车最多 30 列，候选站点选择亦有限；保留可行基线，不能声称搜索全部调度组合。启发式无全局最优性证书。分层裁剪最优不代表完整网络最优。

## 约束契约与边界

`solver/contract.py` 为项目仿真界限单源。约束包括：原计划时刻及注入下限、每车原计划派生的停站/区间压缩下限、停车列车发车间隔及基于股道数的发车时间代理。重复同点注入取相对原图的最大下限，不累加；区间注入作用于实际相邻下游站。

该模型没有闭塞占用时间、进路冲突矩阵、实际站台占用、列车动力学和 CTCS 联锁输入。因此结果只说明项目时刻表代理约束可行，不能作为实际线路运行安全或部署准入证明。原图运行时间比例不是已认证的物理最小运行时间。限速/封锁场景当前转为节点延误下限，没有物理限速速度及封锁时窗/资源占用约束。

`metadata` 记录 `objective`、`objective_value_seconds`、`population_train_ids`、`validation_passed`、`solver_contract_version`、`status`、`optimality_proven`。MIP 另记录后端状态、请求 gap；HiGHS 记录实际 gap 和界限。最优性范围为固定顺序整数模型。冻结 Portfolio 排名须按当前约束重新测量验收；未验收时返回 `solver_contract_requalification_required`，实际求解路径仍可使用，不修改冻结数据。

本轮证据与数学审查见 `datasets/task_solver_correctness_20261008/`。旧 README 的耗时、Oracle 排名及性能百分比不作为新约束下的测量结果。

## 一手资料

- [Törnquist & Persson, 2007, Transportation Research Part B](https://www.sciencedirect.com/science/article/abs/pii/S0191261506000749)：已核对出版社摘要；没有依据声称当前项目复现了全文模型。
- [Corman 等，2011，区域协调期刊论文](https://repository.tudelft.nl/record/uuid%3A93615a93-f777-4180-aeeb-2d862bfefd8e)：区域裁剪还须考虑边界协调。
- [Ropke & Pisinger, 2006, Transportation Science](https://orbit.dtu.dk/en/publications/an-adaptive-large-neighborhood-search-heuristic-for-the-pickup-an/)：ALNS 原始作者机构记录。
- [PuLP 热启动官方指南](https://coin-or.github.io/pulp/guides/how_to_mip_start.html)：安装版本的具体适配器行为仍须独立核对。
