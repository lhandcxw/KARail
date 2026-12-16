# 应急处置索引 (v2.4 — 精简为索引)

> **定位**: 应急处置内容的目录索引。详细操作程序已结构化存储在 `operations/` 目录的143个JSON文件中。
> **使用**: L1故障映射优先使用 `operations/` JSON（结构化、可精确匹配fault_type）；本文件仅作兜底的目录索引。
> **v2.4变更**: 原36KB重复内容已移除（与operations/重复），替换为索引+使用指南。

---

## 应急处置类别索引

| 类别 | 目录 | 场景数 | 检索方式 |
|------|------|:-----:|---------|
| 自然灾害 | `operations/1-自然灾害/` | 14 | fault_type关键词匹配 |
| 设备故障行车 | `operations/2-设备故障行车/` | 84 | fault_type+设备类型匹配 |
| 非正常行车 | `operations/3-非正常行车/` | 16 | scene_category匹配 |
| 救援组织 | `operations/4-救援组织/` | 9 | fault_type="救援"匹配 |
| 其他 | `operations/5-其他/` | 20 | 关键词匹配 |

## 核心应急处置原则（跨场景通用）

1. **安全第一**: 任何情况下优先保证列车运行安全
2. **先通后复**: 优先恢复线路通行能力，再组织故障修复
3. **信息确认**: 接到报警/报告后，先确认信息来源和准确性
4. **分级响应**: 根据影响范围和严重程度分级启动应急预案
5. **逐级上报**: 重大事件按规定逐级上报至集团公司调度所

## 检索方式

L1故障映射使用 `ThreeStageRetriever._lookup_fault_procedure()`:
- 输入: fault_type（如"大风"、"CTC故障"）
- 匹配: `FAULT_PROCEDURE_MAP` 精确+模糊匹配
- 输出: 对应的operations/ JSON场景key → 分步操作流程

## 技术说明

143个JSON文件使用统一的scene结构（scene_id/scene_name/category/basis/keywords/key_notes/operations），
相比markdown文本具有更好的检索精度和字段级过滤能力。
