# 原图可行性与无扰动TD诊断

日期：2026-10-13。产品提交：`ff0d9d32fb92989e7909698ec50b55715a842b56`。模型版本：`ttr_macroscopic_constraints_20261013_v1`。

原图在当前宏观合同下INVALID；不是确认原始线路运行不安全。当前资源/路径/许可假设与“原图本来可行、TD仅反映新增扰动”的评价口径不兼容。用户选择保留诊断并暂停正式性能排名，不覆盖原图或另建可行基准。

| 参数Profile | 追踪秒 | 停站标定基数秒 | 共同下限最早TD秒 | 保留原时长TD秒 |
| --- | --- | --- | --- | --- |
| 上轮审计显式参数 | 180 | 60 | 287651 | 381540 |
| 实际默认配置 | 180 | 120 | 295766 | 381540 |


TD是1485个输入节点的累计发车延误，不是某列车持续晚点这些秒数。共同下限最早时刻参照在两参数Profile中的最大节点延误均为3120秒。

| 原图检查标签 | 次数 |
| --- | --- |
| DEPARTURE_HEADWAY | 25 |
| DECLARED_ORDER_MISMATCH | 189 |
| FIXED_ORDER_CHANGED | 189 |
| STATION_OVERTAKE_NOT_PERMITTED | 72 |
| PLATFORM_OCCUPANCY | 2 |


DECLARED_ORDER_MISMATCH和FIXED_ORDER_CHANGED各189次存在检查重叠，不能相加称为378个独立物理冲突。原图对当前图定派生运行/停站下限没有RUNNING_TIME/DWELL_TIME违规；零扰动非零TD不是凭空施加了运行延长注入，而是当前排序、间隔及资源规则传播产生的模型调整。

95对站内到达/离开相对顺序变化中，72对涉及共同前后区间，23对含建模路径边界；不同站点计数：{'XSD': 2, 'BDD': 12, 'DZD': 4, 'ZDJ': 6, 'SJP': 24, 'GYX': 6, 'XTD': 11, 'HDD': 14, 'AYD': 4, 'ZBD': 6, 'GBD': 6}。固定宏观股道来自稳定到达序取模，不是实际轨道分配。两个原图宏观占用违规不代表现场两个轨道冲突。

| 排序政策（诊断用） | 端点间隔秒 | 股道抽象 | 时长政策 | TD秒 | 状态 |
| --- | --- | --- | --- | --- | --- |
| conservative_canonical_queues | 180 | 固定 | 共同下限 | 287651 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 180 | 固定 | 原图时长 | 381540 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 180 | 无限独立合成股道 | 共同下限 | 287651 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 180 | 无限独立合成股道 | 原图时长 | 381540 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 0 | 固定 | 共同下限 | 194991 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 0 | 固定 | 原图时长 | 228240 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 0 | 无限独立合成股道 | 共同下限 | 194991 | VALID_MACRO_MODEL |
| conservative_canonical_queues | 0 | 无限独立合成股道 | 原图时长 | 228240 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 180 | 固定 | 共同下限 | 236573 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 180 | 固定 | 原图时长 | 303900 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 180 | 无限独立合成股道 | 共同下限 | 236573 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 180 | 无限独立合成股道 | 原图时长 | 303900 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 0 | 固定 | 共同下限 | 164769 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 0 | 固定 | 原图时长 | 183720 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 0 | 无限独立合成股道 | 共同下限 | 164769 | VALID_MACRO_MODEL |
| boundary_insertions_preserve_transit_order | 0 | 无限独立合成股道 | 原图时长 | 183720 | VALID_MACRO_MODEL |
| planned_segment_queues | 180 | 固定 | 共同下限 | 指定排序正权环 | PROVEN_INFEASIBLE_SPECIFIED_ORDER_ONLY |
| planned_segment_queues | 180 | 固定 | 原图时长 | 指定排序正权环 | PROVEN_INFEASIBLE_SPECIFIED_ORDER_ONLY |
| planned_segment_queues | 180 | 无限独立合成股道 | 共同下限 | 1676 | VALID_MACRO_MODEL |
| planned_segment_queues | 180 | 无限独立合成股道 | 原图时长 | 10020 | VALID_MACRO_MODEL |
| planned_segment_queues | 0 | 固定 | 共同下限 | 362 | VALID_MACRO_MODEL |
| planned_segment_queues | 0 | 固定 | 原图时长 | 660 | VALID_MACRO_MODEL |
| planned_segment_queues | 0 | 无限独立合成股道 | 共同下限 | 0 | VALID_MACRO_MODEL |
| planned_segment_queues | 0 | 无限独立合成股道 | 原图时长 | 0 | VALID_MACRO_MODEL |


24个对照只用于定位敏感性，非正式Solver比较实例。固定当前保守队列时移除固定股道不改变TD，说明这些占用约束在该队列下被其他时序要求覆盖；不能推论股道数据永远不重要。改用图定区段队列并保留构造股道/180秒间隔时存在指定排序正权环；移除固定股道限制后的TD为1676或10020秒。0秒间隔和无限独立股道仅为诊断放松，不是合法运营参数。

路径边界按发车优先插入但仍保持共同中途列车顺序时，180秒间隔下共同下限TD236573、保留原时长TD303900。该对照显示默认边界排序含额外保守性；本轮未修改默认队列构造。不同因素有交互，不能把上述差值相加作为唯一因果分解。

运行CSV单位按字段为分钟并显式乘60。按当前拓扑行序比较，0个计划区段短于CSV值；CSV没有区段ID/车型/轨道及认证来源，仍不能认证物理适用性。共同下限可能短于CSV，完整逐区段比较见原始JSON。配置注释已更正：0.85/0.8表示恢复可压缩冗余比例，而不是原时长乘数。例如600秒区间的当前研究下限为549秒，120秒停车在60秒标定基数下为72秒。

原图事件、95对完整列车/站点/时刻明细、各对照时刻、正权环证书和运行参数范围保存在 [original_plan_diagnosis.json.gz](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/evidence/committed_replay/results/original_plan_diagnosis.json.gz)。本机另保留未压缩JSON；不猜测实际越行许可或真实路径。
