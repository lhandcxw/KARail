"""Chat turn lifecycle shared by synchronous and streaming adapters.

The request registry coordinates local cancellation. SQLite owns durable turn
state. A chat receipt never changes the lifecycle of a submitted dispatch task.
"""
from dataclasses import dataclass
from typing import Callable, Optional

from web.chat_requests import ChatRequest, ChatRequests
from web.conversation_store import ConversationStore


def _reply_fields(result):
    mode = result.get('mode', 'heavy')
    card = result.get('accident_card')
    if hasattr(card, 'model_dump'):
        card = card.model_dump(mode='json')
    reply = result.get('content') or result.get('chat_message') or result.get('message', '')
    if mode == 'dispatch_task':
        return reply, {}, '', None
    if mode == 'light':
        return reply, {}, 'query', card

    entities = {}
    if isinstance(card, dict):
        trains = card.get('affected_train_ids')
        if trains:
            entities['train_id'] = trains[0] if isinstance(trains, list) else str(trains)
        if card.get('location_name'):
            entities['station_name'] = card['location_name']
    if mode == 'incomplete':
        return reply, entities, 'incomplete', card
    return result.get('natural_language_plan') or reply, entities, 'dispatch', card


@dataclass
class ChatTurn:
    registry: ChatRequests
    record: ChatRequest
    store: Optional[ConversationStore]
    kind: str
    context: dict
    _settled: bool = False

    @classmethod
    def begin(cls, registry, store, session_id, request_id, prompt, kind, *, context=None):
        def register():
            nonlocal context
            # Read before insertion so the current prompt is not its own history.
            context = store.context(session_id)
            store.begin(session_id, request_id, prompt, kind)

        record = registry.begin(session_id, request_id, correction=kind == 'correction',
                                before_begin=register if store is not None else None)
        return cls(registry, record, store, kind, context or {})

    def agent_context(self):
        messages = self.context.get('messages')
        args = dict(session_id=self.record.session_id or None, session_history=messages,
                    cancel_event=self.record.stop_event)
        if self.kind == 'correction':
            args.update(request_kind=self.kind, correction_context=messages or [])
        elif self.store is not None:
            args['previous_accident_card'] = self.context.get('accident_card')
        return args

    def _finish(self, state, *args):
        if self._settled:
            return False
        accepted = self.store is None or self.store.finish(self.record.request_id, state, *args)
        # A rejected conditional write means another writer has already closed
        # or removed the turn. Only an exception should leave cleanup pending.
        self._settled = True
        return accepted

    def complete(self, result, *, on_saved: Optional[Callable] = None):
        reply, entities, intent, card = _reply_fields(result)

        def save():
            if not self._finish('completed', reply, entities, intent, card):
                return False
            if on_saved is not None and intent:
                on_saved(self.record.session_id, entities, intent, assistant_msg=reply)
            return True

        return self.registry.commit(self.record, save)

    @staticmethod
    def rejection_message(result):
        if result.get('mode') == 'dispatch_task':
            return '本轮会话已结束，未写入回执。请在任务列表核对已登记的调度任务。'
        return '请求已取消，未发布结果'

    def fail(self, message):
        return self.registry.commit(self.record, lambda: self._finish('failed', message))

    def close(self, *, startup_error=None):
        """Release the local slot even when fallback persistence fails."""
        try:
            if self._settled:
                return
            if startup_error is not None:
                self._finish('failed', startup_error)
            elif not self.registry.commit(self.record, lambda: self._finish('failed')):
                if self.record.stop_event.is_set():
                    self._finish('canceled')
        finally:
            self.registry.finish(self.record)
