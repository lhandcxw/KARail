"""LangChain core bridge over existing read-only KARail tool contracts."""
from dataclasses import asdict
import json

from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import TypeAdapter

from harness.contracts import portable_copy
from harness.tool_runtime import ToolRuntime,ToolResultError,observe_tools
from railway_agent.request_budget import check_budget
from .skills import DispatchSkillOutput
from .tool_protocol import validate_tool_arguments

class LangChainReadTools:
    def __init__(self,definitions,runner):
        self.definitions={item['name']:portable_copy(item) for item in definitions}
        self.runner=runner
        self.runtime=ToolRuntime(self.definitions,argument_validator=validate_tool_arguments,budget_check=check_budget)
        self.tools={name:StructuredTool(name=name,description=item['description'],args_schema=item['parameters'],
            func=self._function(name),response_format='content_and_artifact') for name,item in self.definitions.items()}

    def _function(self,name):
        def execute(**arguments):
            result=self.runner(name,arguments)
            try:payload=portable_copy(asdict(result))
            except (TypeError,ValueError) as error:raise ToolResultError(str(error)) from error
            return json.dumps(payload,ensure_ascii=False,allow_nan=False),payload
        return execute

    @staticmethod
    def _validate_payload(payload):
        types={'success':bool,'optimized_schedule':dict,'delay_statistics':dict,'solver_metadata':dict,
               'message':str,'skill_name':str}
        for key,kind in types.items():
            if not isinstance(payload.get(key),kind):raise ValueError('工具结果字段类型无效: '+key)
        elapsed=payload.get('computation_time')
        if isinstance(elapsed,bool) or not isinstance(elapsed,(int,float)) or elapsed<0:
            raise ValueError('工具computation_time须为非负数值')
        TypeAdapter(DispatchSkillOutput).validate_python(payload)

    def invoke(self,name,arguments,*,call_id=None):
        import uuid
        identifier=call_id or 'call_'+uuid.uuid4().hex
        if not isinstance(identifier,str) or not identifier.strip():raise ValueError('Tool call identifier required')
        try:
            payload=self.runtime.invoke(name,arguments,
                lambda:self.tools[name].invoke({'type':'tool_call','name':name,'id':identifier,'args':arguments}).artifact,
                schema=self.definitions.get(name,{}).get('parameters',{}),call_id=identifier,actor='langchain_tool_call',
                result_validator=self._validate_payload,result_contract='DispatchSkillOutput')
        except (TimeoutError,PermissionError):
            raise
        except Exception as error:
            payload=asdict(DispatchSkillOutput({}, {}, 0.0, False, str(error), name))
        return ToolMessage(tool_call_id=identifier,name=name,status='success' if payload['success'] else 'error',
                           artifact=payload,content=json.dumps(payload,ensure_ascii=False))
