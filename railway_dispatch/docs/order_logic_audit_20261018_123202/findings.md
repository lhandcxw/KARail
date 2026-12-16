# 工作发现

本文件前段保留按执行顺序记录的工作发现，正式结论见后方“正式发现清单”。用户已明确要求按任务书只读执行。

当前分支codex/ttr-solvers-correctness-20261013，HEAD=9301b066d1c257e6fd71424c78d31cd9879d3589；工作区2976条状态记录，不能用历史ff0d9d3身份代替当前源码。4047既有文件基线已保存。当前还存在10月16—17日m0a研究目录，属于既有受保护内容，不覆盖。

C004源码显示order_graph以显式资源队列构建区间入口发车/出口到达边；当前实现含正权环、冻结事件冲突和时域冲突证书。该静态观察不替代后续独立测试。C004终端中文编码显示不正确，原始stdout日志为UTF-8；后续外层解释器统一PYTHONIOENCODING=utf-8，未改源文件。

C010原样既有16测试、187次公开原生调用通过。C016四站合成长停站例中，五种启发式原生公开solve全部实际换序：S0→S1仍A/B，S1→S2及S2→S3变B/A，累计出发延误1320秒；FCFS/MIP/Hierarchical的P_ORDER均明确UNSUPPORTED。现阶段只证明该合成宏观假设，未验证真实站场进路。

审计独立检查器与测试fixture均只写入本目录；不调用生产传播图、validator或稳定排序函数。独立检查器额外显式检查无共同前序资源时的路径/合流边界顺序锚定；该项是否存在产品缺口待对抗测试，不提前作确定结论。

当前确定发现ORD-001：P_ORDER只有末站S1许可、起站S0未许可，输入首资源A/B，候选实际首资源及声明队列B/A。产品validator接受，审计独立校验拒绝UNLICENSED_BOUNDARY_ORDER_CHANGE。五个公开入口的最终门故障注入同样返回成功；此证据是准入缺口，不是原生算法自行产生非法换序。根因代码范围rules/ttr_validator.py:81—129：P_ORDER没有固定首资源输入顺序锚定，站内检查只比较同时具有前后资源的车对。

证据计数更正：既有187条为公开接口调用记录，含故障注入、无效配置及入口拒绝，不全是原生算法调用；本轮辅助程序早期native_calls变量实际索引公开solve记录，最终test_results.json已更名public_solve_cases并按成功/拒绝类型分列，不从变量名推断覆盖。

## 正式发现清单（FINDINGS.md交付内容）

| finding_id | 级别 | 置信度 | 算法/profile | 结论 |
|---|---|---|---|---|
| ORD-001 | P0 | 确定，有最小反例和5个公共入口输出 | 共享validator，影响MDF/ILS/ALNS/GA/PSO的P_ORDER最终准入 | 未许可的路径首资源换序可被产品validator及公共最终门接受。 |
| ORD-002 | P2 | 确定，有禁用算子的实际测试输出 | 既有P_ORDER专项回归，主要涉及五启发式 | 将换序算子恒置False，既有许可换序专项仍通过，无法证明算法实际换了资源队列。 |

未发现有当前动态证据支撑的P1“明确不支持却静默成功回退”缺陷；不代表其他接口不存在缺陷。本轮没有发现原生算法在受测例中自行产生非法顺序。10条FAIL是同一ORD-001的重复验证，不是10个独立问题。

### ORD-001：P_ORDER缺少无共同前序资源时的权限锚定

