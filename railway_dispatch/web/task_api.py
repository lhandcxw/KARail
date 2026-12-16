"""Owned task/event queries and explicit stop; no model launch or graph approval."""
from flask import g, jsonify, request, url_for
from functools import wraps

from harness.contracts import TaskConflict
from web.dispatch_service import get_dispatch_service
from web.http_utils import json_object


def _receipt(row, task_id):
    from railway_agent.orchestration.operator_observations import command_receipt
    result=command_receipt(row)
    result['detail_url']=url_for('dispatch_command_detail',task_id=task_id,command_id=row['id'])
    return result


def _command(handler):
    @wraps(handler)
    def invoke(*args,**kwargs):
        from harness.ownership import WorkspaceBusy
        try:
            return handler(*args, **kwargs)
        except KeyError:
            return jsonify(success=False, message='任务或会话不存在或不属于当前客户端'), 404
        except (TaskConflict, WorkspaceBusy) as error:
            return jsonify(success=False, message=str(error)), 409
        except (ValueError, TypeError) as error:
            return jsonify(success=False, message=str(error)), 400
    return invoke


def _queued_command(row, task_id):
    receipt = _receipt(row, task_id)
    return jsonify(success=True, command=receipt, command_url=receipt['detail_url']), 202


def register_task_routes(app, *, service_factory=get_dispatch_service):
    _register_candidates(app, service_factory)
    _register_recovery(app, service_factory)
    _register_manual(app, service_factory)
    _register_commands(app, service_factory)
    _register_queue(app, service_factory)
    _register_observations(app, service_factory)
    _register_execution(app, service_factory)


def _register_candidates(app, service):
    @app.post('/api/dispatch/tasks')
    @_command
    def create_dispatch_task():
        data = json_object('请求体必须是JSON对象')
        task=service().submit(g.chat_owner,data.get('session_id'),data.get('request_key'),data.get('user_input'),
                              objective=data.get('optimization_objective'))
        return jsonify(success=True,task=task),202

    @app.get('/api/dispatch/tasks/<task_id>/candidate')
    @_command
    def dispatch_candidate(task_id):
        from railway_agent.orchestration.candidate_records import public_candidate
        record=service().candidate_record(g.chat_owner,task_id)
        return jsonify(success=True,candidate=public_candidate(record['candidate']),task=record['task'])

    @app.get('/api/dispatch/tasks/<task_id>/candidate-view')
    @_command
    def dispatch_candidate_view(task_id):
        from visualization.timetable_view import build_timetable_view
        record=service().candidate_record(g.chat_owner,task_id)
        task,candidate=record['task'],record['candidate']
        workspace=service().workspace(task['workspace_id'])
        prior=workspace.read(task['workspace_version'])
        original=prior['payload'].get('last_optimized_schedule') or {
            row['train_id']:row['schedule']['stops'] for row in prior['baseline']['trains']}
        diagram=build_timetable_view(original,candidate['l3_result']['skill_execution_result']['optimized_schedule'])
        return jsonify(success=True,diagram_view=diagram,task_revision=task['revision'],
            candidate_sha256=task['summary']['candidate_sha256'],reference_basis='task_input_workspace',
            reference_version=task['workspace_version'],committed_version=task['summary'].get('committed_version'),
            currently_effective=task['summary'].get('committed_version')==workspace.read()['version'])

    @app.post('/api/dispatch/tasks/<task_id>/confirm')
    @_command
    def confirm_dispatch_task(task_id):
        data = json_object('确认命令须为JSON对象', revision_error='确认命令缺少任务修订号')
        action = data.get('action', 'confirm')
        if action == 'sync_receipt':
            result = service().sync_confirmation(g.chat_owner, task_id, expected_revision=data['expected_revision'])
        elif action == 'confirm':
            result=service().confirm(g.chat_owner,task_id,expected_revision=data['expected_revision'],
                candidate_sha256=data.get('candidate_sha256'),command_key=data.get('command_key'))
        else:
            raise ValueError('不支持的确认操作')
        return jsonify(success=True,workspace_version=result['version'],checkpoint_acknowledged=result['checkpoint_acknowledged'])


