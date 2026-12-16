"""Bounded generated commentary composed with program-owned timetable facts."""
import json
from .l4_grounding import check_draft, render_facts
from .l4_summary_contract import validate_summary


def summary_facts(ctx):
    validation = ctx.get('validation_result') or {}
    policy = ctx.get('policy_decision') or {}
    reference = ctx.get('quality_reference') or {}
    coverage = ctx.get('adjustment_coverage') or {}
    # Numbers and candidate arithmetic are rendered directly by the program.
    # The short interpretation needs statuses/scope, not another copy of tables.
    return {'verified_program_summary': {
                'validation_checked':validation.get('status')=='checked',
                'validation_passed':validation.get('is_valid'),
                'policy_decision':policy.get('decision'),
                'quality_reference_checked':reference.get('status')=='checked',
                'baseline_review':'基准口径与边界条件需要人工复核'},
            'verified_comparison': {'available':bool(ctx.get('has_comparison')),
                                    'details':'候选指标及差值由程序明细呈现'},
            'adjustment_coverage': {'truncated':coverage.get('truncated'),
                                    'details':'展示范围和完整调整范围由程序分别标明'},
            'scope': '项目宏观仿真验证；边界冻结与基准口径需要人工复核；不授权现场执行'}


def parse_summary(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate summary field')
            result[key] = value
        return result
    try:
        parsed = json.loads(raw.strip(), object_pairs_hook=unique)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError, AttributeError):
        return {}


def compose_explanation(draft, ctx):
    contract = validate_summary(draft,
        validation_passed=(ctx.get('validation_result') or {}).get('is_valid'),
        policy_decision=(ctx.get('policy_decision') or {}).get('decision'))
    facts = render_facts(ctx)
    if not contract['passed']:
        return facts, contract
    overview, warnings = draft['overview'], draft['review_points']
    combined = {'response_type': 'json', 'feasibility_score': 1.0}
    combined['llm_summary'] = facts['llm_summary'] + '\n【摘要解读】' + overview
    # Put global commentary before row-level train records. Otherwise the existing
    # chronology parser could attribute a global delay number to the last train.
    combined['natural_language_plan'] = '【方案解读】' + overview + '\n' + facts['natural_language_plan']
    combined['comparison_analysis'] = facts['comparison_analysis']
    combined['risk_warnings'] = list(dict.fromkeys(facts['risk_warnings'] + warnings))
    # Run the existing complete fact/coverage checks on the composed output.
    # No clock/metric/validation checks are removed to accommodate short drafts.
    validation = check_draft(combined, ctx)
    validation['composition'] = 'model_summary_program_details'
    validation['contract'] = contract['contract']
    validation['model_draft_sha256'] = contract['model_draft_sha256']
    if not validation['passed']:
        return facts, validation
    combined['response_type'] = 'grounded_summary'
    return combined, validation
