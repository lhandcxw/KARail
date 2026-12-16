"""Real FCFS confirmation/reset, LangChain reads and cross-process MCP reads."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys


async def validate(output):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from jsonschema.validators import validator_for
    from harness.task_store import TaskStore
    from harness.workspace_store import digest
    from models.data_loader import get_trains_pydantic, get_stations_pydantic
    from railway_agent.adapters.skill_registry import SkillRegistry
    from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
    from railway_agent.orchestration.workspace_queries import CommittedTimetableProvider
    from railway_agent.query_answer import render_train_timetable

    state = output/'state'
    trains, stations = get_trains_pydantic(), get_stations_pydantic()
    original_trains_sha256 = digest([train.model_dump(mode='json') for train in trains])
    store = TaskStore(state/'tasks.sqlite3')
    workspace = EffectiveWorkspace(store,state,trains,stations)
    initial = workspace.initialize()
    provider = CommittedTimetableProvider(store,state,lambda:(trains,stations))
    registry = SkillRegistry(trains,stations,read_provider=provider)
    train, stop = trains[0],trains[0].schedule.stops[0]
    calls = {'get_train_status':{'train_id':train.train_id},
             'query_timetable':{'train_id':train.train_id}, 'quick_line_overview':{},
             'network_status':{'query_type':'train','train_id':train.train_id},
             'check_impact_cascade':{'train_id':train.train_id,'station_code':stop.station_code,'delay_minutes':5}}
    receipts = []
    checks = {}
    # Only the runtime directory is redirected. Product MCP routes, tools,
    # solver, validators and workspace transactions run unchanged.
    parameters = StdioServerParameters(command=sys.executable,
        args=['-u','-B','-m','railway_agent.adapters.mcp_server','--state-dir',str(state.resolve())],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ,'PYTHONIOENCODING':'utf-8'})
    with (output/'mcp_server.log').open('w',encoding='utf-8') as log:
        async with stdio_client(parameters,errlog=log) as (read,write):
            async with ClientSession(read,write,read_timeout_seconds=120) as session:
                initialized = await session.initialize()
                tools = {tool.name:tool for tool in (await session.list_tools()).tools}

                async def query(name, phase, expected_version):
                    response = await session.call_tool(name,calls[name])
                    payload = response.structured_content
                    errors = list(validator_for(tools[name].output_schema)(tools[name].output_schema).iter_errors(payload))
                    provenance = payload.get('solver_metadata',{}).get('read_provenance',{})
                    checks[phase+'_'+name] = (not response.is_error and not errors
                        and provenance.get('workspace_version')==expected_version)
                    receipts.append({'phase':phase,'tool':name,'result':payload,'meta':response.meta})
                    return payload

                baseline = await query('query_timetable','baseline',initial['version'])
                task = workspace.submit_rolling('query-validation',{'train_id':train.train_id,
                    'station_code':stop.station_code,'delay_minutes':5,'time':stop.arrival_time,
                    'solver':'fcfs'},request_key='actual-disturbance')
                candidate = workspace.candidate(task)
                unconfirmed = await query('query_timetable','unconfirmed',initial['version'])
                checks['unconfirmed_candidate_not_visible'] = baseline['delay_statistics']==unconfirmed['delay_statistics']
                committed = workspace.confirm('query-validation',task['id'],expected_revision=task['revision'],
                    candidate_sha256=task['summary']['candidate_sha256'],command_key='confirm')
                expected = committed['payload']['last_optimized_schedule'][train.train_id]
                for name, arguments in calls.items():
                    local = registry.execute(name,arguments)
                    checks['langchain_'+name] = (local.success and local.solver_metadata['read_provenance']['workspace_version']==committed['version'])
                    receipts.append({'phase':'langchain_confirmed','tool':name,'result':asdict(local)})
                    remote = await query(name,'confirmed',committed['version'])
                    if name in ('get_train_status','query_timetable','network_status'):
                        checks[name+'_matches_confirmed_clocks'] = len(remote['delay_statistics']['stops'])==len(expected) and all(
                            (actual['arrival_time'],actual['departure_time'])==(row['arrival_time'],row['departure_time'])
                            for actual,row in zip(remote['delay_statistics']['stops'],expected))
                local = registry.execute('query_timetable',calls['query_timetable'])
                rendered = render_train_timetable({'tool':'query_timetable','success':local.success,
                    'data':local.delay_statistics,'read_provenance':local.solver_metadata['read_provenance']})
                checks['backend_render_has_actual_version'] = committed['version'] in rendered
                checks['baseline_objects_unchanged'] = digest([train.model_dump(mode='json') for train in trains])==original_trains_sha256
                checks['actual_solver_and_validation'] = (task['state']=='awaiting_confirmation'
                    and candidate['l4_result']['validation_result']['is_valid'] is True
                    and candidate['l4_result']['policy_decision']['decision']=='accept')
                reset = workspace.reset('query-validation',expected_version=committed['version'],command_key='reset')
                reset_result = await query('query_timetable','reset',reset['version'])
                checks['same_mcp_process_follows_reset'] = reset_result['delay_statistics']==baseline['delay_statistics']
                local_reset = registry.execute('query_timetable',calls['query_timetable'])
                checks['same_registry_follows_reset'] = local_reset.solver_metadata['read_provenance']['workspace_version']==reset['version']
    (output/'receipts.json').write_text(json.dumps(receipts,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report = {'passed':all(checks.values()),'kind':'actual_committed_workspace_queries',
        'checks':checks,'protocol_version':initialized.protocol_version,'mcp_tool_count':len(tools),
        'solver':'fcfs','physical_generations':0,'production_timetable_committed':False}
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


def main():
    import anyio
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    anyio.run(validate,args.output)


if __name__=='__main__':main()