- 文件/行号：rules/ttr_validator.py:81—102仅在P_FIXED比较输入队列；:109—129只检查同时具有前后资源的共同车对。scheduler_comparison/scheduler_interface.py:186—217据此发布validation_passed=true；solver/base.py:763—809的原生换序算子有许可保护，但不能代替独立最终门。
- 最小复现：运行本目录reproduce_boundary.py（C023），两车两站，输入队列A/B，只有末站S1获许可，起站S0未获许可；候选首资源改为B/A。B入口08:03、出口08:23；A入口08:06、出口08:26，运行时长均1200秒，间隔180秒，事件与轨道分配完整。
- 期望：按任务书“只允许明确许可车站/资源换序”，拒绝S0首资源B/A；若边界信息不足则明确拒绝认证，不把前序缺失视作许可。
- 实际：产品validate_ttr返回valid=true/status=VALID_MACRO_MODEL/violations=[]；审计独立检查器返回UNLICENSED_BOUNDARY_ORDER_CHANGE。五公开入口将该候选作为显式故障注入返回时，最终均success=true/validation_passed=true。
- 根因证据：此例S0没有incoming车对，因此:112得到空共同集合；P_ORDER又跳过:97的固定队列检查，没有另一条边界锚定分支。该条件链为源码与实测共同证据，不标HYPOTHESIS。
- 影响链：无共同前序资源的节点跳过权限核验→首共享资源队列可脱离输入合同→故障候选得到公开成功与已验证标签。默认P_FIXED的本轮反例均拒绝；三种不支持P_ORDER的入口在进入求解前拒绝该profile，未将其算作同类成功漏洞。
- 证据：test_evidence/T04_boundary_*_P_ORDER.json、T04_public_boundary_*.json、logs/C023.stdout.log。故障注入只替换新建测试适配器实例方法返回值；不修改生产源文件，不能据此指称原生算法生成了这些非法候选。
- 建议位置：在独立validator中补输入资源相对顺序的路径起点/合流/裁剪边界锚定，与许可站的实际相对顺序变化统一检查。不得通过全走廊单排列替代，也不关闭P_ORDER。原生传播器/换序算子可复用同一合同要求，但独立验证逻辑仍应保持独立。
- 必增回归：未许可S0首资源反序拒绝、S0明确许可且独立具名平台时合法换序通过、裁剪边界未知时拒绝认证、合流无共同前序车对、声明队列与时刻不一致、五公共入口故障注入、非共享资源不施加全线顺序。
- 是否需要真实站场数据：NO（判定当前合成宏观权限合同缺口不需要）；若要宣称真实站场执行许可，另需真实始发/边界/股道及进路资料，本轮NOT_ESTABLISHED。

### ORD-002：现有专项只检可行性，不能证明换序能力生效

- 文件/行号：tests/ttr_acceptance/test_core.py:101—122；:113—118断言成功、validator通过、目标不优于微型oracle和metadata，不要求输出队列不同于输入，也不要求到达已知可改善队列。
- 最小复现：C025在内存中将BaseSolver.try_reorder替换为恒False，原样执行test_licensed_order_oracle_and_honest_unsupported；测试仍通过，替身被调用438次。原文件未修改。
- 期望：支持P_ORDER的五算法在专用有益fixture上至少给出实际不同的资源队列，并通过独立事件/下游检查；关闭换序路径应使“换序能力”专项失败。
- 实际：现有专项在完全禁用换序时仍成功。该专项本身对其可行性断言没有算错，缺陷是被用作换序能力证据时覆盖不充分。
- 根因：缺少输入/输出资源队列对比及真实候选顺序变化断言；证据为源码和C025，不是HYPOTHESIS。
- 证据：existing_coverage_gap.json、logs/C025.stdout.log、logs/C025.stderr.log；新审计T03/T08以及GA/PSO decoder映射文件提供补充证据，但本轮按任务书不写入既有测试。
- 影响范围：P_ORDER能力回归及版本发布证据，主要是五启发式；不据此否认FCFS/MIP/Hierarchical明确不支持的正确行为。
- 建议：把本轮有益四站fixture、未许可入口反例、故障注入、冻结/取消全状态回滚转为长期回归；保留共享独立检查器对区间两端、实际队列及事件完整性的断言。
- 是否需要真实站场数据：NO（合成宏观能力测试）；不能替代真实站场认证。

## 适用限制，不归为已证明的产品缺陷

五启发式均可在原固定队列初始化失败时提前返回NO_SOLUTION_FOUND，即使已有另一许可队列的独立可行见证。additional_diagnostics.json提供5例，证书明确INITIAL_FIXED_RESOURCE_ORDER_ONLY; P_ORDER_NOT_EXHAUSTED，未冒称全空间不可行；对应capabilities.complete_flexible_search=false。若后续需求要求寻找此类可行初始队列，需新增初始化能力与验收，不能把本轮局部交换成功说成全排列搜索。

审计过程自身限制：BOOT-00规则读取、C001启动器拒绝有部分精确时刻未预先记录；保留NOT_CAPTURED。C001扫描根目录错误、C018辅助括号语法错误、C021导航枚举类选择错误均只涉及新审计脚本，已更正并保留原始日志；没有把它们归类为产品缺陷。Windows大小写不敏感，FINDINGS.md与findings.md为同一新文件，未执行文件重命名。
