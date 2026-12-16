"""本机会话API与客户端归属。浏览器cookie是本机隔离标识，不是企业登录认证。"""
import hashlib
import re
import secrets
import sqlite3
import uuid
from urllib.parse import urlsplit

from flask import g, jsonify, request,url_for

from web.chat_requests import chat_requests
from web.chat_turn import ChatTurn
from web.conversation_store import get_conversation_store
from web.http_utils import chat_rejection, json_object, requires_dispatch_admission

COOKIE = 'rail_chat_client'


def register_conversation_routes(app):
    @app.get('/api/conversations/<session_id>/observations/events')
    def conversation_observation_events(session_id):
        try:events=get_conversation_store().observation_events(g.chat_owner,session_id,after=int(request.args.get('after','0')))
        except KeyError:return jsonify(success=False,message='会话不存在或不属于当前客户端'),404
        except ValueError:return jsonify(success=False,message='无效观测游标'),400
        return jsonify(success=True,events=events,next_cursor=events[-1]['seq'] if events else int(request.args.get('after','0')))

    @app.get('/api/conversations/<session_id>/observations')
    def conversation_observations(session_id):
        try:result=get_conversation_store().observations(g.chat_owner,session_id)
        except KeyError:return jsonify(success=False,message='会话不存在或不属于当前客户端'),404
        result['events_url']=url_for('conversation_observation_events',session_id=session_id)
        return jsonify(success=True,observations=result)

    @app.before_request
    def client_context():
        # The service is local-only. Origin equality alone also accepts a
        # rebinding hostname when both Origin and Host contain that hostname.
        try:
            authority = urlsplit('//' + request.host)
            supplied_host = authority.hostname
            authority.port  # Reject nonnumeric or out-of-range ports as well.
            valid_authority = (authority.username is None and authority.password is None
                               and not (authority.path or authority.query or authority.fragment))
        except ValueError:
            supplied_host, valid_authority = None, False
        if not valid_authority or supplied_host not in ('localhost', '127.0.0.1', '::1'):
            return jsonify(success=False, message='当前服务仅接受本机主机名访问'), 403
        token = request.cookies.get(COOKIE, '')
        if not re.fullmatch(r'[0-9a-f]{64}', token):
            token = secrets.token_hex(32)
            g.new_chat_cookie = token
        g.chat_owner = hashlib.sha256(token.encode('ascii')).hexdigest()
        data = request.get_json(silent=True) if request.is_json else None
        if request.endpoint in ('agent_chat', 'general_chat'):
            identifier = data.get('session_id') if isinstance(data, dict) else None
            if isinstance(identifier, str) and identifier and not get_conversation_store().owned(g.chat_owner, identifier):
                return jsonify(success=False, message='会话不存在或不属于当前客户端'), 404
        if request.method in ('POST', 'DELETE', 'PATCH') and request.path.startswith('/api/'):
            origin = request.headers.get('Origin')
            host_origin = urlsplit(request.host_url)
            if origin:
                try:
                    supplied = urlsplit(origin)
                except ValueError:
                    return jsonify(success=False, message='请求来源格式无效'), 403
                if (supplied.scheme, supplied.netloc) != (host_origin.scheme, host_origin.netloc):
                    return jsonify(success=False, message='请在本系统页面内提交请求'), 403
            elif request.headers.get('Sec-Fetch-Site') == 'cross-site':
                return jsonify(success=False, message='跨站请求已拒绝'), 403

    @app.after_request
    def client_headers(response):
        if getattr(g, 'new_chat_cookie', None):
            response.set_cookie(COOKIE, g.new_chat_cookie, max_age=31536000,
                                httponly=True, samesite='Strict', secure=request.is_secure)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Referrer-Policy'] = 'same-origin'
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    from web.operation_api import register_operation_routes
    register_operation_routes(app,get_conversation_store)

    @app.errorhandler(sqlite3.Error)
    def unavailable_history(error):
        app.logger.exception('本机会话存储不可用')
        return jsonify(success=False, message='本机历史存储暂不可用；请保留输入后重试'), 503

    @app.route('/api/conversations', methods=['GET', 'POST'])
    def conversations():
        store = get_conversation_store()
        if request.method == 'GET':
            return jsonify(success=True, conversations=store.list(g.chat_owner))
        try:
            session_id = store.create(g.chat_owner)
        except ValueError as error:
            return jsonify(success=False, message=str(error)), 409
        return jsonify(success=True, session_id=session_id), 201

    @app.route('/api/conversations/<session_id>', methods=['GET', 'DELETE'])
    def conversation(session_id):
        store = get_conversation_store()
        row = store.read(g.chat_owner, session_id)
        if row is None:
            return jsonify(success=False, message='会话不存在或不属于当前客户端'), 404
        if request.method == 'DELETE':
            chat_requests.cancel(session_id)
            store.delete(g.chat_owner, session_id)
            # 内存复用同样失效；后台取消中即使晚到也不能重建已删除记录。
            from web.chat_context import forget_chat_context
            forget_chat_context(session_id)
            agent = app.extensions.get('chat_agent')
            if agent is not None:
                agent.forget_session(session_id)
            return jsonify(success=True)
        active = chat_requests.status(session_id)
        active_ids = {record['request_id'] for record in active}
        reconciled = False
        # Read turns before taking the registry snapshot: a concurrently admitted
        # new request must not be mistaken for an orphan. Single-process scope.
        for turn in row['turns']:
            if turn['state'] == 'running' and turn['id'] not in active_ids:
                reconciled = store.finish(turn['id'], 'failed',
                    '后台任务已结束，但历史终态未正常写入；请保留原输入后重试') or reconciled
        if reconciled:
            row = store.read(g.chat_owner, session_id)
        return jsonify(success=True, conversation=row, active_requests=active)

    @app.route('/api/conversations/<session_id>/cancel', methods=['POST'])
    def cancel_conversation(session_id):
        if not get_conversation_store().owned(g.chat_owner, session_id):
            return jsonify(success=False, message='会话不存在或不属于当前客户端'), 404
        # Preserve an empty POST as session-wide cancellation. A malformed body
        # must never silently widen a targeted cancellation to the whole session.
        try:
            data = json_object() if request.get_data() else {}
        except ValueError as error:
            return jsonify(success=False, message=str(error)), 400
        request_id = data.get('request_id')
        if data and (not isinstance(request_id, str)
                     or not re.fullmatch(r'[a-zA-Z0-9_-]{8,96}', request_id)):
            return jsonify(success=False, message='定向停止须提供有效的 request_id'), 400
        canceled = chat_requests.cancel(session_id, request_id)
        for identifier in canceled:
            get_conversation_store().finish(identifier, 'canceled')
        return jsonify(success=True, canceled_requests=canceled,
                       stop_registered=True,
                       message='停止请求已登记；后台将在可中断边界退出')


