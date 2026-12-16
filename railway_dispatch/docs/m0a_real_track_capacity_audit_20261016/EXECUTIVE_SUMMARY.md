# 第三轮建模澄清摘要

2026-10-17。实施完成：DIAGNOSIS_COMPLETE；生产迁移：BLOCKED_FOR_PRODUCTION_MIGRATION。

**核心结论**：现阶段应把“任意固定颜色”和“有限容量”分开。C只检查给定时刻表，不优化TD；J证明条件性小窗口中可以把资源分配作为变量。无需为澄清这一点引入全站场进路模型或扩建八求解器框架。

1. 已读取原始《北京局约束数据.xlsx》：北京局!B13:D23的11站数值与两个项目JSON相同。杜家坎0与安阳东4没有该表的数值来源；石家庄同名站在不同线路表为11和10，实体/方向口径未知。文件元数据日期不是容量有效日期。
2. 原运行链读取station_alias.json，回退stations.json；track_count参与固定宏观股道轮转分配及容量/占用检查。没有在这条运行链发现自动读取Excel，JSON相等不能证明自动转换历史。
3. 复算事前A01/A02/A03共72个F情形，全部时刻和TD与第二轮一致。对应F→C检查全部可分配；另24个R0时刻表容量检查结果为{'CAPACITY_FEASIBLE': 18, 'CAPACITY_INFEASIBLE': 6}。这些均使用第二轮有限分池研究预算，未把Excel数值直接当方向可用容量。
4. 完成16个真实记录抽取窗口对照，其中4个J的局部TD低于F；另2个合成小例由资源分区枚举和独立整数时刻枚举一致验证。窗口结果不能外推为147车次全局收益或真实股道可行性。
5. 19项永久测试通过；3767个受保护文件及外部工作簿未变。完整复跑状态以REPLAY_COMPARISON.json为准。生产源码、旧数据和前两轮结果未修改。

【研究建议】后续模型收敛为“到发事件时刻+原图区段顺序+明确的有限研究容量”；固定股道标签只作为某个构造解的证书。先明确K的研究口径，再讨论统一验证与生成可行时刻表，不继续围绕随机颜色做大规模筛选。

主要依据：[DIAGNOSIS_REPORT.md](DIAGNOSIS_REPORT.md)、[MODEL_CONTRACT_COMPARISON.md](MODEL_CONTRACT_COMPARISON.md)、[PROPOSED_M0A_RESOURCE_CONTRACT_v2.md](PROPOSED_M0A_RESOURCE_CONTRACT_v2.md)。

结果复核补充：上述6次不通过均为停车峰值2超过试验K_stop=1；该1是原图最小合成池预算，不是已核定真实容量。原图最小资源需求不能自动用作扰动后的容量上限。详见DIAGNOSIS_REPORT第7节；未据此反向改参数。
