# 第三轮诊断报告：把建模问题收敛到容量语义

2026-10-17。实施状态DIAGNOSIS_COMPLETE；迁移状态BLOCKED_FOR_PRODUCTION_MIGRATION。数值是离线研究计算，非运营认证。

## 1. 来源核验已经解决什么

原件路径D:/高铁真实数据/北京局约束数据.xlsx；哈希、全部非空单元格、批注、合并范围及工作簿元数据见WORKBOOK_CELL_EVIDENCE.json。京广记录为合并线路标签A13:A23、站名B13:B23、股道数D13:D23，共11站，两个项目JSON均与其相同。安阳东仅见F27名称；该行D27属于武清站，不能横向误配为安阳东4。杜家坎名称F5同样不提供数值容量；项目0是线路所设置。

京广石家庄D20=11，石济·济青表同名石家庄D55=10，旁列F19另写石家庄高速场；北京西B13写北京西站而F3写北京西高速场。此处只能确认表内记录和名称粒度差异，不能认定其中一条错误或自动合并为同一站场。有效日期、方向、正线/到发线划分、轨道与进路兼容均无明确证据；我无法验证此信息。文件创建/修改时间不充当容量有效期。

TRACE：运行时load_stations优先station_alias.json，缺文件时回退stations.json；Station字段描述股道总数，ProblemSpec将其写入macro_platform_capacity，并在缺显式分配时按到达序位置取模生成MACRO_PLATFORM标签，再检查资源数量及固定占用。SOURCE_CHAIN.csv保存实际文件、行号、代码和SHA。这说明数值被使用，但用途是固定宏观映射，不是已实现动态分配。Excel→JSON的生成历史未从该运行链得到证明，不声称自动读取。

## 2. count-only结果不能替代方向容量

COUNT_ONLY_COMPARISON.csv按13节点、5档清空共65行重放第二轮资源数；C0/C60/C120/C180/C300总数仍为25/25/25/28/39。它们是分池代理解释原图的资源数，不能代表现场使用或本方向可用数；C180/C300未加入本轮调时矩阵，只保留数量压力对照。

本轮C使用显式K_stop/K_through研究预算并检查和≤项目名义数。没有把北京西7、保定东6、石家庄11全部直接当作单向可用轨道。研究容量与物理容量分开记录，是当前最小必要变化；增加站场细节并不能弥补缺少来源的问题。

## 3. F、C及参数配对结果

事前固定选C60/C120的A01、A02、A03，未按TD挑选。72个F情形全部与第二轮对应硬模型指纹、完整时刻表和TD一致。96个C检查包括72个F时刻表和24个按两档清空分别检查的R0时刻表；F全部容量可行，R0结果为{'CAPACITY_FEASIBLE': 18, 'CAPACITY_INFEASIBLE': 6}。具体超容量的站、池、峰值和证人见CAPACITY_FEASIBILITY_RESULTS.csv和CAPACITY_CERTIFICATES.json。容量可行时保存逐事件颜色证书；不是C产生了新的低TD时刻表。

PARAMETER_SENSITIVITY.csv分三类：同一分配和容量只改c；同c和运行下限只换A01/A02/A03；同c及分配只放松运行下限。改变c后若原图不再兼容，会标STRESS_CONTRACT_NOT_MAIN_BASELINE，不把该压力组的非零S0误称为主模型失败。主矩阵所有S0都直接检查原图且TD=0。

资源峰值与着色实现独立验证：正区间半开边界先释放后进入；证书再直接按同色事件对检查重叠。小例独立枚举所有标签，与峰值判据比较；容量减少不得扩大可行集合。线路所不建站内池，但相关相邻区段的到发追踪仍保留。

## 4. 小窗口J及其不能外推的内容

窗口选择规则在计算前存入PREREGISTRATION.json：BDD以G1289/G349为既有停车—通过对，再取后到成员之后最早两列正停站车；SJP以G6731/G89既有停车—停车对，再取同规则两车。每窗保留相邻三节点、原图区段及站内参考序，非焦点站容量及外部交通不在窗口内。

