# -*- coding: utf-8 -*-
"""
流式 Agent 对话 API v2 — 后台线程 + Queue 实现真正的实时思考输出
"""
import queue
import threading
import logging
import uuid
from datetime import datetime
from flask import Response, jsonify
from railway_agent.prompts.prompt_loader import PromptLoader
from web.dispatch_response import dispatch_response
from web.chat_context import get_chat_context as _get_chat_context, save_chat_context as _save_chat_context
from config import DispatchEnvConfig
from web.http_utils import public_error as _public_error
from web.http_utils import evidence_fields as _evidence_fields
from web.http_utils import admission_fields as _admission_fields
from web.http_utils import chat_rejection
from web.conversation_store import get_conversation_store
from web.chat_requests import chat_requests
from web.chat_turn import ChatTurn
from web.stream_events import stream_events

logger = logging.getLogger(__name__)


# 第二套用户可见文案单一权威源 templates.yaml llm_adapter.clarification_messages；缺名降级空串+告警
_CLARIFY_MSG = {k: v for k, v in
                ((PromptLoader.get_prompt("llm_adapter") or {}).get("clarification_messages") or {}).items()
                if isinstance(v, str)}
for _k in ("incomplete_join", "supplement_join", "incomplete_first_join", "incomplete_plain"):
    if _k not in _CLARIFY_MSG:
        logger.warning(f"[StreamV2] 模板缺 clarification_messages: {_k}")
        _CLARIFY_MSG[_k] = ""


