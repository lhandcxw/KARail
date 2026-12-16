# M0-A第二轮方案完成与验收记录

日期：2026-10-16。第二轮规定的离线实施、测试、报告、独立复跑及证据封存已完成。

任务完成情况与研究决定分别记录：执行验收为PASS；研究决定为BLOCKED_FOR_PRODUCTION_MIGRATION。后者表示暂不迁移生产模型，不表示第二轮工作尚未完成，也不需要为取得“通过迁移”的结果继续调整合成分配。

## 逐项验收

|方案阶段|完成内容|核验结果与证据|
|---|---|---|
|G0：输入及边界冻结|读取第一轮证据及生产合同；记录输入、环境、Git状态、源码哈希和保护清单|INPUT_MANIFEST.json、SCRIPT_MANIFEST.json；3,677个受保护文件变化、缺失、新增均0|
|G1：资源构造与分配去重|按无扰动原图计算0/60/120/180/300秒清空档；C60、C120各20个结构不同分配；容量、事件分配和队列预先冻结|资源总数25/25/25/28/39；逐站65项与第一轮一致；ALLOCATION_FREEZE.json、RESOURCE_ALLOCATION_VARIANTS.csv、RESOURCE_COUNTS.csv|
|G2：固定资源下扰动诊断|43个资源合同×6个冻结场景×2种运行下限；计算固定合同逐分量最早解，逐组直接验证并保存完整时刻表|516组均可行且检查通过；最终区间反序、资源占用违规、新增站内关系违规均0；SCENARIO_MATRIX.csv、EARLIEST_SCHEDULES.json.gz|
|G2：配对及敏感性统计|RUN_PLAN/RUN_EMPIRICAL一一配对；报告分配间TD和受影响事件分布、逐站统计及注入列车轨迹|258个配对；ALLOCATION_SENSITIVITY.csv、PAIRED_RUNTIME_COMPARISON.csv、STATION_SENSITIVITY.csv、INJECTED_TRAIN_TRAJECTORIES.csv|
|G3：定向Fixture|非法反序拒绝、合法追踪接受、既有66+6关系、新换序拒绝、占用延长、通过清空边界、冻结冲突证书、穷举小例、同合同重命名/行序不变、路径与未知证据边界等|主运行和成功复跑均22项测试通过，无跳过；FIXTURE_TEST_REPORT.md、FIXTURE_RESULT.json、fixtures.log|
|G4：研究决定|区分数据支持、研究假设与未知信息；评估事前A01及整个备选集合；列出后续模型选项|DECISION.json、MODEL_DECISION_OPTIONS.md；研究决定为BLOCKED_FOR_PRODUCTION_MIGRATION，未自动迁移生产|
|复现与封存|成功复跑run_02与主运行比较全部516份完整时刻表、合同、分配、场景、源码及受保护输入|REPLAY_COMPARISON.json为PASS，逐事件时刻一致，差异0；FINAL_VERIFICATION.json为PASS|

## 研究决定及其边界

EVIDENCE_SUPPORTED：同容量、同一扰动下，合成分配会改变传播结果。例如G1215徐水东发车下限增加1,200秒，C120、RUN_PLAN的TD为46,380/49,470/63,780秒（最小/中位/最大）。C60/C120的20个受扰场景×运行下限组中，17组出现非零TD极差。

【研究判断】保留事前生成的A01作为可重复研究样本；由于合成分配敏感、缺少真实资源依据，且未事前批准稳定性容忍阈值，暂不将其冻结为生产参考合同。未穷举所有分配，不能推断所有可能分配都不稳定。

RESEARCH_ASSUMPTION：120/180秒时距、停车/通过分池、固定合成资源、后端清空、经验运行下限、分钟级a=d抽象。UNKNOWN：真实方向可用股道、进路冲突及占用边界、秒级实际时距与技术最小运行时分；我无法验证此信息。

按方案，生产solver、rules、scheduler_comparison、八个求解器、ProblemSpec、原始数据、第一轮证据、experiments及历史结果保持不变。未执行可选共享资源组或内部早到扩展，报告已声明；这些可选项不属于本轮剩余必做事项。正式算法排名继续暂停，不将宏观研究合同验收解释为运营认证。

## 异常与复跑

首次独立复跑run_01的diagnosis进程以0xC0000005退出，具体成因待确认；该次不计通过，原日志及退出码保留。run_02启用PYTHONFAULTHANDLER=1后完整执行，已通过测试、保护核验与逐事件对照。REPLAY_COMPARISON.json中的进程退出码检查仅指主运行和用于验收的run_02，不涵盖失败run_01。

## 交付入口

- 详细报告：[ROBUSTNESS_REPORT.md](ROBUSTNESS_REPORT.md)
- 摘要：[EXECUTIVE_SUMMARY.md](EXECUTIVE_SUMMARY.md)
- 可重跑命令及封存说明：[REPRODUCTION.md](REPRODUCTION.md)
- 最终机器验收：[FINAL_VERIFICATION.json](FINAL_VERIFICATION.json)
- 输出文件完整性清单：[OUTPUT_MANIFEST.json](OUTPUT_MANIFEST.json)

第二轮停止于G4。若继续开展生产研究合同迁移、真实资源接入或替代聚合模型，应另行明确下一轮方案；本轮没有将这些后续研究当作未完成工作。
