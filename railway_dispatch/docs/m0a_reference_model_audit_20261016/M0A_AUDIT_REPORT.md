# M0-A第一轮原图兼容性与车站资源诊断报告

日期2026-10-16。总体状态：**DIAGNOSIS_COMPLETE**。候选实际运营适用性：**MODEL_ASSUMPTION_UNVERIFIED**。完成的是离线研究诊断，不是生产模型修改或实际铁路安全认证。

## 1. 专家判断与本轮边界

实算表明，原图没有已记录共同区段上的严格区间反序；25组入口间隔低于180秒，但没有低于120秒；出口间隔没有低于180秒。原图站内已有72对内部顺序变化，不能全部当作区间非法超越或原始错误。

在保持原图逐区段顺序、禁止新增站内关系、采用120/180秒研究时距时，R0时刻消融和R2有限合成资源候选均通过原图直接检查，最早TD=0。这个结果来自显式新研究合同，不是旧合同已兼容，也不是降低时距后自动获得现场认证。

旧固定宏观股道与图定组织并不一致：入口120和180两档均在高邑西出现正权环。它证明指定资源分配/顺序无解，不证明线路、原图或所有分配无解。停车资源、通过资源和咽喉进路必须分开解释。

本轮按G0—G5实施，只在本审计目录写文件；未调用优化器寻优，未修改八产品求解器、ProblemSpec、旧Validator、现有tests、原始数据、experiments、Portfolio和历史论文结果。正式性能排名继续暂停。方案中的预期计数均从输入重新计算。

## 2. 版本、输入及环境

Git HEAD：`9301b066d1c257e6fd71424c78d31cd9879d3589`。60秒审计Profile指纹为`6022571b3aa4571eda71e84c153f0311049fada22094b271f9c6d61dd445080e`；生产模型版本名为`ttr_macroscopic_constraints_20261013_v1`。离线版本`M0A_OFFLINE_REFERENCE_20261016_V1`。默认120秒生产指纹另存PRODUCTION_D0_REPLAY.json。

Python：`E:\Anaconda3\envs\lh\python.exe`；版本信息见INPUT_MANIFEST。当前工作树原有未提交修改保留，GIT_STATUS_BEFORE.z记录完整状态，不声称仓库干净。保护范围3585文件，变化0、缺失0、新增受保护文件0；动态聊天数据库、日志、缓存和本新目录按清单排除。

核心输入八项含六数据文件、公共配置及本机覆盖的哈希，见INPUT_MANIFEST.json。代码读取的当前有效约束配置也已保存，不以默认YAML推测本机覆盖一定不存在。

本轮使用项目现有147表，没有接入D:/高铁真实数据的清洗输出。前轮交接发现的G2605石家庄17:47/17:48副本差异未在此裁决；未来若更换输入，必须按新哈希重新诊断。

## 3. 真实生效的配置链

入口优先CSV+车次映射、节点优先station_alias。公共入口先compile_problem，随后求解器绑定相同ProblemSpec，时序图生成不等式，独立validate_ttr直接检查。

- headway_time或显式Profile决定ProblemSpec的departure_headway/arrival_headway，未覆盖时均180秒。
- min_departure_interval=120是旧站端辅助参数；当前公共ProblemSpec/constraint_edges/validate_ttr主链没有再叠加一个120秒站端约束，也不按股道总数直接除以3。旧辅助函数和直接调用路径另有阈值，不能混入本轮主链解释。
- station_defaults.platform_occupancy_time=300在旧validator模块被读取为常量，但当前共同平台占用使用ProblemSpec.platform_clearance，未显式提供时是0；不能把300秒误写为本次D0已施加的清空时间。
- 最小停站120是图定派生公式的标定基数，原通过保持0；运行下限采用逐车图定时长和0.9/0.85冗余公式。D0分别复现60和120基数，避免混用历史参数。

