"""Actual LangChain tools, background Heavy, HTTP and chat SSE submission."""
import argparse
import hashlib
import json
from pathlib import Path
from threading import Thread
import time
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError

from flask import Flask,g,request
from werkzeug.serving import make_server
from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.dispatch_service import DispatchService
from scripts.validate_harness_live import Recorder,json_data
from web.conversation_store import ConversationStore
from web.conversation_api import register_conversation_routes,COOKIE
from web.task_api import register_task_routes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    trains,stations=get_trains_pydantic(),get_stations_pydantic()
    store=TaskStore(args.output/'tasks.sqlite3');chats=ConversationStore(args.output/'chats.sqlite3')
    recorder=Recorder(args.output);recorder.case,recorder.phase='actual_background_service','background'
    def engine_factory():
        from railway_agent.llm_workflow_engine import LLMWorkflowEngine
        from railway_agent.adapters.local_llm import get_local_engine
        engine=LLMWorkflowEngine();recorder.engine=engine;recorder.instrument_generation(get_local_engine())
        return engine
    service=DispatchService(store,args.output,lambda:(trains,stations),engine_factory,chats.owned)
    token='f'*64;owner=hashlib.sha256(token.encode('ascii')).hexdigest()
    first_chat,second_chat=chats.create(owner),chats.create(owner)
    app=Flask(__name__);register_conversation_routes(app)
    register_task_routes(app, service_factory=lambda:service)
    agent_holder=[]
    @app.post('/actual_chat_stream')
    def actual_chat():
        from web.streaming_v2 import make_streaming_response
        from railway_agent import create_llm_agent
        data=request.get_json()
        if not chats.owned(g.chat_owner,data['session_id']):return {'success':False},404
        if not agent_holder:agent_holder.append(create_llm_agent(trains=trains,stations=stations))
        captured_owner=g.chat_owner
        def submit(text,**kwargs):
            task=service.submit(captured_owner,data['session_id'],data['request_id'],text)
            return {'success':True,'mode':'dispatch_task','ui_action':'render_task','session_id':data['session_id'],
                'task_id':task['id'],'task_state':task['state'],'chat_message':'实际聊天路由已提交持久任务'}
        return make_streaming_response(data['prompt'],data['session_id'],get_agent=lambda:agent_holder[0],
            get_original_schedule=lambda:{},request_id=data['request_id'],dispatch_submitter=submit,
            conversation_store_factory=lambda:chats)
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));checks={};tool_records=[];started=time.perf_counter()
    def call(path,body=None):
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type':'application/json','Cookie':f'{COOKIE}={token}'})
        try:
            with opener.open(req,timeout=600) as response:return response.status,response.read()
        except HTTPError as error:return error.code,error.read()
    prompt=f'2026年11月5日{trains[0].schedule.stops[0].arrival_time}，{trains[0].train_id}列车在{trains[0].schedule.stops[0].station_name}站发生信号设备故障，预计持续5分钟。请调整运行图，优化总延误。'
    try:
        submitted=time.perf_counter()
        status,body=call('/api/dispatch/tasks',{'session_id':first_chat,'request_key':'background-real','user_input':prompt,'optimization_objective':'min_total_delay'})
        task=json.loads(body)['task'];identifier=task['id']
        checks['http_202_without_waiting_for_inference']=status==202 and time.perf_counter()-submitted<5
        deadline=time.monotonic()+900
        while time.monotonic()<deadline and store.read(owner,identifier)['state']=='queued':time.sleep(.2)
        from railway_agent.adapters.skill_registry import SkillRegistry
        from railway_agent.adapters.langchain_tools import observe_tools
        registry=SkillRegistry(trains,stations)
        cases={'get_train_status':{'train_id':trains[0].train_id},'query_timetable':{'train_id':trains[0].train_id},
            'quick_line_overview':{},'network_status':{'query_type':'overview'},
            'check_impact_cascade':{'train_id':trains[0].train_id,'station_code':trains[0].schedule.stops[0].station_code,'delay_minutes':5}}
        before=store.read(owner,identifier)['state']
        with observe_tools(tool_records.append):
            results={name:registry.execute(name,arguments).success for name,arguments in cases.items()}
            bad=registry._langchain_read_tools.invoke('get_train_status',{'train_id':7})
        after=store.read(owner,identifier)['state']
        checks['five_actual_langchain_tools']=all(results.values())
        checks['read_tools_complete_during_heavy']=before=='running' and after=='running'
        checks['invalid_schema_rejected']=bad.status=='error'
        try:
            registry._langchain_read_tools.invoke('dispatch_solve_skill',{})
            checks['write_tool_denied']=False
        except PermissionError:checks['write_tool_denied']=True
        checks['tool_call_pairing']=all(any(e['call_id']==begin['call_id'] and e['status'] in ('completed','failed') for e in tool_records)
            for begin in tool_records if begin['status']=='running')
        while time.monotonic()<deadline:
            task=store.read(owner,identifier)
            if task['state'] not in ('queued','running','stop_requested'):break
            time.sleep(.3)
        checks['actual_heavy_awaiting_confirmation']=task['state']=='awaiting_confirmation'
        checks['actual_model_generations']=recorder.generations>=3
        status,body=call('/api/dispatch/tasks/'+identifier+'/candidate')
        candidate=json.loads(body)
        checks['actual_candidate_readable']=status==200 and candidate['candidate']['l4_result']['validation_result']['is_valid']
        status,raw=call('/actual_chat_stream',{'session_id':second_chat,'request_id':'actual_sse_second','prompt':prompt})
        events=[json.loads(line[6:]) for line in raw.decode().splitlines() if line.startswith('data: ')]
        result=next((e['data'] for e in events if e.get('type')=='result'),{})
        checks['real_chat_routes_to_persistent_queue']=status==200 and result.get('mode')=='dispatch_task'
        second=store.read(owner,result['task_id']) if result.get('task_id') else None
        checks['second_task_waits_for_confirmation']=second is not None and second['state']=='queued'
        command={'expected_revision':task['revision'],'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'confirm-real-background'}
        # Terminate the queued second test task before confirming the first so
        # the validation does not launch an unneeded additional physical run.
        if second:call('/api/dispatch/tasks/'+second['id']+'/stop',{})
        status,body=call('/api/dispatch/tasks/'+identifier+'/confirm',command)
        checks['actual_confirm_and_native_ack']=status==200 and json.loads(body)['checkpoint_acknowledged']
        checks['persisted_completed']=store.read(owner,identifier)['state']=='completed'
    finally:
        service.close();server.shutdown();server.server_close();thread.join(timeout=5)
        report={'passed':bool(checks) and all(checks.values()),'kind':'actual_background_langchain_http_chat',
            'checks':checks,'seconds':time.perf_counter()-started,'physical_generations':recorder.generations,
            'tool_events':tool_records,'production_timetable_committed':False}
        (args.output/'summary.json').write_text(json.dumps(json_data(report),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(json_data(report),ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
