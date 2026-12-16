# 仅隔离补丁：红—绿验证

生产缺陷 TIM-001，最小修改仅 isolation/railway_dispatch/solver/base.py 的try_reorder：在现有RuntimeStop、ProblemError分支之后，对其他Exception恢复backup，再原样重抛。新增3行，保留原有异常类型/状态语义，不吞异常、不放宽validator、不改搜索、目标、参数、模型/schema/数据。

|执行|对象|结果|
|---|---|---|
|R001|生产最小反例重复2次|均未回滚，独立checker拒绝残留候选|
|R002|未打补丁隔离副本，重复2次|同样红灯|
|I002|隔离副本新增异常清理|仅base.py改变，哈希见ISOLATED_PATCH_HASHES|
|R003|隔离补丁最小反例重复2次|均恢复完整状态、原异常仍重抛、候选有效|
|P001|隔离补丁新调时130项|130 PASS|
|P002|隔离补丁联合64项|61 PASS、3 UNSUPPORTED_AS_DECLARED|
|P003|原样核心16项|通过，187条公开调用记录含故障注入/拒绝，不全是纯原生执行|
|P004|原样旧顺序41项|通过，测试正文逐字节相同；旧Phase3-T14历史证据读取语义保留并单独注明|

生产对照B003/C002共194项：186 PASS、5 FAIL、3 UNSUPPORTED；5 FAIL来自同一共享异常回滚缺口。生产旧核心L001、旧顺序L002仍通过，说明旧回归没有覆盖该native普通异常事务。

补丁文件isolated_patch.diff为LF统一diff；隔离源码保留原始换行。原/补丁源码SHA分别保存。未把补丁移入生产工作区；生产SOURCE_HASHES_BEFORE/AFTER需完全相等。

验证限明确故障点：validator在候选发布前抛普通RuntimeError。不保证任意外部副作用都具备事务回滚，不捕获KeyboardInterrupt/SystemExit等BaseException，不声称全输入正确性或真实站场认证。是否合入生产需研究者另行授权。