def prepare_chat_request(data):
    """公开入口先核归属；没有session_id时新建，不共享匿名Agent状态。"""
    request_id = data.get('request_id') or uuid.uuid4().hex
    kind = data.get('request_kind', 'message')
    if not isinstance(request_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{8,96}', request_id):
        return None, (jsonify(success=False, message='request_id格式无效'), 400)
    if kind not in ('message', 'correction'):
        return None, (jsonify(success=False, message='request_kind须为message或correction'), 400)
    prompt = data.get('prompt', '')
    if len(prompt) > 8000:
        return None, (jsonify(success=False, message='输入超过8000字符，请缩小问题或分轮补充'), 400)
    # 格式检查先于创建，非法匿名请求不消耗历史容量。
    store = get_conversation_store()
    session_id = data.get('session_id')
    if session_id:
        if not store.owned(g.chat_owner, session_id):
            return None, (jsonify(success=False, message='会话不存在或不属于当前客户端'), 404)
    else:
        try:
            session_id = store.create(g.chat_owner)
        except ValueError as error:
            return None, (jsonify(success=False, message=str(error)), 409)
    return dict(session_id=session_id, request_id=request_id, kind=kind), None


def handle_saved_chat(data, agent, *, prepare_result=None):
    """普通JSON与SSE共用台账及终态条件，不让公开入口绕过会话归属。"""
    prepared, error = prepare_chat_request(data)
    if error is not None:
        return None, error
    store = get_conversation_store()
    identifier = prepared['session_id']
    try:
        turn = ChatTurn.begin(chat_requests, store, identifier, prepared['request_id'],
                              data['prompt'], prepared['kind'])
    except ValueError as failure:
        return None, (jsonify(success=False, message=str(failure)), 409)
    try:
        from web.dispatch_service import chat_submitter
        from railway_agent.orchestration.request_observations import observed_request
        result = observed_request(
            agent.handle, observation_writer=store.record_observation,
            observation_request_id=turn.record.request_id, observation_entrypoint=request.endpoint,
            user_input=data['prompt'], **turn.agent_context(),
            optimization_objective=data.get('optimization_objective'),
            dispatch_submitter=chat_submitter(
                g.chat_owner, identifier, prepared['request_id'],
                request_kind=prepared['kind'], original_input=data['prompt']))
        rejection = chat_rejection(result, default_message='本次请求未通过检查')
        if rejection is not None:
            turn.fail(rejection['message'])
            return dict(success=False, **rejection), None

        # Validate the public response before marking the conversation complete.
        if prepare_result is not None and requires_dispatch_admission(result):
            result = prepare_result(result)
        if not turn.complete(result):
            return dict(success=False, message=turn.rejection_message(result)), None
        return result, None
    finally:
        turn.close()
