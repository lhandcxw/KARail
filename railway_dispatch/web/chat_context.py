"""Web 流式对话的短期记忆；独立于调度工作流会话。"""
from datetime import datetime
from copy import deepcopy
from threading import RLock
from typing import Any, Dict

from config import DispatchEnvConfig

_chat_memory: Dict[str, Dict[str, Any]] = {}
_memory_lock = RLock()


def forget_chat_context(session_id):
    with _memory_lock:
        _chat_memory.pop(session_id, None)


def get_chat_context(session_id: str) -> Dict[str, Any]:
    """获取指定会话的上下文记忆"""
    with _memory_lock:
        return deepcopy(_chat_memory.get(session_id, {}))


def save_chat_context(session_id: str, entities: Dict[str, Any], intent: str = "", user_msg: str = "", assistant_msg: str = ""):
    """保存会话上下文记忆"""
    if not session_id:
        return

    with _memory_lock:
        messages = list(_chat_memory.get(session_id, {}).get("messages", []))
        if user_msg:
            messages.append({"role": "user", "content": user_msg})
        if assistant_msg:
            messages.append({"role": "assistant", "content": assistant_msg})

        max_messages = DispatchEnvConfig.get("app.chat_max_messages")
        messages = messages[-max_messages:] if max_messages > 0 else []
        _chat_memory[session_id] = {
            "entities": deepcopy(entities),
            "last_intent": intent,
            "messages": messages,
            "timestamp": datetime.now().isoformat()
        }
        if len(_chat_memory) > DispatchEnvConfig.get("app.chat_max_sessions"):
            oldest = min(_chat_memory, key=lambda key: _chat_memory[key]["timestamp"])
            _chat_memory.pop(oldest, None)

