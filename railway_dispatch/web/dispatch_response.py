"""Map an admitted dispatch result to the synchronous and SSE response contracts."""

from scheduler_comparison.timetable_metrics import scoped_metric_payload
from web.http_utils import admission_fields, evidence_fields


def dispatch_response(result, original_schedule, *, streaming=False):
    """Map and validate a heavy result before its completed history commit."""
    accident_card = result.get('accident_card', {})
    if hasattr(accident_card, 'model_dump'):
        accident_card = accident_card.model_dump(mode='json')
    evaluation_report = result.get('evaluation_report', {})
    if hasattr(evaluation_report, 'model_dump'):
        evaluation_report = evaluation_report.model_dump(mode='json')
    elif streaming and not isinstance(evaluation_report, dict):
        evaluation_report = {}
    elif hasattr(evaluation_report, '__dict__'):
        evaluation_report = evaluation_report.__dict__
    summary = result.get('natural_language_plan', '')
    response_data = {
        'success': True, 'mode': 'heavy', 'ui_action': 'render_dispatch',
        'accident_card': accident_card, 'chat_message': '调度方案已生成',
        'recognized_scenario': accident_card.get('scene_category', 'unknown') if isinstance(accident_card, dict) else 'unknown',
        'selected_solver': result.get('selected_solver', 'fcfs'),
        'reasoning': result.get('reasoning', ''),
        'llm_summary': summary, 'natural_language_plan': summary,
        'delay_statistics': dict(result.get('dispatch_metrics') or {}),
        'message': result.get('message', ''),
        'computation_time': result.get('computation_time', 0),
        'optimized_schedule': result.get('optimized_schedule', {}),
        'original_schedule': original_schedule,
        'evaluation_report': evaluation_report,
        'comparison_results': result.get('comparison_results'),
        **evidence_fields(result), **admission_fields(result),
    }
    # Preserve the historical field sets of the two transports.
    if not streaming:
        response_data['selected_skill'] = 'dispatch_solve_skill'
        response_data['eval_grade'] = result.get('eval_grade', 'N')
    if streaming or result.get('operations_guide'):
        response_data['operations_guide'] = result.get('operations_guide')
    canonical = scoped_metric_payload(response_data['original_schedule'],
                                     response_data['optimized_schedule'],
                                     response_data.get('validation_result'))
    response_data['delay_statistics'].update(canonical.pop('delay_statistics'))
    response_data.update(canonical)
    return response_data
