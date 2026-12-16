# 确定发现 TIM-001

级别：P2（本轮分级：候选事务状态完整性；未观察到非法方案作为success发布）。影响MDF/ILS/ALNS/GA/PSO共享BaseSolver.try_reorder；不是五个独立缺陷。

- 来源：solver/base.py:763—809，try_reorder已修改共享离开资源及下游队列，异常分支仅处理RuntimeStop与ProblemError。普通validator RuntimeError绕过恢复。
- 明确合同：方法docstring含rebuild/validate/rollback，本任务J08要求异常路径按事务边界恢复；压缩和传播组合后不应留下半更新队列。
- 合法输入：四站、S1显式许可、不同宏观平台。初始候选及floor由真实initializer建立；产品validator与独立checker在故障注入前均valid。
- 触发：测试mock仅使validator在重建结果提交前抛RuntimeError，未修改任何生产源文件。异常被原样抛出，但候选S1→S2、S2→S3队列A/B变B/A，时刻仍为旧A/B，独立检查拒绝（声明/时距/站内关系不一致）。
- 复现：生产C001/C002各五算法同现象，R001两次最小重复；隔离未打补丁R002两次同现象。证据reproduction_production/minimal_rollback.json、joint_production/test_J08V_*_validator_exception.json（实际文件名含序号，见TEST_RESULTS）。
- 目标值：未提交候选没有新目标；保存的内部状态/时刻及重算目标见反例。不能把异常后陈旧native metadata/最好候选当成该变更队列的有效评价。
- 暴露边界：公开入口J08P对最终validator异常返回失败，未观察到非法success。缺陷确认的是原生候选事务，而非原生启发式平时会自行产生非法时刻表或已经绕过公开门。
- 仅隔离最小补丁已红—绿，生产未改。PATCH_VALIDATION.md和isolated_patch.diff供审阅。

## 其他已验证差异，未判为硬约束缺陷

1. 仅profile设置比例0时，spec下限=图定时长，但五算法step属性仍为构造/环境默认0.8/0.85。最终硬下限仍遵守；同时通过受支持算法配置与profile置0的T4/T4OP不缩短图定时长。比例参数的硬可行域含义与局部算子步长不能混同；见PROFILE_STEP_PROBE.json。
2. 显式停站下限100秒、合法候选停站240秒时，共享算子的额外理论停止条件300秒导致返回False。它没有枚举全部合同可行时刻，MIP完整变量域与启发式可达集合不同；不是低于下限或最优性违约。见EXPLICIT_MINIMUM_SUBSPACE.json。
3. max_allowed_compress（base.py:464）与max_allowed（:541）计算后未使用，实际compress受current-spec.minimum等限制。合法正向与零比例对照未显示硬约束违反；未以未使用变量直接推断算子错误，也未擅自清理代码。
4. raw压缩函数就地改候选，内部不自动propagate/validate，也无明确独立事务承诺；测试真实调用后再传播并校验。不能从共享函数存在推断各原生路径已选中有效改善；本轮分别保存原生调用和时长变化。

## 阻塞、未运行和边界

新194个测试无环境阻塞或测试设计阻塞，3个UNSUPPORTED为FCFS/MIP/Hierarchy的P_ORDER。前序28环境阻塞/3失败/1未执行只按历史报告引用，未在本轮重跑或改标通过。未安装pytest/openpyxl或其他依赖，未启动历史benchmark main。

测试为有限合成样本及明确故障注入，非全输入证明、非真实物理进路/闭塞/越行认证。原始运行图与编译队列差异未在本任务修改或处理；旧回归中的现有只读映射断言保持。

辅助证据限制：首轮同测试内重复emit标签可能覆盖本轮早期不同中断/零比例分支文件；随后改为序号输出并在新目录完整重跑，原红灯日志/反例均保留。早期PowerShell检索语法错误未执行检索，不是产品故障。初次规则读取/预检查启动命令精确起止未预捕获，后续日志不补造时间。
