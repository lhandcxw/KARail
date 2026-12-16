"""L4 fact payload and bounded checks for generated explanations.

This checks concrete clocks, numbers, train identities, citations and validation
claims. It is not a proof of arbitrary natural-language semantic correctness.
Rejected drafts are replaced with a deterministic account of program facts.
"""
import hashlib
import json
import math
import re


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError):
        return None


def clock(value):
    """Normalize project HH:MM[:SS], retaining hours above 23 if supplied."""
    match = re.fullmatch(r'(\d{1,3}):([0-5]\d)(?::([0-5]\d))?', str(value or ''))
    if not match:
        return None
    return f'{int(match[1]):02d}:{match[2]}:{match[3] or "00"}'


def select_schedule(skill, response):
    candidate = (response.get('optimized_schedule') if isinstance(response, dict)
                 else getattr(response, 'optimized_schedule', None))
    primary = skill.get('optimized_schedule')
    conflict = bool(primary and candidate and primary != candidate)
    return primary or candidate or {}, conflict


def validate_input(schedule, conflict=False, metadata=None):
    """Run the existing project's validator once, before PolicyEngine and LLM."""
    issues = []
    if conflict:
        issues.append('执行结果与求解器响应的时刻表不一致')
    if not isinstance(schedule, dict) or not schedule:
        issues.append('缺少非空优化时刻表')
    else:
        for tid, stops in schedule.items():
            if not isinstance(stops, list) or not stops:
                issues.append(f'{tid}: 缺少停站记录')
                continue
            for stop in stops:
                if not isinstance(stop, dict):
                    issues.append(f'{tid}: 停站记录类型错误')
                    continue
                for key in ('arrival_time', 'departure_time', 'original_arrival', 'original_departure'):
                    if clock(stop.get(key)) is None:
                        issues.append(f'{tid}/{stop.get("station_code", "?")}: {key}缺失或格式错误')
                if not stop.get('station_code') or number(stop.get('delay_seconds')) is None:
                    issues.append(f'{tid}: 站码或非负delay_seconds缺失')
                elif clock(stop.get('departure_time')) and clock(stop.get('original_departure')):
                    def seconds(value):
                        h, m, s = map(int, clock(value).split(':'))
                        return h * 3600 + m * 60 + s
                    expected_delay = max(0, seconds(stop['departure_time']) - seconds(stop['original_departure']))
                    if abs(number(stop['delay_seconds']) - expected_delay) > 1:
                        issues.append(f'{tid}/{stop.get("station_code", "?")}: delay_seconds与出发时刻差不一致')
    if issues:
        return {'status': 'unavailable', 'is_valid': False, 'violated_constraints': [],
                'input_errors': issues, 'warnings': ['未完成项目硬约束验证'], 'metrics': {}}
    try:
        from solver.problem import ProblemSpec
        from solver.contract import time_seconds, SOLVER_CONTRACT_VERSION, parse_injection_floors
        from rules.ttr_validator import validate_ttr
        if not metadata or not metadata.get('problem_spec_snapshot'):
            raise ValueError('缺少权威ProblemSpec快照，旧时刻表检查不能认证完整TTR合同')
        spec = ProblemSpec.from_dict(metadata['problem_spec_snapshot'])
        profile = spec.fingerprint
        if spec.version != SOLVER_CONTRACT_VERSION or profile != metadata.get('constraint_profile_fingerprint'):
            raise ValueError('约束快照版本或指纹不一致')
        # Validate the published rows before reducing them to an event map.
        # Otherwise duplicate/reordered rows or altered original clocks could
        # pass this gate and fail the stricter downstream HTTP metric contract.
        from scheduler_comparison.timetable_metrics import summarize_schedule
        reference = {}
        for event in spec.events:
            row = {'station_code': event.station}
            for side, seconds in (('arrival', event.arrival), ('departure', event.departure)):
                row[side + '_time'] = f'{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'
            reference.setdefault(event.train, []).append(row)
        summarize_schedule(schedule, reference)
        floors = parse_injection_floors(spec, metadata.get('injection_floors', []))
        candidate = {(tid, row['station_code']): [time_seconds(row['arrival_time']), time_seconds(row['departure_time'])]
                     for tid, rows in schedule.items() for row in rows}
        result = validate_ttr(spec, candidate, floors, metadata.get('resource_orders'))
        return {'status': 'checked', 'is_valid': result.valid,
                'violated_constraints': [json.dumps(v,ensure_ascii=False) for v in result.violations],
                'warnings': [], 'input_errors': [], 'metrics': result.objectives,
                'constraint_profile_fingerprint': profile,
                'model_scope': {
                    'constraint_profile_fingerprint': profile,
                    'planned_events': [[e.train, e.station, e.arrival, e.departure] for e in spec.events]},
                'scope': '共同ProblemSpec下的独立宏观TTR检查；非现场认证'}
    except Exception as exc:
        return {'status': 'unavailable', 'is_valid': False, 'violated_constraints': [],
                'input_errors': [f'约束验证调用失败: {type(exc).__name__}: {exc}'],
                'warnings': ['未完成项目硬约束验证'], 'metrics': {}}