逐文件行号、命中代码和哈希见CODE_CONSTRAINT_CHAIN.csv。配置存在不代表主路径消费；本轮没有删除旧辅助代码。

## 4. 原图事实

|指标|本次实算|
|---|---|
|trains|147|
|nodes|13|
|events|1485|
|runs|1338|
|zero_dwell|1053|
|positive_dwell|432|
|departure_below180|25|
|departure_below120|0|
|arrival_below180|0|
|strict_section_inversions|0|
|section_ties|0|
|internal_station_changes|72|
|boundary_station_changes|23|


连续记录路径内部空白0；空白426对位于首尾，262前部、164后部；半空与时长异常见DATA_FACTS原始检查。此处的记录区段不是实际完整路线认证。区段无平局，因此本实例没有用ID打破物理排序；程序遇到区段平局会停止相应模型构造。

|节点|内部站内变化对数|
|---|---|
|DJK|0|
|ZBD|6|
|GBD|6|
|XSD|0|
|BDD|12|
|DZD|4|
|ZDJ|6|
|SJP|8|
|GYX|6|
|XTD|11|
|HDD|13|


66对停车—通过、6对停车—停车，后6对均在石家庄；另23对含研究路径边界。全部95对及四个到发时刻、内部覆盖标志见ORDER_CHANGE_PAIRS.csv。这里“停车/通过”仅按图定分钟差值分类。

|先到车|后到车|先到车A/D|后到车A/D|
|---|---|---|---|
|G1263|G25|19:57:00/20:16:00|20:02:00/20:04:00|
|G1263|G509|19:57:00/20:16:00|20:07:00/20:09:00|
|G1709|G81|09:57:00/10:22:00|10:07:00/10:10:00|
|G1709|G83|09:57:00/10:22:00|10:02:00/10:05:00|
|G655|G79|11:02:00/11:15:00|11:07:00/11:09:00|
|G6731|G89|07:51:00/08:10:00|08:00:00/08:02:00|


各区段最小时距、低于120/180的计数和每对时刻分别见SECTION_STATISTICS.csv、SECTION_HEADWAY_PAIRS.csv。BASELINE_CONFLICTS按实验合同逐条列违规；同一事实可触发多标签且跨配置重复，不能合并为独立物理冲突总数。未知字段统一UNKNOWN，time字段单位秒，ORDER_CHANGE_PAIRS另给可读时刻。

计数粒度特别说明：D0离线检查按指定保守队列检查所有有序车对，得到326对队列反向及相应DECLARED_ORDER_HEADWAY标签；它们不是原图按实际时间排序后的间隔统计。生产检查的189条相邻固定序标签另存PRODUCTION_D0_REPLAY.json。D0的326个声明出口时距标签与事实统计“出口不足180为0”不矛盾；相反队列产生负差值也触发该声明约束。原图实际间隔事实始终以独立时刻排序的25/0为准，不把各检查粒度混算。

## 5. R0—R3站内资源分析

R0不建站内占用，只是消融。R1沿用固定宏观分配，额外区分“既定队列间隔不满足”和“按实际到达排序的占用冲突”，两者不能混称。生产Validator原图占用标签2次；其余队列违反不代表现场同时占用。

|节点|内部停车并发下界|R2停车池|R2通过点池|合成池数量之和|
|---|---|---|---|---|
|BJX|0|0|1|1|
|DJK|0|0|0|0|
|ZBD|1|1|1|2|
|GBD|1|1|1|2|
|XSD|0|1|1|2|
|BDD|2|2|1|3|
|DZD|1|1|1|2|
|ZDJ|1|1|1|2|
|SJP|2|2|1|3|
|GYX|1|1|1|2|
|XTD|1|1|1|2|
|HDD|1|1|1|2|
|AYD|0|1|1|2|


