# 本轮增量差异

仅生产文件 rules/ttr_validator.py：

1. P_ORDER 无共同进入资源的共享车对，对候选时刻重建顺序与编译基准比较，改变时报告 UNLICENSED_BOUNDARY_ORDER_CHANGE；不借用站内许可放行始发重排。
2. 内部站进入/离开资源转换使用独立重建 realized 队列，补足无声明/平局路径；沿用站点许可和不同平台条件。

与执行前原始字节的文本增量见 final_incremental.diff，SHA见final_integrity.json。公开接口、solver/base.py、solver/problem.py、传播图和八算法均保持执行前字节。没有删除/弱化旧测试；新增fixtures/回归脚本及日志在本任务目录。

验证：P102 14项、P201 12项、P305 15项及旧核心16项通过；完整29模块基线/补丁比较无新增失败，但既有28条环境阻塞、3条失败、1条手工驱动未执行，最终PARTIAL_BLOCKED。