def _delay_breakdown(spec, metadata, candidate, runtime_check):
    """Keep optional diagnostics independent of the policy reference."""
    from solver.timetable_diagnostics import total_delay_breakdown

    try:
        total = sum(max(0, candidate[e.key][1] - e.departure) for e in spec.events)
        return total_delay_breakdown(spec, metadata.get("injection_floors"), total, runtime_check=runtime_check)
    except TimeoutError:
        raise
    except Exception as error:
        return {"status": "unavailable", "reason": type(error).__name__}


def _reference_baseline(spec, runtime_check):
    """Return independently checked canonical departures and candidate-independent facts."""
    from solver.problem import Schedule
    from solver.timetable_diagnostics import validated_closure
    from rules.ttr_validator import validate_ttr

    reference, checked = validated_closure(spec, {}, preserve_durations=False, runtime_check=runtime_check)
    if not checked.valid:
        raise ValueError('同约束参照未通过独立宏观约束检查')
    orders = spec.orders()
    planned = {e.key: [e.arrival, e.departure] for e in spec.events}
    original = validate_ttr(spec, Schedule(planned, orders), {}, orders)
    fingerprint = hashlib.sha256(json.dumps(
        [[*key, *times] for key, times in sorted(reference.items())],
        separators=(',', ':')).encode()).hexdigest()
    facts = {
        'reference_schedule_fingerprint': fingerprint,
        'original_plan_compatible': original.valid,
        'reference_max_delay_minutes': checked.objectives['min_max_delay'] / 60,
        'reference_total_delay_minutes': checked.objectives['min_total_delay'] / 60,
        'event_count': len(reference),
        'frozen_departure_count': len({(t, s) for t, s, side, _ in spec.frozen_events if side == 1}),
    }
    return {key: times[1] for key, times in reference.items()}, facts


def _reference_key(spec, profile, floors):
    from solver.contract import parse_injection_floors

    try:
        return profile, tuple(parse_injection_floors(spec, floors).items())
    except (KeyError, TypeError, ValueError):
        # Incomplete diagnostics cannot invalidate the primary reference.
        return None


