"""Pure validation of the model-only L4 commentary, before program composition.

The JSON shape remains l4_compact_summary_v1. Checks are bounded rejection
rules, not a proof of arbitrary natural-language semantics. Domain facts and
publication authority belong to their existing program services.
"""
import hashlib
import re
import unicodedata


CONTRACT = 'l4_compact_summary_v1'


def validate_summary(draft, *, validation_passed, policy_decision):
    """Return a receipt without importing models, solvers, storage or HTTP."""
    issues = []
    if not isinstance(draft, dict) or set(draft) != {'overview', 'review_points'}:
        issues.append('摘要须为仅含overview/review_points的完整JSON对象')
    overview = draft.get('overview') if isinstance(draft, dict) else None
    points = draft.get('review_points') if isinstance(draft, dict) else None
    if not isinstance(overview, str) or not overview.strip() or len(overview) > 180:
        issues.append('overview须为不超过180字符的非空摘要')
    if not isinstance(points, list) or len(points) > 3 or any(
            not isinstance(item, str) or not item.strip() or len(item) > 60 for item in points):
        issues.append('复核要点须为最多3条、每条最多60字符的非空字符串')
    receipt = {'passed': False, 'issues': issues, 'contract': CONTRACT,
               'scope': '模型摘要形状/定量信息/声明边界的有界检查；非全部语义证明'}
    if issues:
        return receipt

    original = overview + '\n' + '\n'.join(points)
    text = unicodedata.normalize('NFKC', original)
    receipt['model_draft_sha256'] = hashlib.sha256(original.encode('utf-8')).hexdigest()
    # Apply the existing numeric-free prompt to commentary only. A number can
    # occur in real facts yet be assigned to the wrong metric by free text.
    # L1–L4 are existing stage names, not quantities. Other digits, including
    # train IDs/clocks, still belong to the program-rendered detail section.
    quantitative_text = re.sub(r'(?<![A-Za-z0-9_])L[1-4](?![A-Za-z0-9_])', '', text)
    if re.search(r'\d|[%％]|[零〇一二三四五六七八九十百千万亿两半]+\s*'
                 r'(?:分钟|小时|秒|列车|列|站点|处|成)|百分之|千分之', quantitative_text):
        issues.append('摘要不得生成定量信息；指标、时刻及比较由程序明细提供')
    if re.search(r'基准.{0,12}(?:不?兼容|合法)|(?:兼容|合法).{0,4}基准|求解器.{0,8}兼容', text):
        issues.append('摘要新增基准或求解器兼容性结论，未提供对应准入事实')
    if re.search(r'最优|导致|引发|造成|归因', text):
        issues.append('摘要新增最优性或因果归因，须单独论证')
    # Retain legitimate negative scope notices, e.g. "不得直接发布".
    authority_text = re.sub(
        r'(?:不可|不能|不得|不应|不允许|不授权|禁止)[^。；，\n]{0,8}'
        r'(?:现场调度|现场执行|执行现场|放行|发布|提交)', '', text)
    if re.search(r'(?:已|已经|现已|完成|成功)[^。；，\n待需须未前后]{0,12}(?:发布|提交|批准|确认)|'
                 r'(?:无需|无须|不必|不用|免于)[^。；\n]{0,8}(?:人工|调度员|人员)'
                 r'[^。；\n]{0,8}(?:确认|复核|审批)|'
                 r'(?:可|直接|立即)[^。；\n]{0,8}(?:现场调度|现场执行|执行现场|放行|发布|提交)|'
                 r'批准行车|现场安全认证|绝对安全|无任何风险', authority_text):
        issues.append('摘要不得声明已提交发布、免除人工确认或授权现场执行')
    if validation_passed and re.search(
            r'约束[^。；\n]{0,15}(?:未通过|不满足|不符合|违反)|'
            r'(?:未通过|不满足|不符合|未能通过|没有通过)[^。；\n]{0,15}约束|'
            r'追踪间隔[^。；\n]{0,25}(?:违反|违规)', text):
        issues.append('摘要约束结论与本次程序验证冲突')
    if policy_decision == 'accept' and re.search(
            r'PolicyEngine[^。；\n]{0,12}(?:拒绝|不接受|未接受)|'
            r'(?:未通过|没有通过)[^。；\n]{0,8}(?:规则门|准入)', text, re.IGNORECASE):
        issues.append('摘要准入结论与本次PolicyEngine决定冲突')
    receipt['passed'] = not issues
    return receipt