停车并发按半开[a,d)计算，给出峰值时刻和列车证人；BDD和SJP为2。R2对停车区间最优着色、通过另池；通过c=0只为点事件代理，1个具名资源不是“通过无需占用”的证明。资源名字全部SYNTHETIC，未写回真实股道字段。合计值只在分离池假设下成立，不能称为全站最小现场股道数。

R3对[a,d+c)着色，c为0/60/120/180/300秒；通过为[a,a+c)。只覆盖后端清空代理，不含进路建立、接近、联锁与完整释放。每档既计算保持R2分配的冲突，也给出重构原图所需有限资源数。RESOURCE_DIAGNOSIS有65个R2/R3站点档位及R0/R1补充行；SYNTHETIC_RESOURCE_CERTIFICATES含所有区间与分配。

每次按候选重新着色会改变资源合同，因此本参考候选固定其基准分配。新增重叠在有限池内会被拒绝；重构分配只是独立敏感性分析。端点边界之外的停留未观测，不计为已建模存车容量。

## 6. D0—D5参数矩阵

主对照到达、发车均不得早于原图，是额外显式研究协议；D4_ALLOW_EARLY_INTERNAL单独放松内部到达并锚定记录边界。所有候选停车下限为原图时长，D0使用产品派生下限。这里“不提前到达”没有冒充“不提前发车”的必然推论。

|情形|入/出秒|运行下限|资源/c|原图违规标签数|最早TD秒|状态|
|---|---|---|---|---|---|---|
|D0_AUDIT60|180/180|PRODUCT_DERIVED|R1/0|1062|287651|FEASIBLE_FIXED_REFERENCE|
|D0_DEFAULT120|180/180|PRODUCT_DERIVED|R1/0|1062|295766|FEASIBLE_FIXED_REFERENCE|
|D1|180/180|PLAN|R0/0|25|10020|FEASIBLE_FIXED_REFERENCE|
|D2|120/180|PLAN|R0/0|0|0|FEASIBLE_FIXED_REFERENCE|
|D3|120/180|PLAN|R2/0|0|0|FEASIBLE_FIXED_REFERENCE|
|D4|120/180|OBSERVED_SEGMENT_MINIMUM|R2/0|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c0_FIXED_R2|120/180|OBSERVED_SEGMENT_MINIMUM|R3/0|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c0_RECONSTRUCTED|120/180|OBSERVED_SEGMENT_MINIMUM|R3/0|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c60_FIXED_R2|120/180|OBSERVED_SEGMENT_MINIMUM|R3/60|2|60|FEASIBLE_FIXED_REFERENCE|
|D5_c60_RECONSTRUCTED|120/180|OBSERVED_SEGMENT_MINIMUM|R3/60|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c120_FIXED_R2|120/180|OBSERVED_SEGMENT_MINIMUM|R3/120|28|1560|FEASIBLE_FIXED_REFERENCE|
|D5_c120_RECONSTRUCTED|120/180|OBSERVED_SEGMENT_MINIMUM|R3/120|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c180_FIXED_R2|120/180|OBSERVED_SEGMENT_MINIMUM|R3/180|72|12300|FEASIBLE_FIXED_REFERENCE|
|D5_c180_RECONSTRUCTED|120/180|OBSERVED_SEGMENT_MINIMUM|R3/180|0|0|FEASIBLE_FIXED_REFERENCE|
|D5_c300_FIXED_R2|120/180|OBSERVED_SEGMENT_MINIMUM|R3/300|390|588120|FEASIBLE_FIXED_REFERENCE|
|D5_c300_RECONSTRUCTED|120/180|OBSERVED_SEGMENT_MINIMUM|R3/300|0|0|FEASIBLE_FIXED_REFERENCE|
|R1_PLAN_h180|180/180|PLAN|R1/0|29|NOT_APPLICABLE|INFEASIBLE_GIVEN_DECLARED_ORDER|
|R1_PLAN_h120|120/180|PLAN|R1/0|4|NOT_APPLICABLE|INFEASIBLE_GIVEN_DECLARED_ORDER|
|D4_ALLOW_EARLY_INTERNAL|120/180|OBSERVED_SEGMENT_MINIMUM|R2/0|0|0|FEASIBLE_FIXED_REFERENCE|


