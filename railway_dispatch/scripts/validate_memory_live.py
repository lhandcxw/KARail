"""Real confirmed archive, BGE hybrid retrieval, product chat and model consumption."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.request import Request,build_opener,ProxyHandler


def l2_tool_evidence_matches(state, audit, candidate):
    """Compare the task ledger with all L2 rounds and the candidate with its own round."""
    def call_ids(result):
        return {row['execution_id'] for row in result.get('tool_evidence', {}).get('calls', [])}

    control = state['dispatch']
    rounds = [call_ids(record['L2']['payload']) for record in control['history']]
    ledger = {row['execution_id'] for row in audit['calls'] if row['stage'] == 'L2'}
    if set().union(*rounds) != ledger:
        return False
    reference = control['candidate_ref']
    selected = call_ids(candidate['l2_result'])
    return selected == rounds[reference['index']] if reference['kind'] == 'iteration' else (
        reference['kind'] == 'terminal' and not selected)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--state-and-entry',action='store_true',help='Also validate request observations, snapshot restore and a third queued disturbance')
    parser.add_argument('--controlled-l3-outage', action='store_true',
                        help='Disable solver acquisition for the first Heavy L3 call, then use the real implementation')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve()
    from config import DispatchEnvConfig
    cfg=DispatchEnvConfig._load_config();cfg['harness']['state_dir']=str(root);cfg['app']['chat_store_path']=str(root/'chats.sqlite3')
    from railway_agent.adapters.local_llm import get_local_engine, init_local_engine
    from railway_agent.orchestration.stage_assembly import DispatchStages
    from scripts.validate_harness_live import Recorder
    if not init_local_engine():
        raise RuntimeError('实际本机模型初始化失败')
    recorder=Recorder(root);recorder.case='actual_memory_mainline';recorder.phase='product_route'
    recorder.instrument_generation(get_local_engine())
    from web.app import app,all_trains
    from web.dispatch_service import get_dispatch_service
    from web.conversation_api import COOKIE
    from harness.memory_store import MemoryStore
    from werkzeug.serving import make_server
    service=get_dispatch_service();workspace=service.workspace()
    fault_calls = []
    if args.controlled_l3_outage:
        from unittest.mock import patch

        create_stages = service.engine_factory

        def observe_factory():
            stages = create_stages()
            execute = stages.layer3.execute

            def schedule(**kwargs):
                if not fault_calls:
                    fault_calls.append('solver_factory_unavailable_once')
                    with patch.object(stages.layer3, '_get_scheduler', return_value=None):
                        return execute(**kwargs)
                return execute(**kwargs)

            stages.layer3.execute = schedule
            return stages

        service.engine_factory = observe_factory
    token='f'*64;owner=hashlib.sha256(token.encode()).hexdigest();train=all_trains[0];stop=train.schedule.stops[0]
    first=workspace.submit_rolling(owner,{'train_id':train.train_id,'station_code':stop.station_code,
        'time':stop.arrival_time,'delay_minutes':5,'solver':'fcfs'},request_key='actual-confirmed-memory')
    memory=MemoryStore(service.store);checks={'unconfirmed_not_archived':memory.list(owner)==[]}
    committed=workspace.confirm(owner,first['id'],expected_revision=first['revision'],
        candidate_sha256=first['summary']['candidate_sha256'],command_key='confirm-seed')
    archived=memory.list(owner);checks['confirmed_archived_once']=len(archived)==1
    checks['compact_metrics_not_train_arrays']=all(not isinstance(value,(dict,list)) for value in archived[0]['record']['facts']['metrics'].values())
    checks['foreign_owner_has_no_episode']=memory.list('foreign-owner')==[]
    next_stop=committed['payload']['last_optimized_schedule'][train.train_id][1]
    name=train.schedule.stops[1].station_name
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));started=time.perf_counter();error=None
    def call(path,body=None,cookie=token):
        request=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Content-Type':'application/json','Cookie':COOKIE+'='+cookie})
        try:
            with opener.open(request,timeout=900) as response:return response.status,response.read()
        except HTTPError as error:return error.code,error.read()
    try:
        _,raw=call('/api/conversations',{});session=json.loads(raw)['session_id']
        service_day=workspace.service_date.strftime('%Y年%m月%d日')
        prompt=f'{service_day}{next_stop["arrival_time"]}，{train.train_id}列车在{name}站发生信号设备故障，预计持续2分钟。请调整运行图，优化总延误。'
        status,raw=call('/api/agent_chat_stream',{'prompt':prompt,'session_id':session,'request_id':'actual-memory-chat','optimization_objective':'min_total_delay'})
        (root/'chat_sse.txt').write_bytes(raw)
        events=[json.loads(line[6:]) for line in raw.decode().splitlines() if line.startswith('data: ')]
        result=next((event['data'] for event in events if event.get('type')=='result'),{})
        checks['actual_chat_enqueues_task']=status==200 and result.get('mode')=='dispatch_task'
        task_id=result['task_id'];base='/api/dispatch/tasks/'+task_id;deadline=time.monotonic()+1200
        live_backup_checked=False
        while time.monotonic()<deadline:
            _,raw=call(base);task=json.loads(raw)['task']
            if args.state_and_entry and task['state']=='running' and not live_backup_checked:
                from harness.state_backup import create_backup
                from harness.ownership import WorkspaceBusy
                try:create_backup(root,root/'chats.sqlite3',root/'must-refuse-active')
                except WorkspaceBusy:checks['live_heavy_backup_rejected']=True
                else:checks['live_heavy_backup_rejected']=False
                live_backup_checked=True
            if task['state'] not in ('queued','running','stop_requested'):break
            time.sleep(.5)
        checks['memory_augmented_task_admitted']=task['state']=='awaiting_confirmation'
        checks['native_stage_assembly']=isinstance(service._engine, DispatchStages)
        checks['legacy_engine_not_imported']='railway_agent.llm_workflow_engine' not in sys.modules
        from railway_agent.orchestration.execution_checkpoints import inspect_execution, locate_execution

        view = inspect_execution(locate_execution(root, task))
        if args.controlled_l3_outage:
            from railway_agent.orchestration.codec import decode_result

            history = view.state['dispatch']['history']
            first_l3 = decode_result('L3', history[0]['L3'])['skill_execution_result']
            checks['first_actual_l3_failed_once'] = fault_calls == ['solver_factory_unavailable_once'] and first_l3['success'] is False
            checks['actual_failure_feedback_replanned'] = len(history) > 1 and bool(history[0].get('feedback'))
            (root/'feedback_run.json').write_text(json.dumps({'rounds': len(history),
                'first_feedback': history[0].get('feedback'), 'fault_calls': fault_calls},
                ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        status,raw=call(base+'/memory');used=json.loads(raw)
        (root/'used_memory.json').write_text(json.dumps(used,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        context=used.get('memory',{}).get('context') or {}
        episodes=context.get('long_term',{}).get('experiences',{})
        checks['actual_hybrid_keyword_vector']=episodes.get('backend')=='existing_hybrid_keyword_vector'
        checks['confirmed_episode_injected']=archived[0]['id'] in context.get('prompt_selection',{}).get('episode_ids',[])
        checks['metric_scope_in_retrieved_excerpt']=all('includes_baseline_model_adjustments_not_incident_attribution' in source['excerpt'] for source in episodes.get('sources',[]))
        checks['real_conversation_short_memory']=context.get('prompt_selection',{}).get('short_messages',0)>=2
        checks['working_version_bound']=context.get('working',{}).get('workspace_version')==committed['version']
        status,raw=call(base+'/candidate');candidate=json.loads(raw)
        (root/'candidate_http.json').write_bytes(raw)
        checks['new_incident_not_overwritten_by_memory']=(status==200 and candidate['candidate']['accident_card']['expected_duration']==2)
        checks['current_explicit_objective_preserved']=candidate['candidate']['l2_result']['planner_decision']['optimization_objective']=='min_total_delay'
        status,raw=call(base+'/tools');audit=json.loads(raw)['audit']
        (root/'tool_audit.json').write_bytes(raw)
        prequeries=[row for row in audit['calls'] if row['actor']=='program_prequery']
        checks['actual_l2_prequeries_audited']=status==200 and {'query_portfolio'}<=set(row['tool'] for row in prequeries)
        checks['retired_oracle_not_prequeried']=all(row['tool']!='query_oracle_stats' for row in audit['calls'])
        checks['retired_oracle_not_in_new_planning_evidence']='query_oracle_stats' not in candidate['candidate']['l2_result']['tool_evidence']['results']
        checks['tool_events_paired_and_stage_bound']=bool(prequeries) and all(row['has_start'] and row['has_terminal'] and row['stage']=='L2' for row in prequeries)
        checks['tool_execution_ids_distinct']=len({row['execution_id'] for row in audit['calls']})==len(audit['calls'])
        checks['l2_tool_evidence_matches_task_ledger']=l2_tool_evidence_matches(view.state, audit, candidate['candidate'])
        checks['foreign_tool_audit_rejected']=call(base+'/tools',cookie='a'*64)[0]==404
        checks['foreign_memory_read_rejected']=call(base+'/memory',cookie='a'*64)[0]==404
        status,raw=call(base+'/memory/search',{'query':'徐水东 XSD 信号故障 已确认经验'})
        preview=json.loads(raw);(root/'memory_preview.json').write_bytes(raw)
        checks['preview_is_advisory']=status==200 and preview.get('preview_only') is True and preview['memory']['authority']['retrieval_advisory_only'] is True
        checks['knowledge_route_retained']=preview['memory']['long_term']['knowledge']['status'] in ('retrieved','no_match')
        if args.state_and_entry:
            from harness.state_backup import create_backup,restore_backup
            from harness.task_store import TaskStore
            from web.conversation_store import ConversationStore
            from railway_agent.orchestration.dispatch_service import DispatchService
            from models.data_loader import get_trains_pydantic,get_stations_pydantic
            from solver.rolling_horizon import ScheduleState
            # This uses the actual tokenizer only; it does not replace generation.
            original_context_limit=cfg['harness']['context_total_tokens']
            cfg['harness']['context_total_tokens']=128
            try:
                from harness.context_budget import history_boundary
                with history_boundary(3):
                    _,_,selection=get_local_engine()._budgeted_tokenize([
                        {'role':'system','content':'保留当前事实'}, {'role':'user','content':'旧历史 '*2000},
                        {'role':'assistant','content':'旧回复'}, {'role':'user','content':'当前事故持续2分钟'}],16)
            finally:cfg['harness']['context_total_tokens']=original_context_limit
            (root/'actual_tokenizer_budget.json').write_text(json.dumps(selection,ensure_ascii=False,indent=2),encoding='utf-8')
            checks['actual_tokenizer_removes_only_old_turn']=selection['removed_history_messages']==2 and selection['input_tokens']+16<=128
            _,raw=call('/api/conversations/'+session+'/observations');observations=json.loads(raw)['observations']
            (root/'chat_observations.json').write_bytes(raw)
            checks['actual_entry_model_recorded']=observations['models']['recorded_calls']>=1
            checks['actual_context_budget_recorded']=all(row['context_budget'] and row['context_budget']['input_tokens']+row['max_new_tokens']<=row['context_budget']['total_limit'] for row in observations['models']['calls'])
            checks['foreign_chat_observations_rejected']=call('/api/conversations/'+session+'/observations',cookie='a'*64)[0]==404
            _,usage_raw=call(base+'/usage');usage=json.loads(usage_raw)['usage']
            checks['request_task_generations_not_double_counted']=not({row['call_id'] for row in observations['models']['calls']}&{row['call_id'] for row in usage['calls']})
            third_stop=candidate['candidate']['l3_result']['skill_execution_result']['optimized_schedule'][train.train_id][2]
            third=workspace.submit_rolling(owner,{'train_id':train.train_id,'station_code':third_stop['station_code'],
                'time':third_stop['arrival_time'],'delay_minutes':1,'solver':'fcfs'},request_key='actual-third-disturbance')
            checks['third_disturbance_queued_while_waiting']=third['state']=='queued'
            bundle=create_backup(root,root/'chats.sqlite3',root/'bundle')
            receipt=restore_backup(root/'bundle',root/'restored')
            restored_store=TaskStore(Path(receipt['harness_state_dir'])/'tasks.sqlite3')
            restored_chats=ConversationStore(receipt['chat_store_path'])
            restored=DispatchService(restored_store,receipt['harness_state_dir'],
                lambda:(get_trains_pydantic(),get_stations_pydantic()),DispatchStages.create,restored_chats.owned)
            restored_candidate=restored.candidate_record(owner,task_id)
            checks['restored_candidate_sha_preserved']=restored_candidate['task']['summary']['candidate_sha256']==task['summary']['candidate_sha256']
            checks['restore_does_not_initialize_model']=restored._engine is None
            restored.confirm(owner,task_id,expected_revision=task['revision'],candidate_sha256=task['summary']['candidate_sha256'],command_key='restored-explicit-confirm')
            restored_task=restored_store.read(owner,third['id'])
            # An idle worker may exist after confirmation. Execution is identified
            # by the task's durable state/run, not by thread existence.
            checks['restored_queue_does_not_auto_continue']=(restored_task['state']=='queued'
                and restored_task['run_id'] is None and restored._engine is None)
            restored.close()
            checks['coordinated_actual_graph_files_backed_up']={'tasks.sqlite3','conversations.sqlite3','checkpoints.sqlite3','rolling_checkpoints.sqlite3'}<={row['name'] for row in bundle['members']}
            _,raw=call('/api/conversations',{});light_session=json.loads(raw)['session_id']
            status,raw=call('/api/agent_chat',{'prompt':f'查询{train.train_id}的时刻表，只需简要报告停站数量。','session_id':light_session,'request_id':'actual-state-light'})
            (root/'light_response.json').write_bytes(raw)
            checks['other_conversation_remains_light']=status==200 and json.loads(raw).get('mode')=='light' and service.store.read(owner,task_id)['state']=='awaiting_confirmation'
            _,raw=call('/api/conversations/'+light_session+'/observations');light_observations=json.loads(raw)['observations']
            (root/'light_observations.json').write_bytes(raw)
            checks['actual_light_model_and_tools_recorded']=light_observations['models']['recorded_calls']>=1 and light_observations['tools']['recorded_calls']>=1
        status,raw=call(base+'/confirm',{'expected_revision':task['revision'],'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'confirm-memory-task'})
        checks['confirm_archives_second_task']=status==200 and len(memory.list(owner))==2
        checks['archive_idempotent']=call(base+'/confirm',{'expected_revision':task['revision'],'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'confirm-memory-task'})[0]==200 and len(memory.list(owner))==2
        status,raw=call(base+'/memory');checks['used_context_not_rewritten_after_commit']=json.loads(raw)['memory']['context']==context
        if args.state_and_entry:
            deadline=time.monotonic()+120
            while time.monotonic()<deadline:
                third=service.store.read(owner,third['id'])
                if third['state'] not in ('queued','running'):break
                time.sleep(.25)
            checks['queued_third_uses_second_committed_version']=third['state']=='awaiting_confirmation' and third['workspace_version']==service.store.read(owner,task_id)['summary']['committed_version']
            if third['state']=='awaiting_confirmation':
                third_version=workspace.confirm(owner,third['id'],expected_revision=third['revision'],candidate_sha256=third['summary']['candidate_sha256'],command_key='confirm-third')
                reset=workspace.reset(owner,expected_version=third_version['version'],command_key='debug-reset-after-three')
                checks['three_confirmed_then_explicit_baseline_reset']=len(memory.list(owner))==3 and reset['kind']=='reset' and reset['payload']==ScheduleState().to_dict()
    except Exception as failure:
        error=repr(failure)
    finally:
        service.close();server.shutdown();server.server_close();thread.join(timeout=5)
        report={'passed':error is None and bool(checks) and all(checks.values()),'error':error,'kind':'actual_state_entry_continuous_mainline' if args.state_and_entry else 'actual_five_module_memory_mainline',
            'checks':checks,'physical_generations':recorder.generations,'seconds':time.perf_counter()-started,
            'controlled_faults':fault_calls,
            'production_timetable_committed':False}
        (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