def quality_reference(schedule, metadata, validation):
    """Reuse one checked baseline per request. Recalculate every candidate delta."""
    unavailable = {'status': 'unavailable', 'is_valid': False}
    if not validation.get('is_valid') or validation.get('status') != 'checked':
        return dict(unavailable, reason='候选硬约束未通过，不计算质量参照')
    try:
        from solver.problem import ProblemSpec
        from solver.contract import SOLVER_CONTRACT_VERSION, time_seconds
        from solver.timetable_diagnostics import breakdown_values
        from railway_agent.request_budget import check_budget, request_memo

        check_budget('质量参照开始')
        spec = ProblemSpec.from_dict(metadata['problem_spec_snapshot'])
        profile = spec.fingerprint
        if (spec.version != SOLVER_CONTRACT_VERSION
                or profile != metadata.get('constraint_profile_fingerprint')
                or profile != validation.get('constraint_profile_fingerprint')):
            raise ValueError('质量参照与候选约束指纹不一致')
        # The profile includes frozen clocks and canonical orders. Both duration
        # policies are computed together and kept in separate fields.
        memo = request_memo()
        floors = metadata.get('injection_floors')
        key = _reference_key(spec, profile, floors) if memo is not None else None
        cached = memo.get('l4_reference') if memo is not None else None
        hit = cached is not None and cached[0] == key
        if hit:
            _, reference, facts, base, propagated = cached
        else:
            reference, facts = _reference_baseline(spec, check_budget)
        candidate = {(tid, row['station_code']):
                     [time_seconds(row['arrival_time']), time_seconds(row['departure_time'])]
                     for tid, rows in schedule.items() for row in rows}
        if candidate.keys() != reference.keys():
            raise ValueError('候选与参照事件集合不一致')
        extra = [max(0, candidate[k][1] - departure) for k, departure in reference.items()]
        if hit:
            total = sum(max(0, candidate[e.key][1] - e.departure) for e in spec.events)
            parts = breakdown_values(base, propagated, total)
        else:
            parts = _delay_breakdown(spec, metadata, candidate, check_budget)
        check_budget('质量参照完成')
        if not hit and key is not None and parts.get('status') == 'checked':
            memo['l4_reference'] = (key, reference, facts, parts['base_seconds'], parts['propagated_seconds'])
        return {'status': 'checked', 'is_valid': True, **facts,
                'constraint_profile_fingerprint': profile,
                'additional_max_delay_minutes': max(extra, default=0) / 60,
                'additional_total_delay_minutes': sum(extra) / 60,
                'total_delay_breakdown': parts,
                'basis': '同一ProblemSpec和规范资源顺序，保留冻结时刻，移除显式延误下限，计算逐节点正出发时刻差',
                'scope': '模型质量比较，非事故因果估计、原图合法性认证或现场实绩'}
    except TimeoutError:
        raise
    except Exception as exc:
        return dict(unavailable, reason=f'质量参照不可用: {type(exc).__name__}: {exc}')


def quality_reference_note(reference):
    if reference.get('status') != 'checked' or not reference.get('is_valid'):
        return ''
    frozen = reference.get('frozen_departure_count')
    boundary = (f'参照保留{frozen}个冻结出发时刻，可能包含本次事件影响。' if frozen else '')
    parts = reference.get('total_delay_breakdown') or {}
    detail = ''
    if parts.get('status') == 'checked':
        change = parts['improvement_seconds']
        comparison = (f"减少{change}秒" if change > 0 else f"增加{-change}秒" if change < 0 else "持平")
        detail = (f"同一冻结边界下，保留计划运行和停站时长的固定顺序基线累计延误为{parts['base_seconds']}秒，"
                  f"显式注入后增加{parts['injection_increment_seconds']}秒。"
                  f"候选累计延误为{parts['candidate_seconds']}秒，相对注入后基线{comparison}。")
    return (f'同约束参照最大出发延误{display(reference["reference_max_delay_minutes"])}分钟。'
            f'{boundary}候选相对参照的新增最大出发延误为{display(reference["additional_max_delay_minutes"])}分钟。'
            '该值取各车各站出发时刻正差的最大值。原图差值包含模型基础调整，不能全部归因于本次事件。'
            '原图不符合当前约束时仍需核对数据与模型口径。' + detail)


def display(value):
    return '待确认' if value is None else f'{value:g}' if isinstance(value, (int, float)) else str(value)


def check_metrics(skill, schedule):
    """Check common L3 metrics against schedule; preserve upstream average basis.

    Upstream paths have different average definitions. Do not silently change
    that research contract here; the supplied average is explicitly identified.
    """
    from scheduler_comparison.timetable_metrics import summarize_schedule
    try:
        summary = summarize_schedule(schedule)
    except (ValueError, TypeError, KeyError) as exc:
        return [f'时刻表指标输入不一致: {exc}']
    expected = {'total_delay_minutes': summary['total_delay_seconds'] / 60,
                'max_delay_minutes': summary['max_delay_seconds'] / 60,
                'fixed_population_avg_max_delay_minutes': summary['fixed_population_avg_max_delay_seconds'] / 60,
                'affected_trains_count': summary['affected_trains_count']}
    return [f'{key}: L3指标与时刻表延误记录不一致（期望{value:g}）'
            for key, value in expected.items() if number(skill.get(key)) is not None
            and abs(float(skill[key]) - value) > (0 if key == 'affected_trains_count' else 0.11)]


