"""Continue from an actual saved candidate through Light, confirmation and rolling."""
import argparse
import json
from pathlib import Path
from threading import Event, Thread
import time
from unittest.mock import patch
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,required=True);parser.add_argument('--candidate-record',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve();checks={};started=time.perf_counter()
    from harness.state_backup import restore_backup,create_backup
    receipt=restore_backup(args.bundle,root/'restored')
    from config import DispatchEnvConfig
    config=DispatchEnvConfig._load_config();config['harness']['state_dir']=receipt['harness_state_dir'];config['app']['chat_store_path']=receipt['chat_store_path']
    from harness.memory_store import MemoryStore
    from railway_agent.orchestration.rolling_execution import RollingExecution
    from solver.rolling_horizon import ScheduleState
    from web.conversation_store import get_conversation_store
    from web.dispatch_service import get_dispatch_service
    source=json.loads(args.candidate_record.read_text(encoding='utf-8'))['task'];owner=source['owner'];task_id=source['id']
    service=get_dispatch_service();tasks=service.store;chats=get_conversation_store()
    chats.read(owner,source['session_id']) # Upgrade the actual prior schema before HTTP starts.
    workspace=service.workspace(source['workspace_id']);candidate=service.candidate_record(owner,task_id)
    checks['actual_restored_candidate_preserved']=candidate['task']['summary']['candidate_sha256']==source['summary']['candidate_sha256']
    checks['restored_read_does_not_load_model']=service._engine is None
    task=tasks.read(owner,task_id);command={'expected_revision':task['revision'],'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'replay-confirm'}
    third=next(row for row in tasks.list(owner) if row['state']=='queued' and 'rolling_request' in row['request'])
    used_memory=service.used_memory(owner,task_id)['context']
    from scripts.validate_harness_live import Recorder
    from railway_agent.adapters.local_llm import get_local_engine,init_local_engine
    if not init_local_engine():raise RuntimeError('实际本机模型初始化失败')
    recorder=Recorder(root);recorder.case='actual-product-json-light';recorder.phase='product-http'
    recorder.instrument_generation(get_local_engine())
    from web.app import app
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}))
    def call(path,body=None,cookie='f'*64):
        request=Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Cookie':COOKIE+'='+cookie,'Content-Type':'application/json'})
        try:
            with opener.open(request,timeout=900) as response:return response.status,response.read(),dict(response.headers)
        except HTTPError as error:return error.code,error.read(),dict(error.headers)
    error=None
    try:
        status,raw,_=call('/api/conversations',{})
        session=json.loads(raw)['session_id']
        status,raw,_=call('/api/agent_chat',{'prompt':'查询G1215列车的时刻表，只需简要报告停站数量。',
            'session_id':session,'request_id':'restored-product-light'})
        (root/'chat_response.json').write_bytes(raw)
        checks['actual_json_light']=status==200 and json.loads(raw).get('mode')=='light' and tasks.read(owner,task_id)['state']=='awaiting_confirmation'
        status,raw,_=call('/api/conversations/'+session+'/observations')
        detail=json.loads(raw)['observations'];(root/'chat_observation.json').write_bytes(raw)
        checks['json_model_is_persisted']=status==200 and detail['models']['recorded_calls']>=1
        checks['json_read_tool_is_persisted']=detail['tools']['recorded_calls']>=1
        checks['foreign_chat_observation_denied']=call('/api/conversations/'+session+'/observations',cookie='a'*64)[0]==404
        for path in ('/api/preprocess_debug','/api/scheduler_comparison','/api/workflow/start'):
            checks['retired_'+path]=call(path,{})[0]==404

        base='/api/dispatch/tasks/'
        status,raw,_=call(base+task_id+'/confirm',command)
        committed=json.loads(raw)
        memory=MemoryStore(tasks)
        checks['actual_confirm_archives_second_task']=status==200 and committed['checkpoint_acknowledged'] and len(memory.list(owner))==2
        checks['used_memory_context_unchanged']=service.used_memory(owner,task_id)['context']==used_memory
        waiting=tasks.read(owner,third['id'])
        checks['restored_queue_waits_for_explicit_review']=waiting['state']=='queued' and waiting['run_id'] is None
        status,raw,_=call(base+third['id']+'/queue-review')
        review=json.loads(raw)['review']
        checks['restored_queue_review_required']=status==200 and review['approval_required']
        entered,release=Event(),Event()
        original_solve=RollingExecution._rolling_solve

        def hold_solver(execution,state):
            entered.set()
            if not release.wait(60):raise TimeoutError('Validation solver gate timed out')
            return original_solve(execution,state)

        with patch.object(RollingExecution,'_rolling_solve',hold_solver):
            try:
                status,_,_=call(base+third['id']+'/activate',{
                    'expected_revision':review['revision'],'review_token':review['review_token']})
                checks['explicit_activation_runs_rolling']=status==202 and entered.wait(30)
                running=tasks.read(owner,third['id'])
                status,raw,_=call(base+task_id+'/confirm',command)
                repeated=json.loads(raw)
                checks['archive_idempotent_while_next_task_running']=(status==200 and running['state']=='running'
                    and repeated['workspace_version']==committed['workspace_version'] and repeated['checkpoint_acknowledged']
                    and len(memory.list(owner))==2)
                checks['queued_task_uses_newly_confirmed_version']=running['workspace_version']==committed['workspace_version']
            finally:release.set()
            deadline=time.monotonic()+120
            while time.monotonic()<deadline:
                third=tasks.read(owner,third['id'])
                if third['state'] not in ('queued','running'):break
                time.sleep(.25)
        checks['actual_third_solver_admitted']=third['state']=='awaiting_confirmation'
        status,raw,_=call(base+third['id']+'/confirm',{
            'expected_revision':third['revision'],'candidate_sha256':third['summary']['candidate_sha256'],'command_key':'replay-third-confirm'})
        third_commit=json.loads(raw)
        reset=workspace.reset(owner,expected_version=third_commit['workspace_version'],command_key='replay-reset')
        checks['actual_three_archives_and_reset']=len(memory.list(owner))==3 and reset['payload']==ScheduleState().to_dict()
        status,raw,_=call(base+task_id+'/confirm',command)
        checks['old_receipt_survives_reset']=status==200 and json.loads(raw)['workspace_version']==committed['workspace_version']
        final=create_backup(receipt['harness_state_dir'],receipt['chat_store_path'],root/'final-bundle')
        checks['post_upgrade_backup_preserves_chat_schema']=next(row for row in final['members'] if row['role']=='conversations')['schema_version']==2
    except Exception as failure:
        error=repr(failure)
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5);service.close(timeout=20)
    report={'passed':error is None and all(checks.values()),'error':error,'kind':'actual_saved_graph_replay_and_product_json_http','checks':checks,
        'source_candidate_sha256':source['summary']['candidate_sha256'],'physical_generations':recorder.generations,
        'seconds':time.perf_counter()-started,'production_timetable_committed':False}
    (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