|窗口|c秒|运行下限|场景|F局部TD秒|J局部TD秒|穷举分区数|
|---|---|---|---|---|---|---|
|BDD|60|RUN_PLAN|S0_NO_INCIDENT|0|0|4|
|BDD|60|RUN_PLAN|S3_BDD_STOP_EXTENSION|2280|1620|4|
|BDD|60|RUN_EMPIRICAL|S0_NO_INCIDENT|0|0|4|
|BDD|60|RUN_EMPIRICAL|S3_BDD_STOP_EXTENSION|1620|960|4|
|BDD|120|RUN_PLAN|S0_NO_INCIDENT|0|0|4|
|BDD|120|RUN_PLAN|S3_BDD_STOP_EXTENSION|2640|1620|4|
|BDD|120|RUN_EMPIRICAL|S0_NO_INCIDENT|0|0|4|
|BDD|120|RUN_EMPIRICAL|S3_BDD_STOP_EXTENSION|1980|960|4|
|SJP|60|RUN_PLAN|S0_NO_INCIDENT|0|0|8|
|SJP|60|RUN_PLAN|S4_SJP_STOP_EXTENSION|2460|2460|8|
|SJP|60|RUN_EMPIRICAL|S0_NO_INCIDENT|0|0|8|
|SJP|60|RUN_EMPIRICAL|S4_SJP_STOP_EXTENSION|1740|1740|8|
|SJP|120|RUN_PLAN|S0_NO_INCIDENT|0|0|8|
|SJP|120|RUN_PLAN|S4_SJP_STOP_EXTENSION|2460|2460|8|
|SJP|120|RUN_EMPIRICAL|S0_NO_INCIDENT|0|0|8|
|SJP|120|RUN_EMPIRICAL|S4_SJP_STOP_EXTENSION|1740|1740|8|

共16个真实窗口情形，其中4个局部J改善F；该计数包括S0对照，详细差值见LOCAL_JOINT_ASSIGNMENT_RESULTS.csv。所有J都穷举声明池容量下的分区；上下界相等只认证这个局部数学问题。它不证明真实列车可以改用这些资源，也不是全147车的联合最优。

两个合成小例分别显示“固定颜色增加TD”和“固定颜色加冻结导致无解、允许同容量重分配则可行”，见COUNTEREXAMPLES.md。两例同时由分区枚举和独立整数时刻枚举得到相同最优值，避免只用同一闭包互相证明。

## 5. 专家取舍：后续不用继续堆叠模型

【研究建议】现阶段的最小研究模型是到发时刻变量、逐段固定序、明确的运行/停站下限、端点时距及有限研究容量。保留分配作为生成某份时刻表的内部选择或可分配证书；不要把一次任意着色永久固定成真实物理约束。是否采用停/通过分池必须明确，它不能由Excel总数自动决定。

先澄清研究目标：若目标是宏观TTR方法研究，可以提交明确K及同质性假设供人工模型审核，保留真实资料UNKNOWN；若目标是现场可执行调度，就必须另取得方向/兼容/占用数据。本轮不替负责人选择研究容量，也不以等待全部进路数据作为澄清宏观数学模型的前提。

“直接删除固定股道边”也不充分：聚合容量是可分配条件，生成容量可行的受扰时刻表仍需一个明确构造/修复或联合方法；本轮仅在小窗口实现J，不把C检查器冒称为八算法的动态资源优化器。下一步应先用一个最小生成入口连通候选容量合同和独立Validator，验证后再逐个适配八算法，无需现在重构全部求解器或建设完整进路MILP。

## 6. 验收及保留边界

19项测试全部通过，无跳过；保护3767个文件及外部工作簿未变。前两轮证据、生产代码、原始数据、experiments、Portfolio和论文数字未修改；正式排名仍暂停。输入、脚本SHA、进程命令/退出码和完整日志保留，独立复跑看REPLAY_COMPARISON.json。

本轮使用已有bundled Python及openpyxl，未安装依赖。第二轮曾有0xC0000005异常，其原因仍未知；更换解释器或后续复跑成功都不能证明已定位该异常。若本轮发生失败运行，应同样保留，不覆盖成成功记录。

最终研究门禁阻止的是未核定物理口径的生产迁移，不是否定F/C/J的数学定义或要求继续无边界审计。建议合同详见PROPOSED_M0A_RESOURCE_CONTRACT_v2.md。