def make_streaming_response(prompt, session_id, *, get_agent, get_original_schedule,
                            request_id=None, request_kind='message', dispatch_submitter=None,
                            conversation_store_factory=get_conversation_store, optimization_objective=None):
    """通过显式依赖生成 SSE 响应，后台线程处理 Agent 请求。"""
    persistent = request_id is not None
    request_id = request_id or uuid.uuid4().hex
    store = conversation_store_factory() if persistent else None
    q = queue.Queue(maxsize=128)
    try:
        turn = ChatTurn.begin(chat_requests, store, session_id, request_id, prompt, request_kind,
                              context=None if persistent else _get_chat_context(session_id))
    except ValueError as error:
        return jsonify(success=False, message=str(error)), 409
    stop_event = turn.record.stop_event

    def emit(evt_type, **kwargs):
        event = {"type": evt_type, **kwargs}
        while not stop_event.is_set():
            try:
                q.put(event, timeout=0.1)
                return
            except queue.Full:
                # 过程消息可丢弃；终态不能被大量token挤掉或无限堆积。
                if evt_type in ('thought', 'stage', 'progress'):
                    return

    def publish(result):
        if turn.complete(result, on_saved=_save_chat_context):
            emit('result', data=result)
        else:
            emit('error', message=turn.rejection_message(result))

    def stream_callback(text_chunk):
        """LLM token 回调 → SSE thought 事件"""
        if not stop_event.is_set() and text_chunk.strip():
            emit("thought", title="", detail=text_chunk, icon="", layer=0)

    def progress_callback(event):
        if not stop_event.is_set():
            emit('stage', **event)

    from railway_agent.orchestration.request_observations import request_observation_scope
    @request_observation_scope(store.record_observation if persistent else None, request_id, 'agent_chat_stream')
    def run_agent():
        try:
            emit("start", timestamp=datetime.now().isoformat(), session_id=session_id, request_id=request_id)
            emit("thinking_start", label="正在分析...")

            agent = get_agent()
            if stop_event.is_set():
                return
            if agent is None:
                emit("thinking_end")
                emit("error", message="Agent未初始化")
                return

            # 立即保存用户消息，确保即使后续被打断也不丢失多轮上下文
            if not persistent:
                _save_chat_context(session_id, {}, "", user_msg=prompt, assistant_msg="")

            emit("thought", title="", detail="识别意图并路由处理", icon="", layer=0)

            result = agent.handle(
                user_input=prompt, **turn.agent_context(), stream_callback=stream_callback,
                progress_callback=progress_callback, dispatch_submitter=dispatch_submitter,
                optimization_objective=optimization_objective,
            )

            # 用户已打断：不保存 assistant 回复，不发送结果
            if stop_event.is_set():
                logger.info(f"[流式API] 用户已打断，丢弃本轮 assistant 回复")
                return

            rejection = chat_rejection(result)
            if rejection is not None:
                turn.fail(rejection["message"])
                emit("thinking_end")
                emit("error", **rejection)
                return

            mode = result.get("mode", "heavy")
            accident_card = result.get("accident_card", {})
            if mode == 'dispatch_task':
                emit('thinking_end')
                publish(result)
                return

            # ── 信息不完整 ──
            if mode == "incomplete":
                emit("thinking_end")
                if not stop_event.is_set():
                    publish({
                        "success": True, "mode": "incomplete", "ui_action": "render_chat",
                        "chat_message": result.get("chat_message", _CLARIFY_MSG["incomplete_plain"]),
                        "missing_fields": result.get("missing_fields", []),
                        "accident_card": accident_card,
                        "computation_time": result.get("computation_time", 0),
                        **_evidence_fields(result),
                        **_admission_fields(result),
                    })
                return

            # ── Light Mode ──
            if mode == "light":
                emit("thinking_end")
                content = result.get("content", "")
                if not stop_event.is_set():
                    publish({
                        "success": True, "mode": "light",
                        "ui_action": result.get("ui_action", "render_chat"),
                        "chat_message": content, "response": content,
                        "content": content,
                        "query_type": result.get('query_type', 'unknown'),
                        "raw_data": result.get('raw_data', {}),
                        "computation_time": result.get("computation_time", 0),
                        **_evidence_fields(result),
                        **_admission_fields(result),
                    })
                return

            # ── Heavy Mode: L1→L2→L3→L4 结构化思考 ──
            emit("thinking_end")
            if isinstance(accident_card, dict):
                parts = [
                    f"场景: {accident_card.get('scene_category','?')} / {accident_card.get('fault_type','?')}",
                    f"位置: {accident_card.get('location_name','?')}",
                    f"列车: {', '.join(accident_card.get('affected_train_ids',[])) or '待补充'}",
                    f"延误: {accident_card.get('expected_duration',0) or '待补充'}分钟",
                ]
                emit("thought", title="L1 数据建模", detail=" | ".join(parts), icon="", layer=1)

            selected_solver = result.get("selected_solver", "fcfs")
            reasoning = result.get("reasoning", "")
            emit("thought", title="L2 策略规划",
                 detail=f"求解器: {selected_solver}" + (f", 理由: {str(reasoning)[:150]}" if reasoning else ""),
                 icon="", layer=2)

            dm = result.get("dispatch_metrics") or {}
            emit("thought", title="L3 求解执行",
                 detail=f"总延误: {dm.get('total_delay_minutes',0)}min, 最大: {dm.get('max_delay_minutes',0)}min, 耗时: {dm.get('computation_time',0):.1f}s",
                 icon="", layer=3)

            grade = result.get("eval_grade", "N")
            summary = result.get("natural_language_plan", "")
            emit("thought", title="L4 方案评估",
                 detail=f"评级: {grade}" + (f", {str(summary)[:200]}" if summary else ""),
                 icon="", layer=4)

            final_data = dispatch_response(result, get_original_schedule(), streaming=True)
            if not stop_event.is_set():
                publish(final_data)

        except Exception as e:
            logger.exception(f"[流式API] 后台线程异常: {e}")
            try:
                turn.fail(_public_error(e))
            except Exception:
                logger.exception('[流式API] 失败终态写入不可用')
            emit("thinking_end")
            emit("error", message=_public_error(e))
        finally:
            try:
                turn.close()
            except Exception:
                logger.exception('[流式API] 请求退出时历史写入不可用')

    # 启动后台线程
    try:
        thread = threading.Thread(target=run_agent, daemon=True)
        thread.start()
    except Exception:
        stop_event.set()
        try:
            turn.close(startup_error='后台任务未能启动，请保留输入后重试')
        except Exception:
            logger.exception('[流式API] 启动失败终态写入不可用')
        raise

    stream = stream_events(q, stop_event, thread,
                           poll_seconds=DispatchEnvConfig.get("app.stream_poll_seconds"),
                           join_seconds=DispatchEnvConfig.get("app.stream_join_seconds"))
    return Response(stream, mimetype='text/event-stream',
                    direct_passthrough=True,
                    headers={'Cache-Control': 'no-cache, no-transform',
                             'X-Accel-Buffering': 'no', 'X-Chat-Session': session_id,
                             'X-Request-ID': request_id})
