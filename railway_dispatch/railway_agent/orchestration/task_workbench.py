"""Project the owned task and the human actions available at its current revision."""
from harness.contracts import TaskConflict


def read_workbench(service, owner, task_id, *, after):
    task = service.describe_task(service.store.read(owner, task_id))
    events = service.store.events(owner, task_id, after=after)
    commands = service.command_history(owner, task_id)
    if service.store.read(owner, task_id)['revision'] != task['revision']:
        raise TaskConflict('读取任务工作台时状态已变化，请刷新')
    return {'task': _task_view(task), 'events': events, 'commands': commands,
            'next_cursor': events[-1]['seq'] if events else after,
            **_controls(task, commands)}


def _task_view(task):
    summary = task['summary']
    return {**{key: task[key] for key in ('id', 'state', 'revision', 'input_version')},
            'optimization_objective': task['request'].get('optimization_objective'),
            'summary': {key: summary.get(key) for key in
                        ('reason', 'error', 'candidate_sha256', 'committed_version')}}


def _controls(task, commands):
    state = task['state']
    summary = task['summary']
    busy = any(command['state'] in ('queued', 'running') for command in commands)
    terminal = state in ('completed', 'terminated')
    candidate = state in ('awaiting_confirmation', 'completed')
    queue_review = task['queue_review_required']
    correction = task.get('pending_correction')

    input_action = None
    if task['input_revision_supported'] and not (correction or busy):
        if state == 'running':
            input_action = 'correct'
        elif state in ('needs_input', 'needs_manual', 'awaiting_confirmation'):
            input_action = 'revise'

    actions = {
        'queue': ('review' if queue_review else 'activate') if state == 'queued' else None,
        'input': input_action,
        'stop': not terminal,
        'recovery': state == 'recovery_pending' and not busy,
        'manual': state in ('needs_manual', 'awaiting_confirmation') and not busy,
        'confirm': state == 'awaiting_confirmation' and not busy,
        'sync_receipt': state == 'completed' and not busy and
            (summary.get('checkpoint_commit_ack') or {}).get('recorded') is not True,
        'candidate': candidate and not busy,
        'diagram': candidate,
        'handoff': state in ('needs_manual', 'recovery_pending', 'awaiting_confirmation', 'completed'),
        'show_handoff': state == 'needs_manual',
        'retry_commands': [command['id'] for command in commands
                           if command['state'] == 'interrupted' and not (terminal or busy)],
    }
    if correction:
        notice = '纠正已保存，等待旧执行退出：' + correction['request']['user_input']
    elif busy:
        notice = '后台命令处理中。完成后可查看结果及后续操作。'
    else:
        notice = {
            'needs_input': '等待人工补充任务输入。',
            'needs_manual': '等待人工接管。请核对自动流程诊断，再提交完整时刻表。',
            'recovery_pending': '等待人工核对检查点恢复摘要。',
            'awaiting_confirmation': '候选已通过后端核验，等待人工确认提交有效图。',
            'stop_requested': '已登记终止，等待当前执行退出。',
        }.get(state)
        if queue_review:
            notice = '等待人工核对服务重启前的排队任务。'
    return {'actions': actions, 'operator_notice': notice}
