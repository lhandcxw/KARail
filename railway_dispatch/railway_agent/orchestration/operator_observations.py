"""Bounded operator read models. No planning, execution or admission changes."""
from dataclasses import asdict
import hashlib

from harness.contracts import ExecutionIdentity, TaskConflict
from harness.json_preview import canonical_json
from .codec import CODEC_VERSION
from .execution_checkpoints import DISPATCH_CHECKPOINT


def _text(value, limit=400):
    return value[:limit] if isinstance(value, str) else None


def task_diagnosis_context(task):
    labels = {'queued': '排队等待', 'running': '执行中', 'stop_requested': '等待当前执行停止',
        'recovery_pending': '待核对恢复', 'needs_input': '等待补充事实', 'needs_manual': '等待人工处理',
        'awaiting_confirmation': '等待人工确认', 'completed': '已完成', 'terminated': '已终止'}
    error = task.get('summary', {}).get('error')
    return {'task_status_label': labels.get(task['state'], task['state']),
        'execution_error': _text(error),
        'execution_error_truncated': isinstance(error, str) and len(error) > 400}


def recovery_summary(task, review):
    """Format the host's recovery choice; never derive a resume decision here."""
    context = task_diagnosis_context(task)
    lines = ['当前任务状态：' + context['task_status_label']]
    if context['execution_error']:
        lines.append('任务台账记录的执行异常：' + context['execution_error'])
    lines.extend('检查点记录的异常：' + _text(error) for error in review['errors'][:3] if isinstance(error, str))
    lines.append('已保存阶段：' + ('、'.join(review['persisted_stages']) or '未记录'))
    if review['resume_allowed']:
        lines.append('后端恢复节点：' + review['expected_next_stage'])
        lines.append('核对摘要后，可显式继续。')
    else:
        if review.get('recovery_block_reason'):
            lines.append(review['recovery_block_reason'])
        lines.append('当前摘要未提供继续入口。')
    return dict(review, **context, display_text='\n'.join(lines))


def _preview(values):
    values = values if isinstance(values, list) else []
    return {'items': [_text(value, 240) for value in values[:3]], 'total': len(values),
            'omitted': len(values) > 3 or any(isinstance(value, str) and len(value) > 240 for value in values[:3])}


def validation_summary(value):
    if not isinstance(value, dict):
        return None
    violations, errors = _preview(value.get('violated_constraints')), _preview(value.get('input_errors'))
    return {'is_valid': value.get('is_valid'), 'status': _text(value.get('status'), 80),
            'violation_preview': violations['items'], 'violations_total': violations['total'],
            'input_error_preview': errors['items'], 'input_errors_total': errors['total'],
            'details_omitted': violations['omitted'] or errors['omitted'] or bool(value.get('metrics'))}


def policy_summary(value):
    if not isinstance(value, dict):
        return None
    return {'decision': _text(value.get('decision'), 80), 'reason': _text(value.get('reason'))}


def command_receipt(row):
    """Fixed-field projection; full payload/result remain in the owned ledger."""
    result = row.get('result') or {}
    item = {key: row[key] for key in ('id', 'kind', 'state', 'revision', 'created', 'updated')}
    item['projection'] = 'karail_command_receipt_v1'
    proposal = result.get('proposal')
    if isinstance(proposal, dict):
        summary = proposal.get('summary') or {}
        item['result'] = {'proposal': {'proposal_id': _text(proposal.get('proposal_id'), 100),
            'state': _text(proposal.get('state'), 80), 'summary': {
                'producer': _text(summary.get('producer'), 80),
                'validation_result': validation_summary(summary.get('validation_result')),
                'policy_decision': policy_summary(summary.get('policy_decision'))}}}
    elif isinstance(result.get('task'), dict):
        item['result'] = {'task': {key: result['task'].get(key) for key in ('id', 'state', 'revision')}}
    else:
        item['result'] = {key: _text(result.get(key)) for key in ('message', 'error_type') if key in result}
        if isinstance(result.get('retry_required'), bool):
            item['result']['retry_required'] = result['retry_required']
    return item


def _stage(record, name):
    if record is None:
        return {}
    if (record.get('codec_version') != CODEC_VERSION or record.get('stage') != name
            or not isinstance(record.get('payload'), dict)):
        raise ValueError('诊断阶段记录的序列化契约不受支持')
    return record['payload']


def _attempt(record, number, *, terminal=False):
    l2 = _stage(record.get('L2'), 'L2')
    l3 = _stage(record.get('L3'), 'L3')
    l4 = _stage(record.get('L4'), 'L4')
    skill, solver = l3.get('skill_execution_result') or {}, l3.get('solver_response') or {}
    feedback = record.get('feedback') or l4.get('rollback_feedback') or {}
    planned = l2.get('planner_decision', {}).get('recommended_solvers', [])
    return {'round': number, 'stage': 'terminal_L3' if terminal else 'L3',
        'planned_solvers': [_text(row.get('solver'), 80) for row in planned[:8]],
        'planned_solvers_omitted': len(planned) > 8,
        'reported_solver': _text(skill.get('scheduler_name') or skill.get('skill_name'), 80),
        'success': skill.get('success'), 'error': _text(skill.get('error') or solver.get('error')),
        'validation': validation_summary(l4.get('validation_result')),
        'policy': policy_summary(l4.get('policy_decision')),
        'feedback': {key: _text(feedback.get(key)) for key in ('failure_type', 'action', 'rollback_reason')},
        'suggested_fixes': _preview(feedback.get('suggested_fixes'))}


