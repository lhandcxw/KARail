"""Actual product MCP stdio handshake, tool calls and contract checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


async def validate(output,state_dir=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.shared.exceptions import MCPError
    from jsonschema.validators import validator_for
    from models.data_loader import get_trains_pydantic
    train = get_trains_pydantic()[0]
    server_args=['-u','-B','-m','railway_agent.adapters.mcp_server']
    if state_dir is not None:server_args+=['--state-dir',str(state_dir.resolve())]
    server = StdioServerParameters(command=sys.executable,
        args=server_args,
        cwd=Path(__file__).resolve().parents[1], env={**os.environ,'PYTHONIOENCODING':'utf-8'})
    results=[]
    def audit_valid(response):
        meta=response.meta or {}
        events=meta.get('railway/tool_events',[])
        if len(events)!=2 or events[0].get('status')!='running':return False
        terminal=events[-1]
        if terminal.get('status') not in ('completed','failed','canceled_or_timed_out'):return False
        if any(event.get('call_id')!=meta.get('railway/request_id') or event.get('stage')!='MCP' for event in events):return False
        if not terminal.get('execution_id') or events[0].get('execution_id')!=terminal['execution_id']:return False
        if meta.get('railway/observation_scope')!='mcp_request' or meta.get('railway/persisted_in_task_ledger') is not False:return False
        if meta.get('railway/persisted_in_service_ledger') is not True or meta.get('railway/observation_id')!=meta.get('railway/request_id'):return False
        if terminal.get('result_sha256'):
            encoded=json.dumps(response.structured_content,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
            if hashlib.sha256(encoded.encode()).hexdigest()!=terminal['result_sha256']:return False
        return True
    with (output/'server.log').open('w',encoding='utf-8') as log:
        async with stdio_client(server,errlog=log) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=120) as session:
                initialized=await session.initialize()
                tools=(await session.list_tools()).tools
                schemas={tool.name:tool for tool in tools}
                resources=await session.list_resources()
                for resource in resources.resources:
                    response=await session.read_resource(str(resource.uri))
                    results.append({'kind':'resource','uri':str(resource.uri),'passed':bool(response.contents)})
                calls={'get_train_status':{'train_id':train.train_id},
                       'query_timetable':{'train_id':train.train_id}, 'quick_line_overview':{},
                       'network_status':{'query_type':'overview'},
                       'check_impact_cascade':{'train_id':train.train_id,'station_code':train.schedule.stops[0].station_code,'delay_minutes':5},
                       'retrieve_l1_facts':{'user_input':f'{train.train_id}在徐水东站故障，预计5分钟'},
                       'retrieve_knowledge':{'layer':'LIGHT','query':'项目调度方案人工复核','enabled':True}}
                for name,arguments in calls.items():
                    response=await session.call_tool(name,arguments)
                    payload=response.structured_content
                    validator=validator_for(schemas[name].output_schema)(schemas[name].output_schema)
                    errors=list(validator.iter_errors(payload))
                    record={'kind':'tool','name':name,'passed':not response.is_error and not errors and audit_valid(response),
                            'meta':response.meta,'result':payload,'schema_errors':[error.message for error in errors]}
                    results.append(record)
                bad=await session.call_tool('get_train_status',{'unexpected':'value'})
                results.append({'kind':'invalid_input','passed':bool(bad.is_error) and audit_valid(bad),
                    'meta':bad.meta,'result':bad.structured_content})
                for name,arguments in (
                    ('retrieve_knowledge',{'layer':'UNDECLARED','query':'参考'}),
                    ('retrieve_l1_facts',{'unexpected':'value'})):
                    response=await session.call_tool(name,arguments)
                    events=(response.meta or {}).get('railway/tool_events',[])
                    results.append({'kind':'invalid_retrieval','name':name,
                        'passed':bool(response.is_error) and audit_valid(response) and events[-1].get('error_code')=='invalid_arguments',
                        'meta':response.meta,'result':response.structured_content})
                disabled=await session.call_tool('retrieve_knowledge',{'layer':'LIGHT','query':'参考','enabled':False})
                results.append({'kind':'disabled_retrieval','passed':not disabled.is_error and audit_valid(disabled)
                    and disabled.structured_content['data']['status']=='disabled',
                    'meta':disabled.meta,'result':disabled.structured_content})
                try:
                    await session.call_tool('dispatch_solve_skill',{})
                    results.append({'kind':'unopened_tool','passed':False})
                except MCPError as error:
                    results.append({'kind':'unopened_tool','passed':error.code==-32602
                        and (error.data or {}).get('railway/persisted_in_service_ledger') is True,
                        'meta':error.data,'error_code':error.code})
                schema_resource=await session.read_resource('railway://tools/schema')
                manifest=json.loads(schema_resource.contents[0].text)
                results.append({'kind':'manifest','passed':len(manifest['tools'])==len(tools),
                                'contract_sha256':manifest['contract_sha256']})
    from harness.service_observations import ServiceObservationStore
    from railway_agent.orchestration.task_storage import runtime_directory
    journal=ServiceObservationStore((state_dir.resolve() if state_dir is not None else runtime_directory())/'service_observations.sqlite3')
    identifiers=[row['meta']['railway/observation_id'] for row in results if row.get('meta',{}).get('railway/observation_id')]
    persisted=[journal.read(identifier) for identifier in identifiers]
    (output/'service_observations.json').write_text(json.dumps(persisted,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    results.append({'kind':'persistent_service_receipts','passed':len(persisted)==12 and all(
        row['request']['state'] in ('completed','failed') and row['observation_scope']=='local_service'
        and not {'owner','session_id','task_id'}.intersection(row['request']) for row in persisted)})
    results.append({'kind':'persistent_event_pairing','passed':all(
        row['events'][0]['payload']['state']=='running' and row['events'][-1]['payload']['state']==row['request']['state']
        and all(event['payload']['call_id']==row['request']['id'] for event in row['events'] if event['kind']=='tool')
        for row in persisted)})
    report={'passed':all(record['passed'] for record in results),'kind':'actual_product_mcp_stdio',
            'protocol_version':initialized.protocol_version,'tool_count':len(tools),'checks':results}
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'tool_count':len(tools),
                      'checks':len(results),'failed':[x.get('name',x['kind']) for x in results if not x['passed']]},ensure_ascii=False))
    if not report['passed']:raise SystemExit(1)


def main():
    import anyio
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--state-dir',type=Path,help='Isolate mutable product state')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    anyio.run(validate,args.output,args.state_dir)


if __name__=='__main__':main()
