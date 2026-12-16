# Phase2 / Gate2 PASS

P201 的 P2-T01—T12 全部通过。五原生公开入口沿用旧审计四站合成 fixture、seed=11、既有测试参数，无生产调参。所有输出：S0→S1 A/B，S1→S2 及 S2→S3 B/A；累计出发延误均1320秒，独立检查有效。每算法完整输入、事件、队列、实际算子调用/返回、目标值、解码结果见 phase2/native_*.json。

观察包装器调用真实 BaseSolver.try_reorder，未替换正向实现。GA/PSO 额外观察真实 _decode 的显式资源队列，不将基因/优先级变化等同于换序。

禁用算子仍可得到可行但未换序方案；五个能力断言均以 QUEUE_UNCHANGED 失败。负向测试只有捕获该特定失败才通过，证据同时记录 capability_assertion.status=FAIL，未使用 skip/xfail/忽略。

未许可 S2 交换 False 且全状态相等；冻结、取消、预算 RuntimeStop 及公共 validator 异常路径按现有合同通过；五固定 seed 重复运行事件及队列相同，无随机重试。三个不支持入口单独记录 UNSUPPORTED_AS_DECLARED，不算换序能力成功。

GA/PSO [0.1,0.9] 与 [0.2,0.8] 得到相同队列；[0.9,0.1] 不同，平局稳定。是多对一优先级映射，不是全队列排列的一一映射。不宣称任意实例必换序或全局最优。

本阶段仅增加本任务目录内的能力回归脚本及证据，未改生产算法。真实站场进路/越行 NOT_ESTABLISHED。