def _register_recovery(app, service):
    @app.get('/api/dispatch/tasks/<task_id>/recovery')
    @_command
    def dispatch_recovery(task_id):
        return jsonify(success=True,recovery=service().recovery(g.chat_owner,task_id))

    @app.get('/api/dispatch/tasks/<task_id>/handoff')
    @_command
    def dispatch_handoff(task_id):
        result=service().handoff(g.chat_owner,task_id)
        identity=result['source_identity']
        result['source_url']=url_for('dispatch_handoff_source',task_id=task_id,run_id=identity['run_id']) if identity else None
        return jsonify(success=True,handoff=result)

    @app.get('/api/dispatch/tasks/<task_id>/handoff/source')
    @_command
    def dispatch_handoff_source(task_id):
        return jsonify(success=True,source=service().handoff(g.chat_owner,task_id,
            run_id=request.args.get('run_id'),full=True))

    @app.post('/api/dispatch/tasks/<task_id>/revise')
    @_command
    def revise_dispatch_task(task_id):
        message = '修订命令须提供任务修订号与user_input原文'
        data = json_object(message, revision_error=message)
        options={'objective':data['optimization_objective']} if 'optimization_objective' in data else {}
        return jsonify(success=True,task=service().revise(g.chat_owner,task_id,
            expected_revision=data['expected_revision'],user_input=data.get('user_input'),**options))

    @app.post('/api/dispatch/tasks/<task_id>/correct')
    @_command
    def correct_running_task(task_id):
        message = '纠正命令须提供任务修订号及原文'
        data = json_object(message, revision_error=message)
        options={'objective':data['optimization_objective']} if 'optimization_objective' in data else {}
        return jsonify(success=True,task=service().correct(g.chat_owner,task_id,
            expected_revision=data['expected_revision'],user_input=data.get('user_input'),
            command_key=data.get('command_key'),**options)),202


def _register_manual(app, service):
    @app.get('/api/dispatch/tasks/<task_id>/manual-template')
    @_command
    def manual_timetable_template(task_id):
        return jsonify(success=True,**service().manual_template(g.chat_owner,task_id))

    @app.post('/api/dispatch/tasks/<task_id>/manual-proposals')
    @_command
    def submit_manual_timetable(task_id):
        data = json_object('人工方案须为JSON对象')
        result=service().queue_command(g.chat_owner,task_id,'manual',expected_revision=data.get('expected_revision'),
            command_key=data.get('command_key'),proposal=data.get('proposal'))
        return _queued_command(result, task_id)

    @app.get('/api/dispatch/tasks/<task_id>/manual-proposals')
    @_command
    def manual_timetable_attempts(task_id):
        proposals = service().manual_attempts(g.chat_owner, task_id)
        return jsonify(success=True, proposals=[dict(row, can_continue=row['state'] == 'validating') for row in proposals])


def _register_commands(app, service):
    @app.post('/api/dispatch/tasks/<task_id>/resume')
    @_command
    def resume_dispatch_task(task_id):
        data = json_object('恢复命令须为JSON对象', revision_error='请核对恢复摘要及修订号')
        result=service().queue_command(g.chat_owner,task_id,'resume',expected_revision=data['expected_revision'],
                              command_key=data.get('command_key'),
                              expected_next_stage=data.get('expected_next_stage'))
        return _queued_command(result, task_id)

    @app.get('/api/dispatch/tasks/<task_id>/commands')
    @_command
    def dispatch_command_list(task_id):
        rows=service().command_history(g.chat_owner,task_id)
        return jsonify(success=True,commands=[_receipt(row,task_id) for row in rows])

    @app.get('/api/dispatch/tasks/<task_id>/workbench')
    @_command
    def dispatch_workbench(task_id):
        from railway_agent.orchestration.task_workbench import read_workbench

        view = read_workbench(service(), g.chat_owner, task_id, after=int(request.args.get('after', '0')))
        view['commands'] = [_receipt(row, task_id) for row in view['commands']]
        return jsonify(success=True, **view)

    @app.get('/api/dispatch/tasks/<task_id>/commands/<command_id>')
    @_command
    def dispatch_command_detail(task_id,command_id):
        return jsonify(success=True,command=service().command_detail(g.chat_owner,task_id,command_id))

    @app.post('/api/dispatch/tasks/<task_id>/commands/<command_id>/retry')
    @_command
    def retry_dispatch_command(task_id,command_id):
        data = json_object('继续命令须为JSON对象')
        row=service().retry_command(g.chat_owner,task_id,command_id,
            command_revision=data.get('expected_command_revision'),task_revision=data.get('expected_task_revision'))
        return jsonify(success=True,command=_receipt(row,task_id)),202


