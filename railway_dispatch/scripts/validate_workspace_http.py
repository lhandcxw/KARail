"""Actual local HTTP, FCFS candidates, confirmation and baseline restore."""
import argparse
import hashlib
import json
import http.client
import time
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,build_opener,ProxyHandler

from flask import Flask
from werkzeug.serving import make_server
from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.dispatch_service import DispatchService
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from railway_agent.orchestration.stage_assembly import DispatchStages
from solver.contract import time_seconds
from web import conversation_store
from web.conversation_api import register_conversation_routes,COOKIE
from web.workspace_api import register_rolling_horizon_routes
from web.task_api import register_task_routes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    trains,stations=get_trains_pydantic(),get_stations_pydantic()
    store=TaskStore(args.output/'tasks.sqlite3')
    chats=conversation_store.ConversationStore(args.output/'chats.sqlite3')
    conversation_store._store=chats
    service=DispatchService(store,args.output,lambda:(trains,stations),DispatchStages.create,chats.owned)
    workspace=service.workspace()
    app=Flask(__name__)
    register_conversation_routes(app)
    register_task_routes(app, service_factory=lambda:service)
    register_rolling_horizon_routes(app, service_factory=lambda: service)
    server=make_server('127.0.0.1',0,app,threaded=True)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));token='d'*64
    checks={}
    def call(path,body=None,cookie=token,origin=None):
        headers={'Content-Type':'application/json','Cookie':f'{COOKIE}={cookie}'}
        if origin:headers['Origin']=origin
        endpoint=path if path.startswith('/') else '/api/rolling_horizon/'+path
        req=Request(f'http://127.0.0.1:{server.server_port}'+endpoint,
            data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with opener.open(req,timeout=90) as response:return response.status,json.loads(response.read())
        except HTTPError as error:return error.code,json.loads(error.read())
    try:
        status,baseline=call('state');checks['initial_state']=status==200 and baseline['stage']==0
        form={'train_id':trains[0].train_id,'station_code':trains[0].schedule.stops[0].station_code,
            'delay_minutes':5,'time':trains[0].schedule.stops[0].arrival_time,'solver':'fcfs','request_key':'http-first'}
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=30)
        connection.request('POST','/api/rolling_horizon/dispatch',body=json.dumps(dict(form,request_key='disconnect')),
            headers={'Content-Type':'application/json','Cookie':f'{COOKIE}={token}'})
        connection.close()  # No response reader and no application stop command.
        deadline=time.monotonic()+60
        detached=None
        owner=hashlib.sha256(token.encode('ascii')).hexdigest()
        while time.monotonic()<deadline:
            tasks=store.list(owner)
            if tasks and tasks[0]['state'] not in ('queued','running'):
                detached=tasks[0];break
            time.sleep(.1)
        checks['http_disconnect_keeps_execution']=detached is not None and detached['state']=='awaiting_confirmation'
        if detached:
            checks['detached_candidate_readable_on_reconnect']=call('candidate/'+detached['id'])[0]==200
            call('stop/'+detached['id'],{})
        with workspace.guard():
            status,queued=call('dispatch',dict(form,request_key='busy-queue'))
            checks['busy_execution_returns_durable_queued_task']=status==202 and queued['task']['state']=='queued'
            status,_=call('stop/'+queued['task']['id'],{})
            checks['queued_task_can_be_explicitly_terminated']=status==200
        status,result=call('dispatch',form)
        identifier=result['task']['id']
        deadline=time.monotonic()+60
        task=store.read(owner,identifier)
        while task['state'] in ('queued','running') and time.monotonic()<deadline:
            time.sleep(.1)
            task=store.read(owner,identifier)
        checks['actual_candidate_without_commit']=(status==202 and result['state_committed'] is False
            and task['state']=='awaiting_confirmation' and workspace.read()['version']==baseline['workspace_version'])
        status,inspection=call('/api/dispatch/tasks/'+identifier+'/execution')
        checks['actual_rolling_native_checkpoint_read']=status==200 and inspection['available'] and inspection['execution']['persisted_stages']==['snapshot','L3','L4']
        status,candidate=call('candidate/'+identifier)
        checks['owned_candidate_evidence']=status==200 and candidate['validation_result']['is_valid'] and candidate['policy_decision']['decision']=='accept'
        checks['other_owner_candidate_denied']=call('candidate/'+identifier,cookie='e'*64)[0]==404
        command={'expected_revision':task['revision'],'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'http-confirm'}
        checks['other_owner_confirmation_denied']=call('confirm/'+identifier,command,cookie='e'*64)[0]==404
        checks['cross_origin_confirmation_denied']=call('confirm/'+identifier,command,origin='http://untrusted.invalid')[0]==403
        checks['stale_confirmation_denied']=call('confirm/'+identifier,dict(command,expected_revision=task['revision']-1))[0]==409
        checks['active_task_blocks_reset']=call('reset',{'expected_version':baseline['workspace_version'],'command_key':'blocked-reset'})[0]==409
        status,committed=call('confirm/'+identifier,command)
        checks['actual_confirm']=status==200 and committed['state_committed'] is True
        status,native=call('/api/dispatch/tasks/'+identifier+'/execution')
        checks['commit_recorded_in_native_checkpoint']=status==200 and native['execution']['execution_done'] and native['execution']['task_state']=='completed'
        status,repeated=call('confirm/'+identifier,command)
        checks['http_confirm_idempotent']=status==200 and repeated['workspace_version']==committed['workspace_version']
        status,current=call('state')
        checks['committed_state_visible']=status==200 and current['stage']==1 and current['workspace_version']==committed['workspace_version']
        status,query=call('query_train/'+trains[0].train_id)
        rows=candidate['optimized_schedule'][trains[0].train_id]
        checks['query_matches_confirmed_candidate']=status==200 and all(a['current_departure']==b['departure_time'] for a,b in zip(query['stops'],rows))
        status,restored=call('reset',{'expected_version':current['workspace_version'],'command_key':'reset-http'})
        checks['reset_new_version']=status==200 and restored['workspace_version']!=current['workspace_version']
        status,final=call('query_train/'+trains[0].train_id)
        checks['reset_exact_original_clocks']=status==200 and all(time_seconds(row['current_arrival'])==time_seconds(row['original_arrival']) and time_seconds(row['current_departure'])==time_seconds(row['original_departure']) for row in final['stops'])
        reopened=EffectiveWorkspace(TaskStore(store.path),args.output,trains,stations)
        checks['reset_persisted_on_reopen']=reopened.initialize()['payload']['stage']==0
    finally:
        server.shutdown();server.server_close();thread.join(timeout=10)
        service.close(timeout=20)
        report={'passed':bool(checks) and all(checks.values()),'checks':checks,'kind':'actual_workspace_http_fcfs_sqlite',
                'actual_models_called':False,'production_timetable_committed':False}
        (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
