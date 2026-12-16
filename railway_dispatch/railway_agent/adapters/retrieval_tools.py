"""Read-only retrieval adapters sharing the harness tool execution boundary.

MCP supplies its output-schema validators; this module does not import the SDK.
"""
from dataclasses import asdict
from pydantic import TypeAdapter

from harness.tool_runtime import ToolRuntime
from railway_agent.request_budget import check_budget
from railway_agent.rag.l1_fact_retriever import L1FactEvidence, get_l1_fact_retriever
from railway_agent.rag.evidence import retrieve_context
from .tool_protocol import validate_tool_arguments


def retrieval_contracts():
    """Fresh protocol definitions and output schemas, without retrieval execution."""
    definitions = {
        "retrieve_knowledge": {"name": "retrieve_knowledge", "description": "按产品层级白名单检索知识并返回来源记录。",
            "parameters": {"type": "object", "additionalProperties": False,
                "properties": {"layer": {"type": "string", "enum": ["L1", "L2", "L3", "L4", "LIGHT"]},
                    "query": {"type": "string"}, "accident_card": {"type": "object"},
                    "enabled": {"type": "boolean"}}, "required": ["layer", "query"]}},
        "retrieve_l1_facts": {"name": "retrieve_l1_facts", "description": "查询冻结L1参考语料中的车次、拓扑、时刻表事实及源文件摘要；当前已确认运行图使用query_timetable或network_status查询。",
            "parameters": {"type": "object", "additionalProperties": False,
                "properties": {"user_input": {"type": "string"}}, "required": ["user_input"]}}
    }
    retrieval_schema = {"type": "object", "required": ["success", "tool", "data"],
        "properties": {"success": {"type": "boolean"}, "tool": {"type": "string"},
                       "data": {"type": "object"}, "message": {"type": "string"}},
        "additionalProperties": False}
    source_fields = ("citation_id", "category", "title", "source_path", "content_sha256", "excerpt")
    context_schema = {"type": "object", "required": ["layer", "query", "status", "sources", "content"],
        "properties": {"layer": {"type": "string", "enum": ["L1", "L2", "L3", "L4", "LIGHT"]},
            "query": {"type": "string"}, "content": {"type": "string"},
            "status": {"type": "string", "enum": ["disabled", "no_match", "retrieved", "unavailable"]},
            "sources": {"type": "array", "items": {"type": "object", "required": list(source_fields),
                "properties": {field: {"type": "string"} for field in source_fields},
                "additionalProperties": False}}}, "additionalProperties": False}
    retrieval_outputs = {}
    for name, data_schema in (("retrieve_knowledge", context_schema),
                              ("retrieve_l1_facts", TypeAdapter(L1FactEvidence).json_schema())):
        retrieval_outputs[name] = {**retrieval_schema, "allOf": [{
            "if": {"properties": {"success": {"const": True}}},
            "then": {"properties": {"data": data_schema}}}]}
    return definitions, retrieval_outputs


class RetrievalReadTools:
    def __init__(self, result_validators):
        self.definitions, self.output_schemas = retrieval_contracts()
        if not self.definitions.keys() <= result_validators.keys():
            raise ValueError('Missing retrieval output validators')
        self.validators = dict(result_validators)
        self.runtime = ToolRuntime(self.definitions,
            argument_validator=validate_tool_arguments, budget_check=check_budget)

    def _execute(self, name, arguments):
        if name == 'retrieve_knowledge':
            data = retrieve_context(**arguments)
            return {'success': data['status'] != 'unavailable', 'tool': name, 'data': data}
        return {'success': True, 'tool': name,
                'data': asdict(get_l1_fact_retriever().retrieve(arguments['user_input']))}

    def invoke(self, name, arguments, *, call_id=None):
        return self.runtime.invoke(name, arguments, lambda: self._execute(name, arguments),
            schema=self.definitions.get(name, {}).get('parameters', {}),
            result_validator=lambda payload: self.validators[name](payload),
            result_contract=name + '.output.v1', call_id=call_id, actor='retrieval_tool_call')
