"""Encode public chat events and drain a single worker queue."""

from datetime import datetime
import json
import logging
import queue

from web.http_utils import admission_fields, evidence_fields

logger = logging.getLogger(__name__)


def _safe_json_dumps(obj, **kwargs):
    """安全JSON序列化，自动处理datetime等非标准类型"""
    def _serializer(o):
        if isinstance(o, (datetime,)):
            return o.isoformat()
        if hasattr(o, '__dict__'):
            return str(o)
        raise TypeError(f'Object of type {o.__class__.__name__} is not JSON serializable')
    return json.dumps(obj, default=_serializer, **kwargs)


def _frame(payload):
    return ('data: ' + _safe_json_dumps(payload, ensure_ascii=False) + '\n\n').encode('utf-8')


def _payload(event):
    kind = event.get('type')
    if kind in ('start', 'stage'):
        return event
    if kind == 'thinking_start':
        return {'type': kind, 'label': event.get('label', '')}
    if kind == 'thinking_end':
        return {'type': kind}
    if kind == 'thought':
        return {'type': kind, 'title': event.get('title', ''), 'detail': event.get('detail', ''),
                'icon': event.get('icon', ''), 'layer': event.get('layer', 0)}
    if kind == 'progress':
        return {'type': kind, 'layer': event.get('layer', 0), 'message': event.get('message', '')}
    if kind == 'result':
        return {'type': kind, 'data': event.get('data', {})}
    if kind == 'error':
        return {'type': kind, 'message': event.get('message', ''),
                **evidence_fields(event), **admission_fields(event)}
    return None


def stream_events(events, stop_event, worker, *, poll_seconds, join_seconds):
    """Forward at most one terminal event. Closing only stops the chat subscription."""
    try:
        while not stop_event.is_set():
            try:
                event = events.get(timeout=poll_seconds)
            except queue.Empty:
                if stop_event.is_set():
                    break
                if worker.is_alive():
                    yield b': heartbeat\n\n'
                    continue
                # Worker may have published between the timed read and exiting.
                try:
                    event = events.get_nowait()
                except queue.Empty:
                    event = {'type': 'error', 'message': '后台处理已结束，但未返回可用结果；请保留输入后重试'}
            if stop_event.is_set():
                break
            payload = _payload(event)
            if payload is not None:
                yield _frame(payload)
                if payload['type'] in ('result', 'error'):
                    return
        yield _frame({'type': 'canceled', 'message': '停止请求已登记；后台将在可中断边界退出'})
    except GeneratorExit:
        logger.info("[流式API] 客户端断开，结束该响应；已登记的持久调度任务保持独立生命周期")
    finally:
        stop_event.set()
        worker.join(timeout=join_seconds)
