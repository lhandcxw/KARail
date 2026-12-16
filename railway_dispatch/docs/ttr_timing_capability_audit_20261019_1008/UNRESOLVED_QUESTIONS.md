# 最终未解决项

- TIM-001在生产仍存在；本轮只被授权隔离补丁验证，未进行生产修改。研究者可依据PATCH_VALIDATION决定后续合入范围。
- 已建立当前样本的时刻、lower-bound、floor、目标、顺序证据，但不是所有输入的数学完备证明。独立checker和产品validator共享ProblemSpec基础事实，编译/物理模型错误仍可能共同存在。
- 真实站场资源/进路/闭塞、安全间隔不属于本轮认证；non_conflicting_routes=True仅输入假设。
- 仅profile比例与操作步长不同、显式minima与启发式额外停止阈值不同已验证并披露，是否需要统一为另一种产品语义属于后续设计，未擅自修改。
- 真实生产中validator普通异常的发生频率、任意外部副作用的回滚、KeyboardInterrupt/SystemExit及跨进程恢复不由本轮故障注入证明。
- 前序环境/历史实验非通过仍保留，不在本轮重标为PASS；不进行参数修订、性能排名或新场景扩展。