def facts_for_prompt(ctx):
    """Only facts actually sent to the explanation model are eligible to quote."""
    facts = {key: ctx.get(key) for key in (
        'scenario_type', 'location', 'solver_name', 'total_delay_minutes',
        'max_delay_minutes', 'avg_delay_minutes', 'affected_trains_count',
        'solving_time', 'high_speed_metrics', 'project_constraints',
        'validation_result', 'policy_decision', 'quality_reference', 'train_adjustments',
        'adjustment_coverage', 'comparison_summary', 'comparison_differences',
        'has_comparison', 'missing_fields', 'metric_basis')}
    # 完整验证记录保留于结果；解释输入只需实际验证结论及诊断。
    # 不重复输入所有未变化列车的逐项零延误统计。
    validation = facts.get('validation_result')
    if isinstance(validation, dict):
        facts['validation_result'] = {key: validation.get(key) for key in (
            'status', 'is_valid', 'violated_constraints', 'warnings', 'input_errors', 'scope')}
    return facts


def render_facts(ctx, admitted=True):
    """Render program facts, never an inferred incident date or train clock."""
    vr = ctx.get('validation_result') or {}
    pd = ctx.get('policy_decision') or {}
    checked = vr.get('status') == 'checked'
    summary = (f'项目求解器{ctx.get("solver_name", "待确认")}：总延误'
               f'{display(ctx.get("total_delay_minutes"))}分钟，最大延误'
               f'{display(ctx.get("max_delay_minutes"))}分钟；求解耗时'
               f'{display(ctx.get("solving_time"))}秒。')
    summary += '总延误为全部停站出发延误之和，最大延误为停站出发延误最大值。'
    fixed=(ctx.get('high_speed_metrics') or {}).get('fixed_population_avg_max_delay_minutes')
    if fixed is not None:summary+=f'固定列车集合平均最大出发延误{display(fixed)}分钟（包含零延误列车）。'
    rate = (ctx.get('high_speed_metrics') or {}).get('on_time_rate')
    summary += f'项目准点率{round(rate * 100, 1):g}%。' if rate is not None else '项目准点率待确认。'
    threshold = (ctx.get('high_speed_metrics') or {}).get('on_time_threshold_seconds')
    if rate is not None and threshold is not None:
        summary += f'准点率按每列最大出发延误不超过{display(threshold)}秒统计。'
    state = ('通过' if vr.get('is_valid') else '未通过') if checked else '未完成'
    summary += f'本次项目程序约束验证{state}，PolicyEngine={pd.get("decision", "待确认")}。'
    note = quality_reference_note(ctx.get('quality_reference') or {})
    if note:
        summary += note
    if not admitted:
        diagnostics = vr.get('input_errors', []) + vr.get('violated_constraints', [])
        diagnostics += ctx.get('missing_fields', [])
        return {'llm_summary': summary + '不生成可行方案解释；交由reflect/replan处理。',
                'natural_language_plan': '', 'comparison_analysis': '',
                'risk_warnings': list(dict.fromkeys(diagnostics + [pd.get('reason', '未通过规则门')])),
                'response_type': 'policy_blocked'}
    rows = ['【项目结果说明】', summary, '【具体调整】']
    for tid, stops in ctx.get('train_adjustments', {}).items():
        for stop in stops:
            rows.append(f'{tid} {stop.get("station_name") or stop["station_code"]}({stop["station_code"]})：'
                        f'到达{display(stop.get("original_arrival"))}→{display(stop.get("adjusted_arrival"))}；'
                        f'出发{display(stop.get("original_departure"))}→{display(stop.get("adjusted_departure"))}；'
                        f'延误{display(stop.get("delay_minutes"))}分钟。')
    coverage = ctx.get('adjustment_coverage') or {}
    if coverage.get('truncated'):
        rows.append(f'仅展示{coverage["shown_trains"]}/{coverage["total_changed_trains"]}列、'
                    f'{coverage["shown_stops"]}/{coverage["total_changed_stops"]}处调整；完整数据以结构化时刻表为准。')
    if not ctx.get('train_adjustments'):
        rows.append('本次时刻表未检出有延误或到发时刻变化的记录。')
    rows += ['【适用边界】', '这是项目数据的方案说明，不是现场调度命令或行车批准；执行前须人工复核。']
    comparison = []
    if ctx.get('has_comparison'):
        for item in ctx.get('comparison_summary', []):
            if item.get('success'):
                comparison.append(f'{item["solver"]}：总延误{display(item.get("total_delay_min"))}分钟，'
                                  f'最大延误{display(item.get("max_delay_min"))}分钟，'
                                  f'耗时{display(item.get("time_s"))}秒'
                                  + ('（本次选中并获准入）' if item.get('is_best')
                                     else '（仅求解成功记录，未独立核验该候选约束）') + '。')
            else:
                comparison.append(f'{item["solver"]}：求解失败，未取得可行候选。')
        selected = next((c for c in ctx['comparison_summary'] if c.get('success') and c.get('is_best')), None)
        if selected:
            for other in ctx['comparison_summary']:
                if not other.get('success') or other is selected:
                    continue
                if all(number(c.get(k)) is not None for c in (selected, other)
                       for k in ('total_delay_min', 'time_s')):
                    delay_diff = selected['total_delay_min'] - other['total_delay_min']
                    time_diff = selected['time_s'] - other['time_s']
                    comparison.append(f'选中方案相较{other["solver"]}：总延误'
                                      f'{"增加" if delay_diff >= 0 else "减少"}{abs(delay_diff):g}分钟，耗时'
                                      f'{"增加" if time_diff >= 0 else "减少"}{abs(time_diff):g}秒。')
        comparison.append('延误与耗时分别比较；未提供的目标函数、最优性证明或其他候选时刻不作推断。')
    return {'llm_summary': summary, 'natural_language_plan': '\n'.join(rows),
            'comparison_analysis': '\n'.join(comparison),
            'risk_warnings': list(vr.get('warnings', [])), 'response_type': 'grounded_fallback'}