def handoff_summary(state):
    control, outputs = state.get('dispatch', {}), state.get('outputs', {})
    history = control.get('history', [])
    attempts = [_attempt(record, index + 1) for index, record in enumerate(history) if index >= len(history) - 6]
    terminal = _attempt({'L3': outputs['terminal_L3'], 'L4': outputs.get('terminal_L4')},
        None, terminal=True) if outputs.get('terminal_L3') else None
    feedback = control.get('previous_feedback') or {}
    reason = _text(control.get('reason') or (terminal or {}).get('error') or
        ((terminal or {}).get('policy') or {}).get('reason') or feedback.get('rollback_reason'))
    source_status = control.get('status')
    headline = '自动流程未形成准入候选，等待人工处理' if source_status == 'needs_manual' else '已记录的自动流程诊断'
    lines = [headline]
    if reason:
        lines.append('原因：' + reason)
    lines.append('已记录规划轮次：' + str(len(history)))
    for row in attempts + ([terminal] if terminal else []):
        label = '终局回退' if row['round'] is None else '第' + str(row['round']) + '轮'
        lines.append(label + '；规划选择=' + '、'.join(name for name in row['planned_solvers'] if name) +
            '；执行报告求解器=' + (row['reported_solver'] or '未记录') +
            '；success=' + str(row['success']) + '；PolicyEngine=' + ((row['policy'] or {}).get('decision') or '未记录'))
        for value in (row['error'], row['feedback']['rollback_reason']):
            if value:
                lines.append('  ' + value)
        if row['feedback']['action']:
            lines.append('  已记录反馈动作：' + row['feedback']['action'])
        if row['suggested_fixes']['items']:
            lines.append('  已记录建议：' + '；'.join(value for value in row['suggested_fixes']['items'] if value))
    return {'contract_version': 'karail_handoff_summary_v1', 'status': 'recorded' if state else 'not_recorded',
        'source_status': source_status, 'headline': headline if state else '未记录自动执行检查点',
        'reason': reason, 'display_text': '\n'.join(lines) if state else '未记录自动执行检查点，不能据此判断求解失败。',
        'failure_stage': _text(control.get('failure_stage'), 80),
        'attempts_total': len(history), 'attempts_omitted': max(0, len(history) - 6),
        'attempts': attempts, 'terminal': terminal,
        'recorded_artifacts': {name: name in outputs for name in ('L1', 'snapshot', 'L2', 'L3', 'L4')}}


def read_handoff(tasks, root, owner, task_id, *, run_id=None, full=False):
    """Current or explicitly owned historical automatic evidence, without replay."""
    from .dispatch_graph import inspect_dispatch_evidence
    task = tasks.read(owner, task_id)
    # Filter before LIMIT, so many later manual runs cannot hide an older
    # automatic source or cause their full timetable payloads to be decoded.
    runs = tasks.run_history(owner, task_id, run_id=run_id,
        request_kind='dispatch' if run_id is None else None, limit=1)
    eligible = [row for row in runs if isinstance(row['request'], dict)
        and row['request'].get('manual_proposal') is None and 'rolling_request' not in row['request']]
    if run_id is not None and not eligible:
        raise ValueError('该执行不是自动调度诊断来源')
    selected = eligible[0] if eligible else None
    identity = ExecutionIdentity(selected['id'], task_id, selected['input_version'], selected['workspace_version']) if selected else None
    state = inspect_dispatch_evidence(root / DISPATCH_CHECKPOINT, identity) if identity else {}
    latest = tasks.read(owner, task_id)
    if (latest['revision'], latest['run_id']) != (task['revision'], task['run_id']):
        raise TaskConflict('读取人工交接诊断期间任务已变化，请刷新')
    result = {'task_id': task_id, 'task_revision': task['revision'], 'task_state': task['state'],
        'source_identity': asdict(identity) if identity else None,
        'historical': identity is not None and identity.run_id != task['run_id'],
        'source_sha256': hashlib.sha256(canonical_json(state).encode('utf-8')).hexdigest(),
        'source_workflow_contract': state.get('workflow_contract'), 'read_only': True}
    if full:
        return dict(result, state=state)
    summary = handoff_summary(state)
    context = task_diagnosis_context(task)
    lines = ['当前任务状态：' + context['task_status_label']]
    if result['historical']:
        lines.append('以下为历史自动阶段记录，输入版本：' + identity.input_version)
    if context['execution_error']:
        lines.append('当前任务台账记录的执行异常：' + context['execution_error'])
    summary['display_text'] = '\n'.join(lines + [summary['display_text']])
    return dict(result, **context, **summary)