D1→D2只改变入口180→120秒，其他条件相同，因此该对照可用于解释这项参数对本合同的影响。D0→D1同时改变队列、下限、站内政策和资源，不能把差值作为某个因素的唯一因果贡献。

D3、D4原图直接检查通过与TD=0同时报告，避免只因目标相对自身为0就宣布可行。D4采用经验下限但原图本身无扰动，TD=0不证明压缩策略的效果。R2的0秒通过代理和未知进路意味着它仍非可运营模型。

固定R2共25个具名代理资源、c=0/60/120/180/300时，TD分别0/60/1560/12300/588120秒。若逐档重新分配资源，对应重构组均TD=0，总资源数依次25/25/25/28/39。60和120秒档只改变分配即可重新解释原图，不能把所有变化都归因于扩容；180和300秒档还改变资源数。这只是有限代理容量能解释参考图，不能据此推荐扩大现场容量或声称泛化。

当前产品D0运行下限低于分钟CSV经验值的项完整列入RUNTIME_LOWER_BOUND_COMPARISON.csv；D0用于复现旧合同，不将低于经验参考误写为原图违反技术下限。经验最小与CSV12项本次逐段核对相同，但技术适用性仍UNVERIFIED。

## 7. 固定分配的无解证书

R1_PLAN_h180，正权分量1，3个事件、5条内部边；代表环权重180秒。

|起事件|终事件|下限秒|约束族|资源|
|---|---|---|---|---|
|['G87', 'GYX', 1]|['G2625', 'GYX', 1]|180|SECTION_DEPARTURE|GYX->XTD:FORWARD|
|['G2625', 'GYX', 1]|['G87', 'GYX', 0]|0|SYNTHETIC_RESOURCE_CLEARANCE|GYX:MACRO_PLATFORM:1|
|['G87', 'GYX', 0]|['G87', 'GYX', 1]|0|DWELL|GYX|


R1_PLAN_h120，正权分量1，3个事件、5条内部边；代表环权重120秒。

|起事件|终事件|下限秒|约束族|资源|
|---|---|---|---|---|
|['G87', 'GYX', 1]|['G2625', 'GYX', 1]|120|SECTION_DEPARTURE|GYX->XTD:FORWARD|
|['G2625', 'GYX', 1]|['G87', 'GYX', 0]|0|SYNTHETIC_RESOURCE_CLEARANCE|GYX:MACRO_PLATFORM:1|
|['G87', 'GYX', 0]|['G87', 'GYX', 1]|0|DWELL|GYX|


例：G87在GYX为通过事件，G2625在同站停车；原图出站顺序要求G87在G2625之前，但旧合成平台把G2625的离开置于G87到达之前。通过a=d再加正发车时距，沿环求和产生矛盾。这个矛盾由指定合成分配与队列组合产生，不能据此宣布原图现场非法。

ALL_POSITIVE_COMPONENTS保留全部正权强连通分量的所有内部边，每分量给一条完整正权环；R1_CYCLE_EDGES逐边列出资源和来源，不枚举指数规模的同义循环。证明范围明确为SPECIFIED_FIXED_ORDER_AND_RESOURCE_ASSIGNMENT。

## 8. 分钟精度敏感性

本次图定值为分钟文本，实际取整方式未知。条件分析：若每事件按最近分钟四舍五入，单次误差约±30秒，两个事件之差可能偏移约±60秒；若按分钟截断，差值也可能偏移近±60秒。这里是给定编码假设下的误差范围，未证明原表采用其中一种。