def _register_queue(app, service):
    @app.get('/api/dispatch/tasks')
    def dispatch_tasks():
        tasks = service().refresh(g.chat_owner, request.args.get('session_id'),
                                  ids_only=request.args.get('view') == 'workbench')
        return jsonify(success=True, tasks=tasks)

    @app.post('/api/dispatch/tasks/<task_id>/activate')
    @_command
    def activate_dispatch_task(task_id):
        data = json_object('排队启动命令须为JSON对象')
        return jsonify(success=True,task=service().activate(g.chat_owner,task_id,
            expected_revision=data.get('expected_revision'),review_token=data.get('review_token'))),202

    @app.get('/api/dispatch/tasks/<task_id>/queue-review')
    @_command
    def queue_review(task_id):
        return jsonify(success=True,review=service().queue_review(g.chat_owner,task_id))


def _register_observations(app, service):
    @app.get('/api/dispatch/tasks/<task_id>')
    def dispatch_task(task_id):
        dispatcher = service()
        try:
            task = dispatcher.store.read(g.chat_owner, task_id)
        except KeyError:
            return jsonify(success=False, message='任务不存在或不属于当前客户端'), 404
        return jsonify(success=True, task=dispatcher.describe_task(task))

    @app.get('/api/dispatch/tasks/<task_id>/events')
    def dispatch_task_events(task_id):
        try:
            after = int(request.args.get('after', '0'))
            events = service().store.events(g.chat_owner, task_id, after=after)
        except KeyError:
            return jsonify(success=False, message='任务不存在或不属于当前客户端'), 404
        except ValueError:
            return jsonify(success=False, message='无效事件游标'), 400
        return jsonify(success=True, events=events, next_cursor=events[-1]['seq'] if events else after)

    @app.get('/api/dispatch/tasks/<task_id>/inputs')
    @_command
    def dispatch_inputs(task_id):
        return jsonify(success=True,inputs=service().store.inputs(g.chat_owner,task_id))

    @app.get('/api/dispatch/tasks/<task_id>/usage')
    @_command
    def model_usage(task_id):
        return jsonify(success=True,usage=service().store.model_usage(g.chat_owner,task_id))

    @app.get('/api/dispatch/tasks/<task_id>/tools')
    @_command
    def tool_audit(task_id):
        return jsonify(success=True,audit=service().store.tool_audit(g.chat_owner,task_id))

    @app.get('/api/dispatch/tasks/<task_id>/memory')
    @_command
    def used_memory(task_id):
        return jsonify(success=True,memory=service().used_memory(g.chat_owner,task_id))

    @app.post('/api/dispatch/tasks/<task_id>/memory/search')
    @_command
    def search_task_memory(task_id):
        data = json_object('记忆检索请求须为JSON对象')
        return jsonify(success=True,preview_only=True,memory=service().memory_context(g.chat_owner,task_id,query=data.get('query')))


def _register_execution(app, service):
    @app.post('/api/dispatch/tasks/<task_id>/stop')
    def stop_dispatch_task(task_id):
        dispatcher = service()
        try:
            dispatcher.stop(g.chat_owner,task_id)
            task = dispatcher.store.read(g.chat_owner, task_id)
        except KeyError:
            return jsonify(success=False, message='任务不存在或不属于当前客户端'), 404
        except TaskConflict as error:
            return jsonify(success=False, message=str(error)), 409
        return jsonify(success=True, task=task,
                       message='停止请求已登记；运行中的任务退出后才释放执行位置')

    @app.get('/api/dispatch/tasks/<task_id>/execution')
    def dispatch_execution(task_id):
        try:
            task, checkpoint, view = service().execution(g.chat_owner, task_id)
        except KeyError:
            return jsonify(success=False, message='任务不存在或不属于当前客户端'), 404
        except TaskConflict as error:
            return jsonify(success=False, message=str(error)), 409
        except ImportError:
            return jsonify(success=False, message='当前解释器未启用LangGraph检查点读取'), 503
        except ValueError:
            return jsonify(success=False, message='执行版本不匹配，需要核对迁移'), 409
        if checkpoint is None:
            return jsonify(success=True, available=False, message='任务尚未开始执行')
        return jsonify(success=True, available=bool(view.state), execution={
            'task_state':task['state'],'execution_done':view.execution_done,
            'identity': view.state.get('identity'), 'workflow_contract':view.state.get('workflow_contract'),
            'persisted_stages':list(view.state.get('outputs',{})), 'next_nodes':list(view.next_nodes),
            'interrupts':list(view.interrupts), 'errors':list(view.errors),
            'dispatch':view.state.get('dispatch',{}).get('status')})
