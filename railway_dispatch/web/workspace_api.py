"""HTTP adapter for the shared persistent effective timetable."""
from functools import wraps
from flask import g, jsonify

from harness.ownership import WorkspaceBusy
from harness.contracts import TaskConflict
from solver.rolling_horizon import ScheduleState, DiagramStore
from web.dispatch_service import get_dispatch_service
from web.http_utils import json_object, public_error


def _active_delays(state):
    return {tid:{sc:sec for sc,sec in rows.items() if sec>0}
            for tid,rows in state.accumulated_delays.items() if any(sec>0 for sec in rows.values())}


def register_rolling_horizon_routes(app, *, service_factory=get_dispatch_service):
    def workspace():
        return service_factory().workspace()

    def require_current_workspace(task):
        if task['workspace_id'] != workspace().id:
            raise TaskConflict('任务属于其他服务日工作区')

    def guarded(handler):
        @wraps(handler)
        def invoke(*args,**kwargs):
            try:
                return handler(*args,**kwargs)
            except (WorkspaceBusy,TaskConflict) as error:
                return jsonify(success=False,state_committed=False,message=str(error)),409
            except KeyError:
                return jsonify(success=False,message='任务不存在或不属于当前客户端'),404
            except (ValueError,TypeError) as error:
                return jsonify(success=False,state_committed=False,message=str(error)),400
            except Exception as error:
                app.logger.exception('持久工作区操作失败')
                return jsonify(success=False,state_committed=False,message=public_error(error)),500
        return invoke

    def task_view(task):
        summary = task['summary']
        view = service_factory().describe_task(task)
        return {key:task[key] for key in ('id','state','revision','workspace_version')} | {
            'queue_review_required':view.get('queue_review_required',False),
            'candidate_sha256':summary.get('candidate_sha256'),'reason':summary.get('error'),
            'execution_notice':summary.get('execution_notice') if task['state']=='queued' else None,
            'policy_decision':summary.get('policy_decision')}

    @app.get('/api/rolling_horizon/state')
    @guarded
    def rhs_get_state():
        service = workspace()
        view = service.read()
        state = ScheduleState.from_dict(view['payload'])
        owned = [task for task in service.tasks.list(g.chat_owner) if task['workspace_id']==service.id]
        pending = next((t for t in owned if t['state'] in
            ('queued','running','stop_requested','awaiting_confirmation','needs_manual','needs_input','recovery_pending')),None)
        panel_task = pending or (owned[-1] if owned else None)
        panel = task_view(panel_task) if panel_task else None
        delays = _active_delays(state)
        return jsonify(success=True,workspace_id=service.id,workspace_version=view['version'],
            baseline_sha256=view['baseline_sha256'],service_date=service.service_date.isoformat(),
            baseline_admission='configured_unverified',
            workspace_blocked=bool(view['active_task']),pending_task=panel if pending else None,
            task_panel=dict(panel,panel_context='active' if pending else 'recent') if panel else None,
            stage=state.stage,frozen_before_sec=state.frozen_before_sec,
            rolling_mode='persistent_shared_workspace',delay_definition='positive_departure_delay_from_original_timetable',
            total_delay_min=round(state.last_total_delay_min,1),max_delay_min=round(state.last_max_delay_min,1),
            solver_used=state.last_solver_used,dispatch_order_count=len(state.dispatch_orders),
            accumulated_delay_trains=len(delays),accumulated_delays=delays,
            dispatch_orders=[{'order_id':o.order_id,'type':o.order_type.value,'issued_at':o.issued_at_sec,
                'trains':o.affected_train_ids,'stations':o.affected_station_codes,'delay_min':o.delay_minutes,
                'solver':o.solver_used} for o in state.dispatch_orders])

    @app.post('/api/rolling_horizon/dispatch')
    @guarded
    def rhs_handle_disruption():
        value = json_object()
        key = value.pop('request_key',None)
        if not isinstance(key,str) or not key:
            raise ValueError('缺少请求幂等标识，请刷新页面')
        task = service_factory().submit_rolling(g.chat_owner, value, request_key=key)
        return jsonify(success=True,state_committed=False,task=task_view(task),
                       message='任务已登记：'+task['state']),202

    @app.get('/api/rolling_horizon/candidate/<task_id>')
    @guarded
    def rhs_candidate(task_id):
        record = service_factory().candidate_record(g.chat_owner, task_id)
        task = record['task']
        require_current_workspace(task)
        if task['state'] != 'awaiting_confirmation':
            raise TaskConflict('当前任务没有待确认候选')
        candidate = record['candidate']
        l4 = candidate['l4_result']
        return jsonify(success=True,task=task_view(task),
            optimized_schedule=candidate['l3_result']['skill_execution_result']['optimized_schedule'],
            validation_result=l4['validation_result'],policy_decision=l4['policy_decision'],
            natural_language_plan=l4.get('natural_language_plan',''))

    @app.post('/api/rolling_horizon/confirm/<task_id>')
    @guarded
    def rhs_confirm(task_id):
        value = json_object(revision_error='缺少待确认任务版本')
        service = service_factory()
        require_current_workspace(service.store.read(g.chat_owner, task_id))
        view = service.confirm(g.chat_owner,task_id,expected_revision=value['expected_revision'],
            candidate_sha256=value.get('candidate_sha256'),command_key=value.get('command_key'))
        return jsonify(success=True,state_committed=True,workspace_version=view['version'],
            background_ready=view.get('background_ready'),
            checkpoint_acknowledged=view['checkpoint_acknowledged'],
            message='已确认提交' if view['checkpoint_acknowledged'] else '已提交；检查点回执待核对')

    @app.post('/api/rolling_horizon/stop/<task_id>')
    @guarded
    def rhs_stop(task_id):
        service = service_factory()
        require_current_workspace(service.store.read(g.chat_owner, task_id))
        ready = service.stop(g.chat_owner, task_id)
        return jsonify(success=True,background_ready=ready,message='终止请求已登记')

    @app.post('/api/rolling_horizon/reset')
    @guarded
    def rhs_reset():
        value = json_object()
        view = workspace().reset(g.chat_owner,expected_version=value.get('expected_version'),command_key=value.get('command_key'))
        return jsonify(success=True,workspace_version=view['version'],stage=0,message='已恢复基准时刻表，历史版本保留')

    @app.post('/api/rolling_horizon/save')
    @guarded
    def rhs_save_diagram():
        service = workspace()
        state = ScheduleState.from_dict(service.read()['payload'])
        if state.stage==0:
            return jsonify(success=False,message='暂无已确认调整图')
        path = DiagramStore().save(service.scheduler(),state)
        return jsonify(success=True,path=str(path),message='已存档当前确认图')

    @app.get('/api/rolling_horizon/query_train/<train_id>')
    @guarded
    def rhs_query_train(train_id):
        service = workspace()
        view = service.read()
        state = ScheduleState.from_dict(view['payload'])
        train_id = train_id.strip().upper()
        rows = service.scheduler().query_train(state,train_id)
        return jsonify(success=bool(rows),found=bool(rows),train_id=train_id,stops=rows or [],
            workspace_version=view['version'],accumulated_delays_sec=state.accumulated_delays.get(train_id,{}))

    @app.get('/api/rolling_horizon/query_station/<station_code>')
    @guarded
    def rhs_query_station(station_code):
        service = workspace()
        view = service.read()
        rows = service.scheduler().query_station(ScheduleState.from_dict(view['payload']),station_code.strip().upper())
        return jsonify(success=bool(rows),station_code=station_code.upper(),train_count=len(rows),
            workspace_version=view['version'],trains=[dict(row,arrival=row['current_arrival'],departure=row['current_departure']) for row in rows])