因此，记录差120秒不认证实际时距≥120，记录差180秒也不认证实际≥180；D=A不能证明实际停站严格为0。首轮保留原记录，不随机抖动制造“真实秒级”样本。参数选择须另有技术来源。

## 9. 文献与第一篇论文核验

LITERATURE_EVIDENCE.md给出3篇指定文献的页/节/式号与访问边界。Zhan2015和郑等2023已取得全文；Gao出版摘要及Crossref可核验，全文式号/数值NOT_AVAILABLE。未将某文献的时距或资源规模认证为本走廊技术参数。

已发现D:/投稿最终材料/main_tii.pdf（10页）及TII/sections/en/TeX；这纠正了先前仅在项目目录“未找到论文”的范围限制。未确认它是研究负责人最终版本，不修改论文。

候选论文sec3_methodology.tex明确TD为全事件正发车偏差，L4约束集合以g_m抽象描述并列举时序、停站、不可提前、时距和运行时分；不能凭抽象集合符号推定已显式完整建模资源/越行。sec4_experiments.tex的WCD为每车累计偏差的最大值，不是本报告最大节点延误。文稿还陈述调用进程隔离和硬期限，本轮不核验其历史服务器执行链，更不以本轮离线脚本推翻或认证历史预算实测。路径/哈希与原文摘录定位见MANUSCRIPT_CLAIMS.md及literature/manuscript_sources.json。

## 10. 测试、复现与验收

新增审计测试18项，结果全部通过。包含F1—F4、全量资源证书、行序与重命名、平局拒绝、有限资源过载、指纹、非有限时刻、到达政策及D0生产闭包逐事件比对。Solver和Validator未共用图生成逻辑来充当独立证明；离线检查器只直接计算不等式。

|验收门|状态|依据|
|---|---|---|
|A1|PASS|输入重新解析、无内部空白；DATA_FACTS.json|
|A2|PASS|逐对/逐区段明细，66/6和23边界分类|
|A3|PASS|显式参数、资源和到达政策；保护哈希检查|
|A4|PASS|原图直接检查与传播TD分列；资源模型分离；不代表现场模型通过|
|A5|PASS|合成分配区间不重叠证书及最少性受测；实际资源仍UNVERIFIED|
|A6|PASS|F1—F4按预期；拒绝区间反序和新增站内关系|
|A7|PASS|统一入口、命令、退出码、完整时刻、日志和哈希保留|
|A8|PASS|原产品、旧测试、experiments、Portfolio和原始数据未变|
|A9|PASS|数值/容量/越行仅为经验或合成假设；未认证现场安全|


完整命令、退出码与耗时见RUN_EXECUTION.json；无解采用确证环状态，迭代上限采用LIMIT_REACHED_NOT_PROVEN；均不冒充超时或全局无解。

独立输出目录复跑：PASS；比较19个情形的硬合同指纹、直接违规、可行状态和目标，差异0项；输入哈希相同=True。耗时为实测，未要求两轮相同。见REPLAY_COMPARISON.json。

## 11. G5研究决定建议与停止点

【建议】接受“原图区间顺序无反转、原有站内关系需要区别处理”这一诊断；将D3作为**有边界的数值参考草案**，先确认停车/通过分池、清空及边界语义，再讨论生产接线。运行时长先采用原图时长，经验最小仅保留独立可选对照。

需要研究负责人确认四项：①120/180是否仅作为研究参数；②通过资源是否分池及清空候选/证据；③路径边界的资源语义；④是否允许内部早到和是否采用经验运行下限。在数据不足时维持MODEL_ASSUMPTION_UNVERIFIED，不把R2/c=0批准为运营模型。

本轮不改变原图、不恢复算法排名、不做M0-B新增换序、TSR/临停/封锁/取消或双向扩展、不重算Portfolio或历史论文结果。下一轮拟改文件、数学合同和八入口回归建议见PROPOSED_M0A_MODELSPEC.md；停在G5，生产代码修改须另轮研究方案。
