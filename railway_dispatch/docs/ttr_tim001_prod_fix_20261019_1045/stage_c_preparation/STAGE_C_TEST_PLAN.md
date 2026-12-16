# 阶段C后续测试设计（未执行）

本表为未来任务设计，不计入本轮194/16/41/53。所有参数为明确合成用例或已声明项目数据；不声称现场运营取值。每例先冻结输入和外部判据，再检查产品。

|ID|输入/来源|预期|独立判据|入口与归因|
|---|---|---|---|---|
|C01|一车两站：S0 a=d=0，S1 a=d=600；run_min=600；无扰动|原图可行，三个目标0|逐不等式代入；不调用编译器；事件不丢失|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；输入/事件编译或目标|
|C02|C01在S0注入120；重复同点60；无压缩余量|S0/S1均120秒延误；总240、最大120、固定列车平均120|手算max注入120及运行下限；重复不相加|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；注入映射/传播/目标|
|C03|两车同区间A=0→600，B=180→780；间隔180；P_FIXED；A入口延误120|A=120→720，B>=300→900，队列A/B；最早解总480、最大120、平均120|手算两端间隔与run下限；界是指定顺序下最早解|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；顺序编译/头距/传播|
|C04|复用既有四站licensed_case，仅S1显式许可且两车不同平台；分别做局部交换和起始边界交换|允许S1出区段B/A并继承下游；边界无共同进入资源的交换拒绝|独立逐对进入/离开顺序表；许可和平台标签来自显式合成数据|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；许可/边界/下游继承|
|C05|一车原图S0=(0,0),S1=(600,1200),S2=(1800,1800)；S1 dwell_min=360、两段run_min=540；候选S0=(360,360),S1=(900,1260),S2=(1800,1800)；再分别令S1出发1259或到达899|等号候选可行；1259导致停站359拒绝；899导致首段539拒绝；FCFS额外计划界单列|直接整数差，无共享lower函数；分别检查编译默认比率与显式覆盖|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；下限来源/取整/算法额外搜索限制|
|C06|C01 S0 departure冻结0，再注入120；另配冻结120的可行对照|冻结0与下限>=120矛盾；一致冻结对照可行|两条数值约束直接矛盾证书，不借助后端状态|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；冻结/注入/不可行分类|
|C07|C03另构造出口B早于A，或出口间隔179；合法180作对照|逆序和少1秒拒绝，等号通过|独立两端时间差；声明队列不能覆盖实际时刻逆序|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；校验或头距解释|
|C08|两列车发车延误向量A=[0,120], B=[0,0]，再置B=[60,60]；分别准备有对应计划的合法候选|第一组总120/最大120/平均60；第二组总240/最大120/平均90|手工sum/max及固定2车分母；与求解结果是否最优分开|solver/contract.py / solver/base.py / rules/ttr_validator.py；外部手算表；目标统计口径|
|C09|147车次CSV、ID映射、station_alias当前哈希；独立原始事件/相邻区段表与已保存input_mapping|逐键比对147/1485/1338/12仅作既有参照，任何新增差异逐项解释；326顺序差异单列|新独立读取原始CSV和显式映射；不以compile_problem输出作为自身真值|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；原始数据/loader/编译政策|
|C10|人为给独立checker与产品validator同一错误ProblemSpec，例如run_min=500，而已声明手算下限600|两个程序都接受仍不能通过外部合同；外部600判据必须抓出假阳性|独立常数表/手算证书；不导入ProblemSpec生成函数|solver/contract.py / solver/base.py / rules/ttr_validator.py；外部手算表；共同数据依赖/测试设计|
|C11|统一所有时刻+86400；另配非法分秒、负值、NaN、布尔值、不完整到发、重复列车/站点|服务日平移保持目标与可行性；非法输入按明确入口拒绝，不补造记录|字符串/整数手工转换与逐键集合核对；记录loader跳过与compiler拒绝差异|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；时间/输入清洗/错误呈现|
|C12|同一份原图及名义track_count，比较现有固定宏观标签与已声明研究容量定义；不更换生产模型|分别列出固定分配可行性和容量可分配性；不把总数当方向可用数或池最小需求当容量上限|小例独立区间重叠表/有限标签枚举；引用旧F/C/J反例而非重新benchmark|models/data_loader.py→solver/problem.py→solver/order_graph.py / solver/mip_scheduler.py→rules/ttr_validator.py；资源语义/编译约束/未经核实来源|

失败归因：先用原始输入与外部合同判据确认期望；错误来源依次区分输入缺失/来源未核实、loader映射、编译语义、求解器候选、公开接口、validator、独立测试设计。环境不能执行记BLOCKED_ENVIRONMENT；声明不支持保持UNSUPPORTED_AS_DECLARED；未执行记NOT_RUN。不得改期望来匹配产品输出。

冻结退出条件：每例输入、计划/实际事件、资源队列、手算上下界/矛盾证书及差异定位可复查；共享ProblemSpec风险有外部判据覆盖；来源未知不被填补为事实。未来生产整改需另立已授权变更，阶段C准备不实施。
