# 第四阶段最小联合生成原型

交付入口EXECUTIVE_SUMMARY.md；候选合同M0A_CAPACITY_CONTRACT_CANDIDATE.json；完整矩阵EXPERIMENT_MATRIX.csv，实际F/C/J结果F_C_J_RESULTS.csv。

prototype.py统一F回归、C只读检查和J生成；validator_v4.py独立核验；experiment.py执行冻结矩阵。生成与Validator不是生产API，也没有新增生产默认值。每个窗口12事件、4车、两个相邻区段，仅焦点站建资源。

可重复运行见REPRODUCTION.md；最终审查资格DECISION.md；保护与复现见FINAL_VERIFICATION.json、REPLAY_COMPARISON.json。CLEANUP_REPORT.json记录临时文件清理；test_prototype.py为永久回归，按方案保留。

原始股道数与研究容量完全分栏，null保持未知。全部物理方向与进路适用性仍UNKNOWN；审查资格不等于人工批准、生产迁移或运营认证。

CSV的空值表示JSON null，不能当作0或自动补数。每车terminal指标只指小窗口末记录节点，不是实际终到。计时为本机局部研究生成耗时，不能当作八算法实时预算验收。
