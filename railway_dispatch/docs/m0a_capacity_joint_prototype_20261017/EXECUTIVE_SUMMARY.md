# 第四阶段：容量合同与最小联合生成原型

日期2026-10-17。本轮完成范围受控的离线合同、F/C/J统一入口及独立Validator；最终审查状态见DECISION.md。生产迁移和八算法适配均未执行。

## 核心结论与研究取舍

候选合同把工作簿观测、经实体匹配可填写的名义数、研究K和未知方向/兼容性分开。北京西、石家庄因实体粒度未确认，source_nominal_track_count=null，另存原单元格7/11；安阳东、杜家坎无数字来源同样为null。保定东的名义来源数为6，但研究K仍不是实际方向容量。

【研究设定】每窗4列车，总预算完整对照取2/3/4，分别代表压力、中间、四事件数学参照；分池统一为(K−1,1)，与单池保持同一总预算。该方案在本轮结果前保存，未从原图最小峰值推导“真实上限”，未按TD挑选默认合同。全部候选仍待研究负责人批准。

本轮只有两个原注册窗口，未扩展全147车或随机颜色矩阵。共96个情形、24个候选合同，穷举856个无标签分区；J可行88个，8个在声明局部合同内无解。64个主基准情形全部可行；其中32个S0直接验证原图且TD=0。J上下界相等仅指这些局部研究合同。

## 相同总预算3的扰动对照

|窗口|c秒|运行下限|池语义|总研究K|F局部TD秒|J局部TD秒|状态数|
|---|---|---|---|---|---|---|---|
|BDD|60|RUN_PLAN|POOL_TOTAL|3|2280|1620|14|
|BDD|60|RUN_PLAN|POOL_SPLIT|3|2280|1620|4|
|BDD|60|RUN_EMPIRICAL|POOL_TOTAL|3|1620|960|14|
|BDD|60|RUN_EMPIRICAL|POOL_SPLIT|3|1620|960|4|
|BDD|120|RUN_PLAN|POOL_TOTAL|3|2640|1620|14|
|BDD|120|RUN_PLAN|POOL_SPLIT|3|2640|1620|4|
|BDD|120|RUN_EMPIRICAL|POOL_TOTAL|3|1980|960|14|
|BDD|120|RUN_EMPIRICAL|POOL_SPLIT|3|1980|960|4|
|SJP|60|RUN_PLAN|POOL_TOTAL|3|2460|2460|14|
|SJP|60|RUN_PLAN|POOL_SPLIT|3|2460|2460|8|
|SJP|60|RUN_EMPIRICAL|POOL_TOTAL|3|1740|1740|14|
|SJP|60|RUN_EMPIRICAL|POOL_SPLIT|3|1740|1740|8|
|SJP|120|RUN_PLAN|POOL_TOTAL|3|2460|2460|14|
|SJP|120|RUN_PLAN|POOL_SPLIT|3|2460|2460|8|
|SJP|120|RUN_EMPIRICAL|POOL_TOTAL|3|1740|1740|14|
|SJP|120|RUN_EMPIRICAL|POOL_SPLIT|3|1740|1740|8|

F固定第三轮指派与队列；16份源时刻表、TD及源模型指纹逐一复现。POOL_TOTAL仍保留F的原资源身份，不把合并固定资源伪装成“只调时”。C只检查给定F/J时刻表并出具分配证书，没有生成更低TD。不能容纳原固定标签的压力预算标FIXED_ASSIGNMENT_OUTSIDE_CONTRACT，不参与F−J的TD差值；这不是整个TTR无解。

## 总预算2压力情形

|窗口|池语义|J状态|情形数|
|---|---|---|---|
|BDD|POOL_SPLIT|EXACT_LOCAL_ENUMERATION|8|
|BDD|POOL_TOTAL|EXACT_LOCAL_ENUMERATION|8|
|SJP|POOL_SPLIT|INFEASIBLE_WITHIN_LOCAL_RESEARCH_CONTRACT|8|
|SJP|POOL_TOTAL|EXACT_LOCAL_ENUMERATION|8|

相同总数的单池与分池并非相同可行域：单池允许本研究假设下的停车/通过共享；分池保留一个通过资源，SJP窗口即使没有通过事件，也不能将它暗中借给停车。两种假设的区别不由Excel总数决定。结果不能说明现场应采用其中一种。

## 验证、清理和后续边界

20项永久测试通过，无失败/错误/跳过。每个J可行结果及C证书都通过新独立Validator；无解分区的完整正权环也由独立直接事实检查。状态数另以Stirling递推核对，不用生成器迭代器自证“穷举完整”。独立复跑结果见REPLAY_COMPARISON.json。

保护3844个文件及原始工作簿无变化。本轮清理2个临时Fixture文件，scratch已移除；永久test_prototype.py、原始日志、时刻表和证书保留，前三轮和experiments未删除或修改。没有安装依赖或使用随机过程。

【研究判断】接口已能在小窗口闭合，无需继续增加站场模型层级。下一步是人工审查具体研究容量与池语义；只有批准后才讨论逐个适配既有ProblemSpec及求解器，不另建并行公共模型框架。实际方向可用数、进路兼容及占用技术口径仍UNKNOWN；没有现场可执行性结论。

指标口径补充：TD是该窗口12个记录事件的正发车偏差累加。per_train_terminal_departure_delay_seconds仅指窗口末记录节点，不是真实列车终到；最大节点延误也不等于论文按每车累计偏差定义的WCD。CSV空值对应候选JSON中的null，不能自动补为0、1或项目总股道数。
