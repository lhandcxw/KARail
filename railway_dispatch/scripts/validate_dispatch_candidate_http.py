"""Read the exact real background-run candidate through the repaired HTTP codec."""
import argparse
import hashlib
import json
from pathlib import Path
from threading import Thread
from urllib.request import build_opener,ProxyHandler,Request
from urllib.error import HTTPError

from flask import Flask
from werkzeug.serving import make_server
from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.dispatch_service import DispatchService
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from web.conversation_store import ConversationStore
from web.conversation_api import register_conversation_routes,COOKIE
from web.task_api import register_task_routes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    args=parser.parse_args()
    store=TaskStore(args.directory/'tasks.sqlite3');chats=ConversationStore(args.directory/'chats.sqlite3')
    service=DispatchService(store,args.directory,lambda:(get_trains_pydantic(),get_stations_pydantic()),LLMWorkflowEngine,chats.owned)
    owner=hashlib.sha256(('f'*64).encode()).hexdigest()
    task=next(t for t in store.list(owner) if t['state']=='completed')
    app=Flask(__name__);register_conversation_routes(app)
    register_task_routes(app, service_factory=lambda:service)
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));checks={}
    def get(path,token='f'*64):
        try:
            with opener.open(Request(f'http://127.0.0.1:{server.server_port}/api/dispatch/tasks/'+task['id']+path,
                headers={'Cookie':f'{COOKIE}={token}'}),timeout=30) as response:return response.status,json.loads(response.read())
        except HTTPError as error:return error.code,json.loads(error.read())
    try:
        status,body=get('/candidate')
        checks['typed_candidate_serializes']=status==200 and isinstance(body.get('candidate',{}).get('accident_card'),dict)
        candidate=body.get('candidate',{})
        checks['actual_schedule_and_validation_present']=status==200 and bool(candidate.get('l3_result',{}).get('skill_execution_result',{}).get('optimized_schedule')) and candidate.get('l4_result',{}).get('validation_result',{}).get('is_valid') is True
        checks['historical_commit_readable']=status==200 and body['task']['state']=='completed'
        checks['other_owner_denied']=get('/candidate',token='e'*64)[0]==404
        status,execution=get('/execution')
        checks['native_commit_completed']=status==200 and execution['execution']['execution_done']
        status,inputs=get('/inputs')
        checks['original_input_preserved']=status==200 and inputs['inputs'][0]['request']['user_input']==task['request']['user_input']
        checks['no_engine_constructed']=service._engine is None
        plan=service.checked_plan(owner,task['session_id'])
        checks['checked_plan_reuse_without_models']=plan is not None and plan['task_id']==task['id'] and service._engine is None
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
    report={'passed':all(checks.values()),'checks':checks,'kind':'actual_background_candidate_http_reverification',
        'model_generations':0,'solver_replays':0,'task_id':task['id']}
    (args.directory/'candidate_http_reverified.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
