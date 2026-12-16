"""工具响应的内部契约：参数为字典，调用与结果按 ID 配对。"""
import hashlib
import json
import math
import uuid

from harness.tool_runtime import TOOL_CONTRACT_VERSION


def normalize_tool_response(response):
    if not isinstance(response, dict):
        raise ValueError("工具响应必须是对象")
    calls = response.get("tool_calls", [])
    if calls is None:
        calls = []
    if not isinstance(calls, list):
        raise ValueError("tool_calls 必须是列表")
    normalized, seen = [], set()
    for call in calls:
        if not isinstance(call, dict) or not isinstance(call.get("name"), str) or not call["name"]:
            raise ValueError("工具调用必须包含名称")
        arguments = call.get("arguments", {})
        if isinstance(arguments, str):
            arguments = json.loads(arguments or "{}")
        if not isinstance(arguments, dict):
            raise ValueError("工具参数必须是 JSON 对象")
        call_id = call.get("id")
        if call_id is None or call_id == "":
            call_id = f"call_{uuid.uuid4().hex}"
        if not isinstance(call_id, str) or call_id in seen:
            raise ValueError("工具调用 ID 必须是唯一字符串")
        seen.add(call_id)
        normalized.append({"id": call_id, "name": call["name"], "arguments": arguments})
    message = response.get("assistant_message", {})
    if message is None:
        message = {}
    if not isinstance(message, dict):
        raise ValueError("assistant_message 必须是对象")
    content = response.get("content")
    if content is None:
        content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise ValueError("assistant content 必须是字符串或 None")
    assistant = {"role": "assistant", "content": content}
    if normalized:
        assistant["tool_calls"] = [{"id": call["id"], "type": "function", "function": {
            "name": call["name"], "arguments": call["arguments"]}} for call in normalized]
    return {**response, "content": content, "tool_calls": normalized, "assistant_message": assistant}


def validate_tool_arguments(arguments, schema):
    """校验当前 schema 使用的类型、对象、数组和数值边界；不改写参数。"""
    if not isinstance(arguments, dict):
        raise ValueError("工具参数必须是对象")
    try:
        json.dumps(arguments, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("工具参数必须是有限的 JSON 数据") from exc
    for key in schema.get("required", []):
        if key not in arguments:
            raise ValueError(f"缺少工具参数: {key}")
    types = {"string": str, "integer": int, "number": (int, float),
             "object": dict, "array": list, "boolean": bool}
    if schema.get("additionalProperties") is False:
        extra = set(arguments) - set(schema.get("properties", {}))
        if extra:
            raise ValueError(f"未声明的工具参数: {sorted(extra)}")
    for key, spec in schema.get("properties", {}).items():
        if key not in arguments:
            continue
        kind, value = spec.get("type"), arguments[key]
        if kind in types and (not isinstance(value, types[kind]) or
                             (kind in ("integer", "number") and isinstance(value, bool))):
            raise ValueError(f"工具参数 {key} 类型应为 {kind}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"工具参数 {key} 不在允许值中")
        if kind == "number" and isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"工具参数 {key} 必须为有限数值")
        if kind in ("integer", "number"):
            if "minimum" in spec and value < spec["minimum"]:
                raise ValueError(f"工具参数 {key} 小于允许值")
            if "maximum" in spec and value > spec["maximum"]:
                raise ValueError(f"工具参数 {key} 大于允许值")
        if kind == "object":
            validate_tool_arguments(value, spec)
        if kind == "array" and isinstance(spec.get("items"), dict):
            for index, item in enumerate(value):
                validate_tool_arguments({f"{key}[{index}]": item}, {
                    "properties": {f"{key}[{index}]": spec["items"]}})


def read_tool_result(call, output):
    """Bind successful read evidence to the call, arguments and workspace provenance."""
    result = {
        "tool": call["name"],
        "success": output.success,
        "data": output.delay_statistics if output.success else {"error": output.message},
        "tool_call_id": call["id"], "arguments": call["arguments"],
    }
    provenance = output.solver_metadata.get("read_provenance")
    if provenance is not None:
        result["read_provenance"] = provenance
    if output.success:
        payload = json.dumps(result["data"], ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        identity = json.dumps([call["id"], call["name"], call["arguments"], digest, provenance],
                              ensure_ascii=False, sort_keys=True)
        result.update(citation_id="TOOL-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12],
                      content_sha256=digest)
    return result
