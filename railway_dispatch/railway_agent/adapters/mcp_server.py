"""可选 MCP stdio 边界，复用产品查询工具和分层检索，不执行调度写操作。"""
import contextlib
import json
import logging
import sqlite3
import sys
import hashlib
import time
import uuid
from dataclasses import asdict

import anyio
import mcp_types as types
from pydantic import TypeAdapter
from jsonschema.exceptions import ValidationError
from jsonschema.validators import validator_for
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError

logger = logging.getLogger(__name__)


def create_server(*, observations=None):
    from config import DispatchEnvConfig
    from models.data_loader import get_stations_pydantic, get_trains_pydantic
    from railway_agent.adapters.skill_registry import READ_ONLY_TOOL_NAMES, SkillRegistry
    from railway_agent.adapters.skills import DispatchSkillOutput
    from railway_agent.adapters.tool_protocol import TOOL_CONTRACT_VERSION
    from railway_agent.adapters.retrieval_tools import RetrievalReadTools, retrieval_contracts
    from harness.tool_runtime import ToolResultError, observe_tools, tool_stage

    from railway_agent.orchestration.workspace_queries import product_timetable_view
    from harness.service_observations import ServiceObservationStore
    from railway_agent.orchestration.task_storage import runtime_directory
    journal=observations if observations is not None else ServiceObservationStore(runtime_directory()/'service_observations.sqlite3')
    registry = SkillRegistry(get_trains_pydantic(), get_stations_pydantic(), read_provider=product_timetable_view)
    allowed = DispatchEnvConfig.get("mcp.tools")
    if not isinstance(allowed, list) or any(not isinstance(name, str) or name not in READ_ONLY_TOOL_NAMES for name in allowed):
        raise ValueError("mcp.tools 只能包含已声明的查询工具")
    definitions = {item["function"]["name"]: item["function"]
                   for item in registry.get_tools_schema(read_only=True) if item["function"]["name"] in allowed}
    retrieval_definitions, retrieval_outputs = retrieval_contracts()
    definitions.update(retrieval_definitions)
    skill_schema = TypeAdapter(DispatchSkillOutput).json_schema()
    tools = [types.Tool(name=name, description=item["description"], input_schema=item["parameters"],
        output_schema=retrieval_outputs[name] if name.startswith("retrieve_") else skill_schema,
        annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False))
        for name, item in definitions.items()]
    output_validators = {}
    for tool in tools:
        validator = validator_for(tool.output_schema)
        validator.check_schema(tool.output_schema)
        output_validators[tool.name] = validator(tool.output_schema)
    retrieval = RetrievalReadTools({name: output_validators[name].validate for name in retrieval_definitions})
    contract_hash = hashlib.sha256(json.dumps([tool.model_dump(mode="json") for tool in tools],
        sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    # 固定资源白名单仅暴露协议契约及路由，不开放文件读取或完整运行配置。
    resources = {
        "railway://tools/schema": ("tool-contracts", {"contract_version": TOOL_CONTRACT_VERSION,
            "contract_sha256": contract_hash, "tools": [tool.model_dump(mode="json") for tool in tools]}),
        "railway://knowledge/routes": ("knowledge-routes", {
            "routes": {layer: DispatchEnvConfig.get(f"rag.routes.{layer}")
                       for layer in ("L1", "L2", "L3", "L4", "LIGHT")},
            "context": DispatchEnvConfig.get("rag.context")})}
    lock = anyio.Lock()

    def execute(name, arguments, call_id, events, trace):
        def record(event):
            trace.record('tool',event)
            events.append(event)
            logger.info('MCP tool_event=%s', json.dumps(event, ensure_ascii=False, allow_nan=False))
        # stdout belongs to the wire protocol; each request owns its event list.
        with contextlib.redirect_stdout(sys.stderr), observe_tools(record), tool_stage('MCP'):
            if name in retrieval_definitions:
                return retrieval.invoke(name, arguments, call_id=call_id)
            return asdict(registry.execute(name, arguments, tool_call_id=call_id))

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=tools)

    async def list_resources(ctx, params):
        return types.ListResourcesResult(resources=[types.Resource(uri=uri, name=name,
            mime_type="application/json") for uri, (name, _) in resources.items()])

    async def read_resource(ctx, params):
        if params.uri not in resources:
            raise MCPError(-32002, "未开放的资源")
        return types.ReadResourceResult(contents=[types.TextResourceContents(uri=params.uri,
            mime_type="application/json", text=json.dumps(resources[params.uri][1], ensure_ascii=False))])

    def failure(name, message):
        if name.startswith("retrieve_"):
            return {"success": False, "tool": name, "data": {}, "message": message}
        return asdict(DispatchSkillOutput({}, {}, 0.0, False, message, name))

    async def execute_call(ctx, params, request_id, trace):
        started = time.perf_counter()
        events = []
        output_validation = 'accepted'
        try:
            async with lock:
                payload = await anyio.to_thread.run_sync(execute, params.name,
                    {} if params.arguments is None else params.arguments,request_id,events,trace)
            try:
                output_validators[params.name].validate(payload)
            except ValidationError:
                output_validation = 'rejected'
                logger.exception("MCP 输出契约不匹配: %s request=%s", params.name, request_id)
                payload = failure(params.name, "工具输出格式不符合契约，请查看服务日志")
            text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except sqlite3.Error:
            raise
        except ToolResultError:
            output_validation = 'rejected'
            logger.exception("MCP 检索输出契约不匹配: %s request=%s", params.name, request_id)
            payload = failure(params.name, "工具输出格式不符合契约，请查看服务日志")
            text = json.dumps(payload, ensure_ascii=False)
        except ValueError as exc:
            output_validation = 'execution_rejected'
            payload = failure(params.name, str(exc))
            text = json.dumps(payload, ensure_ascii=False)
        except Exception:
            output_validation = 'execution_rejected'
            logger.exception("MCP 工具执行失败: %s", params.name)
            payload = failure(params.name, "工具执行失败，请查看服务日志")
            text = json.dumps(payload, ensure_ascii=False)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        logger.info("MCP request=%s tool=%s success=%s elapsed_ms=%s",
                    request_id, params.name, payload["success"], elapsed_ms)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)],
            structured_content=payload, is_error=not payload["success"], meta={
                "railway/request_id": request_id, "railway/elapsed_ms": elapsed_ms,
                "railway/contract_version": TOOL_CONTRACT_VERSION, "railway/contract_sha256": contract_hash,
                # Keep raw arguments/validator details in the service log rather
                # than repeating potentially large invalid results on the wire.
                "railway/tool_events": [{key:value for key,value in event.items()
                    if key not in ('arguments','error')} for event in events],
                "railway/output_validation": output_validation,
                "railway/observation_scope": "mcp_request", "railway/persisted_in_task_ledger": False,
                "railway/observation_id": request_id, "railway/persistence_scope": "local_service",
                "railway/persisted_in_service_ledger": True})

    async def call_tool(ctx, params):
        request_id=uuid.uuid4().hex
        try:
            with journal.call(request_id,transport='mcp_stdio',method='tools/call',
                    name=params.name,arguments=params.arguments) as trace:
                if params.name not in definitions:
                    trace.record('protocol',{'error_code':'permission_denied'})
                    trace.finish('failed',{'error_code':'permission_denied','protocol_code':-32602})
                    logger.warning('MCP denied request=%s tool=%s',request_id,params.name)
                    raise MCPError(-32602,'未开放的工具',{'railway/observation_id':request_id,
                        'railway/persistence_scope':'local_service','railway/persisted_in_service_ledger':True})
                result=await execute_call(ctx,params,request_id,trace)
                encoded=json.dumps(result.structured_content,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
                trace.finish('failed' if result.is_error else 'completed',{
                    'success':not result.is_error,'output_validation':result.meta['railway/output_validation'],
                    'payload_sha256':hashlib.sha256(encoded.encode()).hexdigest(),
                    'elapsed_ms':result.meta['railway/elapsed_ms'],'contract_sha256':contract_hash})
                return result
        except sqlite3.Error as error:
            logger.exception('MCP service observation unavailable: request=%s',request_id)
            raise MCPError(-32603,'服务调用日志不可用，本次调用未取得完整回执') from error

    return Server(DispatchEnvConfig.get("mcp.name"), on_list_tools=list_tools, on_call_tool=call_tool,
                  on_list_resources=list_resources, on_read_resource=read_resource)


async def main():
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    async with stdio_server() as (read_stream, write_stream):
        with contextlib.redirect_stdout(sys.stderr):
            server = create_server()
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description='KARail read-only MCP stdio server')
    parser.add_argument('--state-dir',type=Path,help='Explicit harness state directory')
    args=parser.parse_args()
    if args.state_dir is not None:
        from config import DispatchEnvConfig
        DispatchEnvConfig._load_config()['harness']['state_dir']=str(args.state_dir.resolve())
    anyio.run(main)