def check_draft(draft, ctx):
    """Conservative bounded checks; unsupported or incomplete drafts are rejected."""
    issues = []
    fields = ('llm_summary', 'natural_language_plan', 'comparison_analysis')
    if draft.get('response_type') != 'json':
        issues.append('输出不是完整JSON对象')
    score = number(draft.get('feasibility_score'))
    if score is None or score > 1:
        issues.append('兼容评分字段缺失或超出范围')
    if any(not isinstance(draft.get(key), str) for key in fields):
        issues.append('说明字段不是字符串')
    if not isinstance(draft.get('risk_warnings'), list) or any(
            not isinstance(x, str) for x in draft.get('risk_warnings', [])):
        issues.append('风险字段不是字符串列表')
    if issues:
        return {'passed': False, 'issues': issues, 'scope': '字段与事实一致性检查'}
    text = '\n'.join(draft.get(key, '') for key in fields) + '\n' + '\n'.join(draft['risk_warnings'])
    if not draft.get('natural_language_plan', '').strip():
        issues.append('缺少方案说明')
    if not ctx.get('has_comparison') and draft.get('comparison_analysis', '').strip():
        issues.append('单方案生成了多方案比较')
    if ctx.get('has_comparison') and not draft.get('comparison_analysis', '').strip():
        issues.append('遗漏多方案比较')
    if re.search(r'\d{4}[-年/]\d{1,2}[-月/]\d{1,2}', text):
        issues.append('输入未提供事故日期，不接受生成日期')
    all_facts = json.dumps(facts_for_prompt(ctx), ensure_ascii=False)
    allowed_trains = set(ctx.get('train_adjustments', {}))
    train_pattern = r'(?<![A-Za-z0-9])[GDCTZK]\d{1,5}(?!\d)'
    for tid in re.findall(train_pattern, text):
        if tid not in allowed_trains:
            issues.append(f'车次无本次展示依据: {tid}')
    allowed_codes = {s['station_code'] for stops in ctx.get('train_adjustments', {}).values() for s in stops}
    for code in re.findall(r'(?<=[（(])[A-Z]{3,4}(?=[）)])', text):
        if code not in allowed_codes:
            issues.append(f'站码无依据: {code}')
    station_names = {s['station_code']: s.get('station_name') for stops in ctx.get('train_adjustments', {}).values()
                     for s in stops if s.get('station_name')}
    for name, code in re.findall(r'([\u4e00-\u9fff]{2,15})[（(]([A-Z]{3,4})[）)]', text):
        if code in station_names and not name.endswith(station_names[code]):
            issues.append(f'站名与站码不对应: {name}/{code}')
    for time_value in re.findall(r'(?<!\d)\d{1,3}:[0-5]\d(?::[0-5]\d)?(?!\d)', text):
        if clock(time_value) not in {clock(t) for t in re.findall(r'\d{1,3}:[0-5]\d(?::[0-5]\d)?', all_facts)}:
            issues.append(f'时刻无依据: {time_value}')
    # Enforce train-specific chronology, not merely a global set of clocks.
    plan = draft['natural_language_plan']
    mentions = list(re.finditer(train_pattern, plan))
    for idx, match in enumerate(mentions):
        tid = match.group()
        segment = plan[match.end():mentions[idx + 1].start() if idx + 1 < len(mentions) else len(plan)]
        train_clocks = {clock(s[k]) for s in ctx.get('train_adjustments', {}).get(tid, [])
                        for k in ('original_arrival', 'original_departure', 'adjusted_arrival', 'adjusted_departure')}
        if any(clock(t) not in train_clocks for t in re.findall(r'\d{1,3}:[0-5]\d(?::[0-5]\d)?', segment)):
            issues.append(f'{tid}: 到发时刻与该车次不对应')
        expected_delays = [s['delay_minutes'] for s in ctx.get('train_adjustments', {}).get(tid, [])]
        for value in re.findall(r'延误\s*(\d+(?:\.\d+)?)\s*(?:分钟|分)', segment):
            if not any(abs(float(value) - d) < 0.11 for d in expected_delays):
                issues.append(f'{tid}: 延误量与该车次不对应')
        allowed_pairs = {(clock(s[a]), clock(s[b])) for s in ctx.get('train_adjustments', {}).get(tid, [])
                         for a, b in (('original_arrival', 'adjusted_arrival'),
                                      ('original_departure', 'adjusted_departure'))}
        for a, b in re.findall(r'(\d{1,3}:[0-5]\d(?::[0-5]\d)?)\s*(?:→|->|至)\s*'
                               r'(\d{1,3}:[0-5]\d(?::[0-5]\d)?)', segment):
            if (clock(a), clock(b)) not in allowed_pairs:
                issues.append(f'{tid}: 原始→调整后时刻顺序错误')
    for tid, stops in ctx.get('train_adjustments', {}).items():
        if tid not in plan:
            issues.append(f'遗漏展示车次: {tid}')
        for stop in stops:
            expected = [clock(stop[k]) for k in ('original_arrival', 'adjusted_arrival',
                                                'original_departure', 'adjusted_departure')]
            segments = [plan[m.start():mentions[i + 1].start() if i + 1 < len(mentions) else len(plan)]
                        for i, m in enumerate(mentions) if m.group() == tid]
            if not any(all(t in [clock(v) for v in re.findall(r'\d{1,3}:[0-5]\d(?::[0-5]\d)?', seg)]
                           for t in expected) for seg in segments):
                issues.append(f'{tid}/{stop["station_code"]}: 原始及调整后到发时刻不完整')
    def collect_numbers(value):
        if isinstance(value, dict):
            return [n for v in value.values() for n in collect_numbers(v)]
        if isinstance(value, list):
            return [n for v in value for n in collect_numbers(v)]
        # Signed differences are derived facts; use magnitude for stated units.
        try:
            n = abs(float(value)) if not isinstance(value, bool) else None
            if n is not None and not math.isfinite(n):
                n = None
        except (TypeError, ValueError):
            n = None
        return [] if n is None else [n, round(n, 1), round(n, 2), round(n, 3)]
    allowed_numbers = collect_numbers(facts_for_prompt(ctx))
    for key in ('on_time_rate', 'punctuality_strict'):
        value = (ctx.get('high_speed_metrics') or {}).get(key)
        if value is not None:
            allowed_numbers += [value * 100, round(value * 100, 1)]
    for raw_value in re.findall(r'(\d+(?:\.\d+)?)\s*(?:分钟|分(?!析)|秒|%|％|列)', text):
        if not any(abs(float(raw_value) - x) < 0.001 for x in allowed_numbers):
            issues.append(f'数量或单位值无本次依据: {raw_value}')
    for label, key in (('总延误', 'total_delay_minutes'), ('最大延误', 'max_delay_minutes'),
                       ('平均延误', 'avg_delay_minutes')):
        for value in re.findall(label + r'[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*(?:分钟|分)', draft['llm_summary']):
            expected = ctx.get(key)
            if expected is None or abs(float(value) - expected) > 0.11:
                issues.append(f'{label}与程序结果不一致')
    # Check candidate-labelled metrics, not merely the global set of numbers.
    comparison = draft['comparison_analysis']
    candidates = ctx.get('comparison_summary') or []
    names = {c['solver']: c for c in candidates}
    # A single successful solver can still have one comparison_summary row.
    # Only a declared multi-candidate context renders/requires comparison text.
    if names and ctx.get('has_comparison'):
        pattern = '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        marks = list(re.finditer(pattern, comparison, flags=re.IGNORECASE))
        seen = {m.group().lower() for m in marks}
        for name in names:
            if name.lower() not in seen:
                issues.append(f'比较遗漏候选: {name}')
        for i, mark in enumerate(marks):
            candidate = next(c for n, c in names.items() if n.lower() == mark.group().lower())
            segment = comparison[mark.end():marks[i + 1].start() if i + 1 < len(marks) else len(comparison)]
            # Arithmetic statements use explicitly provided comparison_differences.
            if re.search(r'相较|相比', comparison[max(0, mark.start() - 12):mark.start()]):
                continue
            if not candidate.get('success'):
                if not re.search(r'失败|未取得|未得到|未成功', segment):
                    issues.append(f'{candidate["solver"]}: 失败候选未标明失败')
                continue
            for label, key, unit in (('总延误', 'total_delay_min', r'分钟|分'),
                                     ('最大延误', 'max_delay_min', r'分钟|分'),
                                     ('平均延误', 'avg_delay_min', r'分钟|分'),
                                     ('耗时', 'time_s', '秒')):
                for value in re.findall(label + r'[^\d\n]{0,8}(\d+(?:\.\d+)?)\s*(?:' + unit + ')', segment):
                    expected = candidate.get(key)
                    if expected is None or abs(float(value) - expected) > (0.001 if key == 'time_s' else 0.11):
                        issues.append(f'{candidate["solver"]}: {label}与该候选指标不一致')
    if re.search(r'《|第[一二三四五六七八九十百\d]+条|CTCS.?3标准|技规规定', text):
        issues.append('自由文本新增法规/条号或标准断言，需单独原文复核')
    if re.search(r'可直接执行|立即放行|批准行车|现场安全认证|绝对安全|无任何风险', text):
        issues.append('生成了超出项目验证范围的行车或安全承诺')
    citations = re.findall(r'[A-Z0-9]+-KB-[a-f0-9]+', text)
    allowed_citations = {s['citation_id'] for s in (ctx.get('knowledge_context') or {}).get('sources', [])}
    if any(cid not in allowed_citations for cid in citations):
        issues.append('引用标识无本次检索依据')
    # Explicitly reject a contradictory constraint conclusion.
    if re.search(r'约束[^。\n]{0,15}(?:未通过|不满足)|追踪间隔[^。\n]{0,25}(?:违反|违规)', text):
        if (ctx.get('validation_result') or {}).get('is_valid'):
            issues.append('生成违规断言与程序验证结论冲突')
    return {'passed': not issues, 'issues': list(dict.fromkeys(issues)),
            'draft_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'scope': 'JSON/日期/车次/展示时刻归属与覆盖/数值/引用/校验结论；非全部语义证明'}
