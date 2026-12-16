"""Chat HTTP adapters; execution and admission remain in backend services."""
import json
import logging
import sqlite3

from flask import Response, g, jsonify, request
from railway_agent.prompts.prompt_loader import PromptLoader
from web.dispatch_response import dispatch_response
from web.conversation_api import handle_saved_chat, prepare_chat_request
from web.http_utils import public_error as _public_error, evidence_fields as _evidence_fields
from web.http_utils import workflow_fields as _workflow_fields
from web.http_utils import admission_fields as _admission_fields

logger = logging.getLogger(__name__)


def register_chat_routes(app, *, get_agent, get_original_schedule):
    """Inject application providers without importing the Flask composition root."""
    clarification = (PromptLoader.get_prompt('llm_adapter') or {}).get('clarification_messages') or {}
    _CLARIFY_MSG = {'incomplete_plain': clarification.get('incomplete_plain', '')}

    def _prepare_dispatch_response(result):
        return dispatch_response(result, get_original_schedule())

    def _agent_response(result):
        mode = result.get("mode", "heavy")
        if mode == "incomplete":
            return jsonify({
                "success": True,
                "mode": "incomplete",
                "needs_more_info": True,
                "missing_fields": result.get("missing_fields", []),
                "chat_message": result.get("chat_message", _CLARIFY_MSG["incomplete_plain"]),
                "accident_card": result.get("accident_card", {}),
                "computation_time": result.get("computation_time", 0),
                **_evidence_fields(result),
            })

        if mode == "light":
            return jsonify({
                "success": True,
                "mode": "light",
                "content": result.get("content", ""),
                "message": result.get("content", ""),
                "ui_action": result.get('ui_action', 'render_chat'),
                "query_type": result.get('query_type', 'unknown'),
                "raw_data": result.get('raw_data', {}),
                "computation_time": result.get("computation_time", 0),
                **_evidence_fields(result),
                **_admission_fields(result),
            })
        return jsonify(result)

    def _general_response(result):
        mode = result.get("mode", "light")
        if mode == "light":
            return jsonify({
                "success": True,
                "mode": "light",
                "response": result.get("content", ""),
                **_evidence_fields(result),
            })

        # Heavy Mode 不应在 general_chat 中出现，但做兜底
        return jsonify({
            "success": True,
            "mode": mode,
            "response": result.get("message", result.get("content", "")),
            **_evidence_fields(result),
            **_workflow_fields(result),
        })

    def _json_chat(*, general):
        try:
            data = request.json
            if not data.get("prompt"):
                return jsonify(success=False, message="请输入问题" if general else "请输入调度需求")
            agent = get_agent()
            if agent is None:
                message = "LLM Agent未初始化" if general else "Agent未初始化，请检查配置"
                return jsonify(success=False, message=message)

            result, error = handle_saved_chat(
                data, agent, prepare_result=None if general else _prepare_dispatch_response)
            if error is not None:
                return error
            if not result.get("success") or result.get("mode") == "dispatch_task":
                return jsonify(result)
            return _general_response(result) if general else _agent_response(result)
        except sqlite3.Error:
            raise
        except Exception as error:
            logger.exception("JSON chat request failed")
            return jsonify(success=False, message=_public_error(error))

    @app.route('/api/agent_chat', methods=['POST'])
    def agent_chat():
        return _json_chat(general=False)

    @app.route('/api/general_chat', methods=['POST'])
    def general_chat():
        return _json_chat(general=True)

    @app.route('/api/agent_chat_stream', methods=['POST'])
    def agent_chat_stream():
        """
        流式Agent对话API - 支持实时反馈

        返回Server-Sent Events (SSE)格式的流式响应
        事件类型：
        - start: 开始处理
        - thinking: Agent思考过程
        - progress: 工作流进度（L1-L4）
        - result: 最终结果
        - error: 错误信息
        """
        try:
            data = request.json
            prompt = data.get('prompt', '')
            session_id = data.get('session_id', '')

            if not prompt:
                def error_gen():
                    yield f"data: {json.dumps({'type': 'error', 'message': '请输入您的问题'}, ensure_ascii=False)}\n\n"
                return Response(error_gen(), mimetype='text/event-stream')

            logger.info(f"[流式API] 收到请求，session_id={session_id}, prompt: {prompt[:50]}...")

            from web.streaming_v2 import make_streaming_response
            prepared, error = prepare_chat_request(data)
            if error is not None:
                return error
            session_id = prepared['session_id']
            from web.dispatch_service import chat_submitter
            return make_streaming_response(prompt, session_id,
                                           get_agent=get_agent, get_original_schedule=get_original_schedule,
                request_id=prepared['request_id'],request_kind=prepared['kind'],
                optimization_objective=data.get('optimization_objective'),
                dispatch_submitter=chat_submitter(g.chat_owner,session_id,prepared['request_id'],
                    request_kind=prepared['kind'],original_input=prompt))

        except sqlite3.Error:
            raise
        except Exception as e:
            logger.exception(f"agent_chat_stream设置异常: {str(e)}")
            return jsonify({
                "success": False,
                "message": _public_error(e)
            }), 500

