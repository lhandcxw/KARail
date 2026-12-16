# KARail 时刻表指标契约

版本：`karail_timetable_metrics_20261009`。适用对象为一次求解固定参与的建模列车集合；不包含旅客人数、停运、换乘、闭塞/股道占用。运营方未确认全国/集团准点阈值，当前默认300秒与严格180秒是项目配置。

设列车集合为T，节点序列为S_i，图定/调整到发时刻分别为a⁰,d⁰及a,d。采用扩展服务日整数秒（跨午夜用24:xx、25:xx）。正出发延误δ_ij=max(0,d_ij−d⁰_ij)，正到达延误α_ij=max(0,a_ij−a⁰_ij)，每列最大出发延误D_i=max_j δ_ij。界面分钟数由秒除60计算。

|扩展求解诊断（历史兼容）|公式与口径|
|---|---|
|累计出发延误|Σ_i Σ_j δ_ij/60；同一晚点可能沿途重复累计，不等于旅客延误或终到延误|
|最大出发延误|max_i D_i/60|
|平均最大延误|Σ_i D_i/(60·\|T\|)，固定集合包含零延误列车；对应min_avg_delay|
|全程阈内列车率|Σ_i 1(D_i≤τ)/\|T\|；是全程最大出发延误口径，不是到达准点率|
|项目综合评级|项目配置分项归一权重、阈值与A/B/C/D；不等于可行性、Policy或现场行车批准|
|出发晚点列车|Σ_i 1(D_i>0)|
|区段末站准点率|Σ_i 1(α_i,last≤τ)/\|T\|；最后建模节点未必是列车实际终点|
|沿程改善列车率|受影响列车中δ_i,last小于首次正出发延误的列车数/受影响列车数；无受影响列车为null。不是与FCFS等方案的因果比较|
|单站最多晚点列车|max_s \|{i:该站δ_is>0}\|；全方案不同列车计数，不是同时占用或容量压力|

统一实现：`scheduler_comparison/timetable_metrics.py`。有原始/调整时刻时核对delay_seconds；基准列车与站序必须一致，空列车、重复站码、非有限/负/布尔计数拒绝。缺少到达时刻时终点到达指标返回null，禁止用出发延误替代。空方案不输出100%准点或恢复。

历史兼容：BaseSolver原始avg_delay_seconds为受影响列车最大出发延误均值；统一适配器EvaluationMetrics.avg_delay_seconds为累计出发延误/受影响列车数。两者都有定义标记；不改写旧研究记录。扩展求解诊断展示明确的fixed_population_avg_max_delay_minutes，旧版负载不猜测该值。主面板采用下面独立的到达质量子契约。

三种比例单位：EvaluationMetrics对象为0–1；to_dict中的on_time_rate/recovery_rate是0–100百分数（历史比较表契约）；HTTP/SSE主工作台on_time_rate和dispatcher_metrics比例为0–1。缺失保持null。

比较评分：calculate_loss_score统一计算10类配置分量并归一化，缺少正延误基线时不参与recovery_rate分量；quality=100−loss。仍是项目经验权重，受列车规模、节点数量、运行范围影响，不能跨不同实例直接据分数排名。L4评级传播系数统一为延误节点最大数/(累计出发延误/受影响列车数，分钟)，是有量纲的自定义描述量，不是因果传播深度。

依据：欧委会[第六次铁路市场监测报告](https://transport.ec.europa.eu/system/files/2019-02/6th_rmms_report.pdf)第126页区分到达测量和阈值差异；英国ORR[官方准点统计说明](https://www.orr.gov.uk/search-news/new-orr-rail-punctuality-statistics-will-help-industry-focus-boosting-performance)区分沿途到达和终点到达。上述来源不能证明中国高铁统一采用5分钟或3分钟；当前中国运营方统计规则我无法验证。

上线前需新增运营方口径版本、取消/缺测处理、真实终到标识及旅客/资源数据。变更契约后旧Portfolio仍须实际重新测量，不能仅更新标签。

## 运行质量与调整影响

新增HTTP/SSE字段`operational_metrics`，版本`karail_arrival_quality_20261009`；不改变旧指标版本、求解目标或历史记录。测量点为每列最后建模节点的到达时刻，字段`measurement_point=last_modelled_arrival_per_train`，每列计一次；测量节点逐列列在`measurement_points`。该节点未必是实际终到站。

固定集合大小N，e_i=max(0,a_i,last−a⁰_i,last)，单位秒；包含零晚点列车。τ来自项目配置，当前300秒，边界为≤。六项显示如下：

|主面板指标|计算|单位|
|---|---|---|
|到达正点率|Σ_i 1(e_i≤τ)/N|显示百分数；接口0–1|
|平均到达晚点|Σ_i e_i/(60N)|分/列|
|最大到达晚点|max_i e_i/60|分|
|到达晚点列车|Σ_i 1(e_i>τ)|列；超过配置阈值|
|到达晚点总量|Σ_i e_i/60|列车·分；不重复累计沿途节点|
|时刻调整列车|任一建模节点到达或出发时刻与基准不同的列车数|列；包括提前和晚点|

有效到达依据M<N时，五项到达聚合值均为null；显示“未提供”及M/N，不缩小分母、不以出发时刻代替。任一节点到发比较依据缺失时，调整列车数为null。空方案仍由统一校验拒绝；JSON和SSE使用同一计算函数，前端核对子契约版本与测量点后显示。

ORR[官方说明](https://www.orr.gov.uk/search-news/time-action-how-we-measure-rail-punctuality)区分沿途到达、终到和统计阈值，支持明确测量点的设计依据；不证明中国高铁采用本项目阈值。当前中国高铁统一阈值我无法验证，面板明确标记“配置”。没有停运、旅客量、真实资源占用数据时不输出对应指标。项目评级、全程最大出发延误等保留在折叠诊断区，不作为行业认证统计。
