"""Full product routes, actual local inference, background task and confirmed commit.

Only mutable runtime paths are redirected in this process's existing config.
Models, stage handlers, routers, tool execution and HTTP routes remain actual.
"""
import argparse
import json
from pathlib import Path
from threading import Thread
import time
import uuid
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    root=args.output.resolve()
    from config import DispatchEnvConfig
    values=DispatchEnvConfig._load_config()
    values.setdefault('harness',{})['state_dir']=str(root)
    values['app']['chat_store_path']=str(root/'chats.sqlite3')
    from scripts.validate_harness_live import Recorder,json_data
    recorder=Recorder(root);recorder.case,recorder.phase='actual_product_chat_harness','product_route'
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    # Initialize the actual shared model before instrumenting physical generate;
    # get_local_engine alone returns an unloaded singleton on a cold process.
    recorder.engine=LLMWorkflowEngine()
    recorder.instrument_generation(get_local_engine())
    legacy=[];original=LLMWorkflowEngine.execute_full_workflow
    def observe_legacy(self,*a,**kw):
        legacy.append(True)
        return original(self,*a,**kw)
    LLMWorkflowEngine.execute_full_workflow=observe_legacy
    from web.app import app,all_trains
    from web.dispatch_service import get_dispatch_service
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    server=make_server('127.0.0.1',0,app,threaded=True);worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    opener=build_opener(ProxyHandler({}));checks={};started=time.perf_counter()
    def call(path,body=None):
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Content-Type':'application/json','Cookie':f'{COOKIE}={"a"*64}'})
        try:
            with opener.open(req,timeout=900) as response:return response.status,response.read()
        except HTTPError as error:return error.code,error.read()
    try:
        status,body=call('/api/conversations',{})
        session=json.loads(body)['session_id'];checks['actual_conversation_created']=status==201
        train=all_trains[0];stop=train.schedule.stops[0]
        prompt=f'2026年11月5日{stop.arrival_time}，{train.train_id}列车在{stop.station_name}站发生信号设备故障，预计持续5分钟。请调整运行图，优化总延误。'
        status,raw=call('/api/agent_chat_stream',{'prompt':prompt,'session_id':session,'request_id':uuid.uuid4().hex})
        (root/'chat_sse.txt').write_bytes(raw)
        stream=[json.loads(line[6:]) for line in raw.decode('utf-8').splitlines() if line.startswith('data: ')]
        result=next((event['data'] for event in stream if event.get('type')=='result'),{})
        checks['actual_chat_route_returns_durable_task']=status==200 and result.get('mode')=='dispatch_task'
        task_id=result.get('task_id')
        if not task_id:raise RuntimeError('实际聊天路由未返回持久调度任务；原始SSE已保留')
        deadline=time.monotonic()+900
        task=None
        while time.monotonic()<deadline:
            status,body=call('/api/dispatch/tasks/'+task_id);task=json.loads(body)['task']
            if task['state'] not in ('queued','running','stop_requested'):break
            time.sleep(.5)
        checks['background_reaches_confirmation_after_sse_closed']=task['state']=='awaiting_confirmation'
        checks['input_preserved']=task['request']['user_input']==prompt
        status,body=call('/api/dispatch/tasks/'+task_id+'/candidate')
        candidate=json.loads(body)
        (root/'candidate_http.json').write_text(json.dumps(candidate,ensure_ascii=False,indent=2),encoding='utf-8')
        checks['public_candidate_codec']=status==200 and candidate.get('candidate',{}).get('l4_result',{}).get('validation_result',{}).get('is_valid') is True
        status,event_body=call('/api/dispatch/tasks/'+task_id+'/events')
        events=json.loads(event_body)['events']
        checks['actual_persisted_stages']=[event['payload']['stage'] for event in events if event['kind']=='stage' and event['payload']['status']=='completed']==['L1','snapshot','L2','L3','L4']
        status,body=call('/api/dispatch/tasks/'+task_id+'/confirm',{'expected_revision':task['revision'],
            'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'actual-product-confirm'})
        checks['actual_human_command_commits']=status==200 and json.loads(body).get('checkpoint_acknowledged') is True
        status,body=call('/api/dispatch/tasks/'+task_id+'/execution')
        execution=json.loads(body)['execution']
        checks['native_and_ledger_completed']=status==200 and execution['execution_done'] and execution['task_state']=='completed'
        checks['no_legacy_heavy_workflow']=not legacy
        checks['actual_model_calls']=recorder.generations>=4
        status,usage_body=call('/api/dispatch/tasks/'+task_id+'/usage')
        usage=json.loads(usage_body).get('usage',{})
        (root/'model_usage.json').write_text(json.dumps(usage,ensure_ascii=False,indent=2),encoding='utf-8')
        checks['durable_model_call_usage']=(status==200 and usage.get('recorded_calls',0)>=3
            and usage.get('known_output_tokens',0)>0 and usage.get('unfinished_calls')==0)
        for path in ('/static/dispatch_tasks.js','/api/dispatch/tasks?session_id='+session):
            checks[path]=call(path)[0]==200
    finally:
        get_dispatch_service().close();server.shutdown();server.server_close();worker.join(timeout=5)
        report={'passed':bool(checks) and all(checks.values()),'checks':checks,'seconds':time.perf_counter()-started,
            'physical_generations':recorder.generations,'legacy_workflow_calls':len(legacy),
            'kind':'actual_full_product_chat_background_harness','production_timetable_committed':False}
        (root/'summary.json').write_text(json.dumps(json_data(report),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
