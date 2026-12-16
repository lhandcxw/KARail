"""Web 公共错误策略；领域层保持独立。"""
from config import AppConfig
from flask import request


def json_object(message="请求体必须是JSON对象", *, revision_error=None):
    """Validate the request shape. The service still checks ownership and revision equality."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError(message)
    if revision_error is not None and type(data.get("expected_revision")) is not int:
        # JSON booleans compare equal to integers in Python.
        raise ValueError(revision_error)
    return data


def public_error(error, fallback="请求处理失败"):
    return str(error) if AppConfig.EXPOSE_ERROR_DETAILS else fallback


def evidence_fields(result):
    """仅转发已产生的依据记录，不重新检索或生成引用。"""
    return {key: result[key] for key in
            ("knowledge_context", "knowledge_contexts", "fact_evidence", "tool_results", "planner_tool_evidence", "answer_source")
            if key in result}


def admission_fields(result):
    """保留已有准入记录；缺失字段不补造成功或默认置信度。"""
    fields = {}
    for key in ('policy_decision', 'validation_result', 'explanation_admitted',
                'explanation_validation', 'model_route', 'llm_response_type'):
        if key in result:
            value = result[key]
            fields[key] = value.model_dump(mode='json') if hasattr(value, 'model_dump') else value
    return fields


def has_admission(result):
    """公开调度成功须有三项肯定记录；仅代表项目配置下的准入。"""
    fields = admission_fields(result)
    policy = fields.get('policy_decision')
    validation = fields.get('validation_result')
    return (isinstance(policy, dict) and policy.get('decision') == 'accept'
            and isinstance(validation, dict) and validation.get('is_valid') is True
            and fields.get('explanation_admitted') is True)


def requires_dispatch_admission(result):
    return result.get('mode') not in ('light', 'incomplete', 'dispatch_task')


def chat_rejection(result, *, default_message='处理失败'):
    """Keep diagnostic evidence, never the rejected plan or timetable."""
    if not result.get('success'):
        message = result.get('message', default_message)
    elif requires_dispatch_admission(result) and not has_admission(result):
        message = '本次调度结果未通过完整准入检查'
    else:
        return None
    return dict(message=message, **evidence_fields(result), **admission_fields(result))


def workflow_fields(result):
    """转发工作流已经产生的说明和准入结果，兼容Pydantic领域对象。"""
    fields = {}
    for key in ('natural_language_plan', 'comparison_analysis', 'policy_decision',
                'validation_result', 'explanation_admitted', 'explanation_validation',
                'evaluation_report', 'delay_statistics', 'optimized_schedule'):
        if key in result:
            value = result[key]
            fields[key] = value.model_dump(mode='json') if hasattr(value, 'model_dump') else value
    return fields
