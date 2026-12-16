# 当前合同（源码归纳，不修订参数）

- 时间：有限非负整数秒，HH:MM/HH:MM:SS扩展服务日，24:xx允许。solver/contract.py:13—16；rules/ttr_validator.py:15—167。
- 计划到发下界：每事件a>=a0+floor，d>=d0+floor；事件floor为同节点重复注入最大值，区间注入映射到该列车区间终点（Base的_get_delay_target_station）。不是各注入简单相加。solver/base.py:326—388。
- 停站默认下限：D-int(max(0,D-min(D,max(min_stop,int(D*min_stop_ratio))))*compression)。运行默认下限：R-int((R-int(R*min_section_time_ratio))*compression)。取整在内部冗余量乘比例后向下取整。solver/contract.py:34—39；solver/contract.py:41—45。
- 显式dwell_minima/run_minima逐车覆盖默认计算，最终由不可变spec事件/运行边供MIP、传播器、validator读取。solver/problem.py:155—376。比例0使默认下限=图定时长；显式minima仍优先，故0比例控制夹具不能同时指定更松显式下限。
- 算子额外理论停站/运行停止条件从图定值和DispatchEnvConfig计算；最终压缩上限受spec.dwell/spec.run.minimum约束，但不保证能到达显式更低下限。原码max_allowed_compress/max_allowed局部变量计算后未引用，不能仅凭未使用判硬约束故障；待对照实例。
- 配置：adapter禁止problem_spec与constraint_profile/旧比例同时使用；旧比例与profile同键不一致明确报错。算法构造显式比例会写入profile并做冲突检查；仅profile比例可能不等于算法操作步长属性，最终硬下限仍来自spec，待动态记录而不改语义。scheduler_comparison/scheduler_interface.py:94—254。
- 传播：非负边差分约束的最早闭包；preserve_durations=True用max(spec,planned)，默认候选传入时各当前时刻也构成下界，rebuild=True取消这些试探下界。solver/order_graph.py:13—55；solver/order_graph.py:58—158。
- 冻结事件等式；时域上限；经过节点a=d；共享区段入口/出口同序且分别满足时距；固定宏观平台占用/容量；P_FIXED保持编译队列。P_ORDER仅许可内部局部改变，无共同进入资源时锚定编译基准，不用站内越行许可授权始发。rules/ttr_validator.py:15—167。
- 三目标均仅用出发延误delta=max(0,d-d0)：total=sum(delta)，max=max(delta)，avg=固定参与列车集合各自最大delta的平均（含0）；不使用受影响车集合动态分母。solver/contract.py:59—67。
- 压缩操作本身先修改候选，不在自身内部调用propagate；生产调用者通过ISC后/单候选后propagate并校验。try_reorder对ProblemError恢复候选False，对RuntimeStop恢复后重抛；不将普通压缩函数宣称为已有原子事务。solver/base.py:763—809。
- 公共入口封闭异常，取消返回失败；预算尽可返回曾经独立验证的最好候选且不声明最优。solver/base.py:752—761；scheduler_comparison/scheduler_interface.py:94—254。
- MIP实际整数模型使用共享constraint_edges、冻结等式和相同三目标；Hierarchy冻结窗口外于已校验基线，再全模型校验。旧未达路径的辅助裁剪方法不作为当前主路径证据。

本合同只描述宏观研究模型；不是物理进路、闭塞或高铁运营间隔标准。
