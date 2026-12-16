"""Actual HTTP, native rolling graph and FCFS; isolated state, no model stubs.

Controlled gates pause execution before the original solver and one selective
thread-start fault exercises durable admission. No solver result is fabricated.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event, Thread, current_thread
import time
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--rolling-stage-references',action=argparse.BooleanOptionalAction,default=None,
        help='Override the rolling reference write flag in this isolated test process')
    args=parser.parse_args();root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    from config import DispatchEnvConfig
    from harness.ownership import WorkspaceBusy
    harness_config=DispatchEnvConfig._load_config()['harness']
    if args.rolling_stage_references is not None:
        harness_config['rolling_stage_references']=args.rolling_stage_references
    references_enabled=harness_config.get('rolling_stage_references') is True
    from flask import Flask
    from werkzeug.serving import make_server
    from harness.task_store import TaskStore
    from models.data_loader import get_trains_pydantic,get_stations_pydantic
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.orchestration.dispatch_service import DispatchService
    from railway_agent.orchestration.rolling_execution import RollingExecution
    from web import conversation_store
    from web.conversation_api import register_conversation_routes,COOKIE
    from web.task_api import register_task_routes
    from web.workspace_api import register_rolling_horizon_routes
    trains,stations=get_trains_pydantic(),get_stations_pydantic()
    store=TaskStore(root/'tasks.sqlite3');chats=conversation_store.ConversationStore(root/'chats.sqlite3')
    conversation_store._store=chats
    service=DispatchService(store,root,lambda:(trains,stations),LLMWorkflowEngine,chats.owned)
    workspace=service.workspace();baseline=workspace.read()['version']
    app=Flask(__name__);register_conversation_routes(app)
    register_task_routes(app, service_factory=lambda:service)
    register_rolling_horizon_routes(app, service_factory=lambda: service)
    server=make_server('127.0.0.1',0,app,threaded=True)
    server_thread=Thread(target=server.serve_forever,daemon=True);server_thread.start()
    opener=build_opener(ProxyHandler({}));checks={};receipts=[];gates=[Event(),Event()];entered=[Event(),Event()]
    threads=[];original=RollingExecution._rolling_solve
    def gated(instance,state):
        index=len(threads);threads.append(current_thread().name)
        if index<len(gates):
            entered[index].set()
            if not gates[index].wait(60):raise RuntimeError('controlled solver gate timeout')
        return original(instance,state)
    def call(path,body=None,*,cookie='a'*64,headers=None):
        values={'Content-Type':'application/json','Cookie':COOKIE+'='+cookie,**(headers or {})}
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=None if body is None else json.dumps(body,ensure_ascii=False).encode('utf-8'),headers=values)
        try:
            response=opener.open(req,timeout=90)
        except HTTPError as error:response=error
        with response:status=response.status;data=json.loads(response.read())
        receipts.append({'path':path,'status':status,'response':data})
        return status,data
    def wait_task(task_id,state):
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            task=store.read(hashlib.sha256(('a'*64).encode()).hexdigest(),task_id)
            if task['state']==state:
                # The task row can become visible before the worker releases its workspace.
                try:
                    with workspace.guard():
                        return store.read(hashlib.sha256(('a'*64).encode()).hexdigest(),task_id)
                except WorkspaceBusy:
                    time.sleep(.05)
                    continue
            if task['state'] not in ('queued','running','stop_requested'):raise RuntimeError('unexpected task state '+task['state'])
            time.sleep(.05)
        raise TimeoutError('task did not reach '+state)
    stop=trains[0].schedule.stops[0]
    payload={'train_id':trains[0].train_id,'station_code':stop.station_code,
        'time':stop.arrival_time,'delay_minutes':5,'request_key':'background-first'}
    started=time.perf_counter();error=None;reference_rows=None
    try:
        bad={'Host':f'rebound.invalid:{server.server_port}','Origin':f'http://rebound.invalid:{server.server_port}'}
        checks['foreign_host_get_rejected']=call('/api/conversations',headers=bad)[0]==403
        checks['matching_foreign_origin_host_post_rejected']=call('/api/conversations',{},headers=bad)[0]==403
        checks['normal_local_session_allowed']=call('/api/conversations',{})[0]==201
        checks['normal_cross_origin_post_rejected']=call('/api/conversations',{},headers={'Origin':'http://other.invalid'})[0]==403
        checks['malformed_or_deceptive_host_rejected']=all(call('/api/conversations',headers={'Host':host})[0]==403
            for host in ('user@localhost','localhost:70000','localhost.evil.invalid'))
        with patch.object(RollingExecution,'_rolling_solve',gated):
            status,first=call('/api/rolling_horizon/dispatch',payload);first=first['task']
            checks['rolling_returns_202_before_solver_release']=status==202 and not gates[0].is_set()
            checks['actual_solver_on_common_worker']=entered[0].wait(10) and threads==['karail-dispatch-worker']
            checks['disconnect_does_not_end_task']=call('/api/dispatch/tasks/'+first['id'])[1]['task']['state']=='running'
            checks['rolling_revision_capability_explicit']=call('/api/dispatch/tasks/'+first['id'])[1]['task']['input_revision_supported'] is False
            status,duplicate=call('/api/rolling_horizon/dispatch',payload)
            checks['duplicate_submission_same_task']=status==202 and duplicate['task']['id']==first['id']
            second=call('/api/rolling_horizon/dispatch',dict(payload,request_key='background-second'))[1]['task']
            checks['second_task_waits_fifo']=second['state']=='queued' and not entered[1].is_set()
            task_path='/api/dispatch/tasks/'+second['id']
            status,listed=call('/api/dispatch/tasks')
            checks['owned_task_list']=status==200 and {row['id'] for row in listed['tasks']}=={first['id'],second['id']}
            status,index=call('/api/dispatch/tasks?view=workbench')
            checks['workbench_index_only_transports_owned_task_ids']=(status==200
                and {row['id'] for row in index['tasks']}=={first['id'],second['id']}
                and all(set(row)=={'id'} for row in index['tasks']))
            status,foreign=call('/api/dispatch/tasks',cookie='b'*64)
            checks['foreign_task_list_empty']=status==200 and foreign['tasks']==[]
            status,detail=call(task_path)
            checks['original_rolling_input_retained']=status==200 and detail['task']['request']['rolling_request']=={
                key:value for key,value in dict(payload,request_key='background-second').items() if key!='request_key'}
            status,event_page=call(task_path+'/events')
            checks['queued_event_persisted']=status==200 and event_page['events'][0]['kind']=='task_queued'
            status,next_page=call(task_path+'/events?after='+str(event_page['next_cursor']))
            checks['event_cursor_has_no_duplicates']=status==200 and next_page['events']==[]
            checks['invalid_event_cursor_rejected']=call(task_path+'/events?after=-1')[0]==400
            status,workbench=call(task_path+'/workbench')
            checks['workbench_projects_queue_and_cursor']=(status==200 and workbench['actions']['queue']=='activate'
                and workbench['actions']['input'] is None and workbench['next_cursor']==event_page['next_cursor'])
            checks['workbench_cursor_has_no_duplicates']=call(task_path+'/workbench?after='+str(workbench['next_cursor']))[1]['events']==[]
            checks['invalid_workbench_cursor_rejected']=call(task_path+'/workbench?after=-1')[0]==400
            checks['foreign_task_stop_rejected']=call(task_path+'/stop',{},cookie='b'*64)[0]==404
            checks['cross_origin_task_stop_rejected']=call(task_path+'/stop',{},headers={'Origin':'http://untrusted.invalid'})[0]==403
            gates[0].set();first=wait_task(first['id'],'awaiting_confirmation')
            checks['candidate_awaits_separate_confirmation']=workspace.read()['version']==baseline and not entered[1].is_set()
            checks['foreign_owner_task_rejected']=call('/api/dispatch/tasks/'+first['id'],cookie='b'*64)[0]==404
            command={'expected_revision':first['revision'],'candidate_sha256':first['summary']['candidate_sha256'],'command_key':'first-confirm'}
            checks['stale_confirmation_rejected']=call('/api/rolling_horizon/confirm/'+first['id'],dict(command,expected_revision=0))[0]==409
            with workspace.guard():
                status,busy=call('/api/rolling_horizon/confirm/'+first['id'],command)
                checks['busy_confirmation_preserves_workspace']=(
                    status==409 and busy.get('state_committed') is False and workspace.read()['version']==baseline)
            status,confirmed=call('/api/rolling_horizon/confirm/'+first['id'],command)
            if status != 200:
                raise RuntimeError(f"First confirmation returned HTTP {status}: {confirmed.get('message')}")
            checks['confirm_receipt_before_next_solver_release']=status==200 and confirmed['state_committed'] and not gates[1].is_set()
            checks['next_solver_on_common_worker']=entered[1].wait(10) and threads[1]=='karail-dispatch-worker'
            gates[1].set();second=wait_task(second['id'],'awaiting_confirmation')
            checks['second_uses_first_confirmed_version']=second['workspace_version']==confirmed['workspace_version']
            with patch.object(workspace.versions,'record_checkpoint_ack',
                              side_effect=sqlite3.OperationalError('controlled checkpoint receipt ledger outage')):
                status,second_confirm=call('/api/rolling_horizon/confirm/'+second['id'],{
                    'expected_revision':second['revision'],'candidate_sha256':second['summary']['candidate_sha256'],'command_key':'second-confirm'})
            if status != 200:
                raise RuntimeError(f"Second confirmation returned HTTP {status}: {second_confirm.get('message')}")
            checks['second_actual_candidate_committed']=status==200 and second_confirm['state_committed'] and workspace.read()['payload']['stage']==2
            path='/api/dispatch/tasks/'+second['id']
            completed=call(path)[1]['task']
            checks['committed_candidate_reports_pending_ack']=completed['state']=='completed' and not second_confirm['checkpoint_acknowledged']
            checks['workbench_offers_receipt_repair_without_confirm']=call(path+'/workbench')[1]['actions']['sync_receipt'] is True
            status,synced=call(path+'/confirm',{'action':'sync_receipt','expected_revision':completed['revision']})
            checks['same_commit_receipt_can_be_repaired']=status==200 and synced['checkpoint_acknowledged'] and synced['workspace_version']==second_confirm['workspace_version']
            status,reset=call('/api/rolling_horizon/reset',{'expected_version':second_confirm['workspace_version'],'command_key':'debug-reset'})
            checks['debug_reset_keeps_baseline']=status==200 and workspace.read()['payload']['stage']==0
        service.close(timeout=10)
        original_start=Thread.start
        def fail_worker(thread,*a,**kw):
            if thread.name=='karail-dispatch-worker':raise RuntimeError('controlled worker start failure')
            return original_start(thread,*a,**kw)
        with patch.object(Thread,'start',fail_worker):
            status,failed=call('/api/rolling_horizon/dispatch',dict(payload,request_key='startup-fault'))
        task=failed['task']
        checks['failed_start_preserves_202_queue_receipt']=status==202 and task['state']=='queued' and task['execution_notice']['retry_action']=='activate'
        checks['explicit_activation_accepted']=call('/api/dispatch/tasks/'+task['id']+'/activate',{})[0]==202
        wait_task(task['id'],'awaiting_confirmation')
        checks['explicit_activation_runs_actual_graph']=service._engine is None and (root/'rolling_checkpoints.sqlite3').is_file()
        checks['stop_uses_application_lifecycle']=call('/api/rolling_horizon/stop/'+task['id'],{})[0]==200
        owner=hashlib.sha256(('a'*64).encode()).hexdigest()
        checks['stop_persisted_on_database_reopen']=TaskStore(store.path).read(owner,task['id'])['state']=='terminated'
        checks['stop_keeps_committed_graph']=workspace.read()['version']==reset['workspace_version']
        checks['heavy_engine_not_initialized']=service._engine is None
        service.close(timeout=10)
        old_id=RollingExecution(workspace).enqueue(hashlib.sha256(('a'*64).encode()).hexdigest(),
            {key:value for key,value in payload.items() if key!='request_key'},request_key='queued-before-process-exit')
        # Actual new interpreter checks the cold-queue barrier without executing
        # models or claiming a task. The HTTP phase below reviews the same input.
        code='''import json,sys
from pathlib import Path
from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.dispatch_service import DispatchService
from web.conversation_store import ConversationStore
root=Path(sys.argv[1]);tasks=TaskStore(root/'tasks.sqlite3');chats=ConversationStore(root/'chats.sqlite3')
service=DispatchService(tasks,root,lambda:(get_trains_pydantic(),get_stations_pydantic()),LLMWorkflowEngine,chats.owned)
result=service.run_once()
with tasks._db() as db:state=db.execute('SELECT state FROM tasks WHERE id=?',(sys.argv[2],)).fetchone()['state']
print(json.dumps({'not_started':result is None,'state':state,'engine_uninitialized':service._engine is None}))
service.close()
'''
        child=subprocess.run([sys.executable,'-X','utf8','-B','-c',code,str(root),old_id],
            capture_output=True,text=True,encoding='utf-8',timeout=30,check=True)
        (root/'cold_process_receipt.json').write_text(child.stdout,encoding='utf-8')
        probe=json.loads(child.stdout)
        checks['new_process_does_not_start_old_queue']=probe=={'not_started':True,'state':'queued','engine_uninitialized':True}
        service=DispatchService(store,root,lambda:(trains,stations),LLMWorkflowEngine,chats.owned)
        later=call('/api/rolling_horizon/dispatch',dict(payload,request_key='new-after-cold-start'))[1]['task']
        checks['new_submission_cannot_pass_held_fifo_head']=later['state']=='queued' and service.run_once() is None
        old_view=call('/api/dispatch/tasks/'+old_id)[1]['task']
        checks['backend_exposes_cold_queue_review']=old_view['queue_review_required']
        checks['workbench_cold_queue_requires_review']=call('/api/dispatch/tasks/'+old_id+'/workbench')[1]['actions']['queue']=='review'
        checks['unreviewed_activation_rejected']=call('/api/dispatch/tasks/'+old_id+'/activate',{})[0]==409
        review=call('/api/dispatch/tasks/'+old_id+'/queue-review')[1]['review']
        checks['foreign_queue_review_rejected']=call('/api/dispatch/tasks/'+old_id+'/queue-review',cookie='b'*64)[0]==404
        checks['stale_queue_review_rejected']=call('/api/dispatch/tasks/'+old_id+'/activate',{'expected_revision':review['revision']+1})[0]==409
        checks['revision_alone_cannot_approve_cold_queue']=call('/api/dispatch/tasks/'+old_id+'/activate',{'expected_revision':review['revision']})[0]==409
        checks['stale_service_review_token_rejected']=call('/api/dispatch/tasks/'+old_id+'/activate',{'expected_revision':review['revision'],'review_token':'stale-service-token'})[0]==409
        checks['explicit_queue_review_accepted']=call('/api/dispatch/tasks/'+old_id+'/activate',{'expected_revision':review['revision'],'review_token':review['review_token']})[0]==202
        old=wait_task(old_id,'awaiting_confirmation')
        checks['reviewed_old_input_runs_first']=old['request']==review['request'] and store.read(hashlib.sha256(('a'*64).encode()).hexdigest(),later['id'])['state']=='queued'
        call('/api/rolling_horizon/stop/'+old['id'],{})
        wait_task(later['id'],'awaiting_confirmation')
        checks['fifo_continues_after_reviewed_head_stops']=call('/api/rolling_horizon/stop/'+later['id'],{})[0]==200
        # Explicit infrastructure fault; all computation after its restoration
        # is the original snapshot/FCFS/L4 implementation, not a result fixture.
        prior_version=workspace.read()['version']
        with patch.object(RollingExecution,'_rolling_solve',side_effect=RuntimeError('controlled L3 diagnosis outage')):
            status,faulted=call('/api/rolling_horizon/dispatch',dict(payload,request_key='diagnosis-recovery'))
            failed=wait_task(faulted['task']['id'],'recovery_pending')
        base='/api/dispatch/tasks/'+failed['id']
        review=call(base+'/recovery')[1]['recovery']
        checks['actual_recovery_error_in_summary']='controlled L3 diagnosis outage' in review['execution_error'] and 'controlled L3 diagnosis outage' in review['display_text']
        checks['actual_recovery_preserves_snapshot_and_l3_choice']=review['persisted_stages']==['snapshot'] and review['expected_next_stage']=='L3' and review['resume_allowed'] is True
        handoff=call(base+'/handoff')[1]['handoff']
        checks['rolling_error_not_invented_as_automatic_solver_failure']=handoff['status']=='not_recorded' and handoff['terminal'] is None and 'controlled L3 diagnosis outage' in handoff['display_text']
        checks['foreign_recovery_diagnosis_rejected']=call(base+'/recovery',cookie='b'*64)[0]==404
        resume={'expected_revision':review['revision'],'expected_next_stage':review['expected_next_stage'],'command_key':'diagnosis-resume'}
        checks['stale_recovery_summary_rejected']=call(base+'/resume',dict(resume,expected_revision=review['revision']+1))[0]==409
        with patch.object(RollingExecution,'_rolling_solve',side_effect=RuntimeError('controlled repeat L3 outage')):
            status,failed_command=call(base+'/resume',dict(resume,command_key='controlled-repeat-outage'))
            deadline=time.monotonic()+60
            while True:
                attempt=call(base+'/commands/'+failed_command['command']['id'])[1]['command']
                if attempt['state'] not in ('queued','running'):break
                if time.monotonic()>deadline:raise TimeoutError('Repeated L3 outage receipt did not finish')
                time.sleep(.1)
        updated=call(base+'/recovery')[1]['recovery']
        checks['repeated_outage_reports_failed_command_and_fresh_review']=(status==202 and attempt['state']=='failed'
            and updated['revision']>review['revision'] and updated['expected_next_stage']=='L3')
        resume['expected_revision']=updated['revision']
        with patch.object(RollingExecution,'_rolling_snapshot',side_effect=AssertionError('actual saved snapshot was replayed')):
            status,command=call(base+'/resume',resume)
            checks['resume_returns_owned_command_receipt']=status==202 and command['command']['projection']=='karail_command_receipt_v1'
            deadline=time.monotonic()+120
            while True:
                row=call(base+'/commands/'+command['command']['id'])[1]['command']
                if row['state'] not in ('queued','running'):break
                if time.monotonic()>deadline:raise TimeoutError('Actual L3 recovery command did not finish')
                time.sleep(.1)
            resumed=store.read(hashlib.sha256(('a'*64).encode()).hexdigest(),failed['id'])
        checks['actual_l3_resume_without_snapshot_replay']=row['state']=='completed' and resumed['state']=='awaiting_confirmation'
        candidate=workspace.candidate(resumed)
        checks['actual_resumed_candidate_passes_program_admission']=candidate['l4_result']['validation_result']['is_valid'] is True and candidate['l4_result']['policy_decision']['decision']=='accept'
        checks['recovery_does_not_publish_or_initialize_model']=workspace.read()['version']==prior_version and service._engine is None
        (root/'diagnosis_recovery.json').write_text(json.dumps({'review':review,'handoff':handoff,
            'command_id':row['id'],'task_state_after_resume':resumed['state']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        call(base+'/stop',{})
        with closing(sqlite3.connect(root/'rolling_checkpoints.sqlite3')) as db:
            reference_rows=sum(db.execute(f"SELECT COUNT(*) FROM {table} WHERE type GLOB 'karail_stage_refs_*'").fetchone()[0]
                               for table in ('checkpoints','writes'))
        checks['checkpoint_write_format_matches_effective_config']=(reference_rows>0)==references_enabled
    except BaseException as exception:
        error=f'{type(exception).__name__}: {exception}'
        raise
    finally:
        for gate in gates:gate.set()
        service.close(timeout=10);server.shutdown();server.server_close();server_thread.join(5)
        (root/'receipts.json').write_text(json.dumps(receipts,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        report={'passed':bool(checks) and all(checks.values()) and error is None,'checks':checks,'error':error,'seconds':time.perf_counter()-started,
            'physical_generations':0,'actual_solver':'fcfs','controlled_solver_gates':2,'controlled_worker_start_fault':True,
            'reference_writes_enabled':references_enabled,'reference_rows':reference_rows,
            'production_timetable_committed':False,'kind':'actual_http_common_rolling_lifecycle'}
        (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
