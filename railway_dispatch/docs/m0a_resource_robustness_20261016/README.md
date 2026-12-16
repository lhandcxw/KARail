# M0-A资源稳健性离线诊断

第二轮已完成，逐项完成与验收记录见[SECOND_ROUND_ACCEPTANCE.md](SECOND_ROUND_ACCEPTANCE.md)。执行验收PASS；研究迁移结论BLOCKED_FOR_PRODUCTION_MIGRATION，两者分别解释。

先读EXECUTIVE_SUMMARY.md、ROBUSTNESS_REPORT.md和MODEL_DECISION_OPTIONS.md。DECISION.json为研究门禁结果，REPLAY_COMPARISON.json为独立复跑结果，FINAL_VERIFICATION.json为最终证据核验。

实现入口run_all.py；核心robust_model.py；完整场景diagnosis.py；直接检查使用只读第一轮independent_validator.py加本轮注入检查；永久测试test_robustness.py；报告reports.py；封存seal_results.py。生产代码和第一轮目录只读。

ALLOCATION_FREEZE.json含所有分配和不重叠证书，SCENARIOS.json含预先选择规则与事件下限。COMMON_INPUT.json、MODEL_RECORDS.json、完整时刻gzip和三层指纹可重建合同。所有time/delay字段单位秒；wall字段为实测秒。CSV使用UTF-8 BOM以便本机表格软件读取；JSON/Markdown为UTF-8。

正式八算法排名保持暂停。本目录是合成研究证据，不是京广铁路实际资源、安全或运营认证。
