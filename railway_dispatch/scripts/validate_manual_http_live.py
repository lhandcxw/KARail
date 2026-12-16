"""Actual product HTTP manual input, rejection, candidate and confirmation."""
import argparse
from copy import deepcopy
import hashlib
import json
import time
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,build_opener,ProxyHandler


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--worker-fault',action='store_true',help='Inject one worker start failure and verify a real pending-task stop')
    parser.add_argument('--stop-entrypoint',choices=['tasks','rolling'],default='tasks')
    parser.add_argument('--governance-audit',action='store_true',help='Stop after actual manual L3 and verify stage/context governance')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve()
    from config import DispatchEnvConfig
    config=DispatchEnvConfig._load_config();config['harness']['state_dir']=str(root)
    config['app']['chat_store_path']=str(root/'chats.sqlite3')
    from web.app import app,all_trains
    from web.dispatch_service import get_dispatch_service
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    service=get_dispatch_service();workspace=service.workspace();initial=workspace.read()
    token='d'*64;owner=hashlib.sha256(token.encode('ascii')).hexdigest()
    train,stop=all_trains[0],all_trains[0].schedule.stops[0]
    task=workspace.submit_rolling(owner,{'train_id':train.train_id,'station_code':stop.station_code,
        'time':stop.arrival_time,'delay_minutes':5,'solver':'fcfs'},request_key='manual-http-source')
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));checks={};receipts=[];error=None
    def call(path,body=None,cookie=token):
        request=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Cookie':COOKIE+'='+cookie,'Content-Type':'application/json'})
        try:
            with opener.open(request,timeout=120) as response:status,payload=response.status,json.loads(response.read())
        except HTTPError as error:status,payload=error.code,json.loads(error.read())
        receipts.append({'path':path,'status':status,'response':payload})
        return status,payload
    def wait_command(identifier):
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            _,response=call(base+'/commands/'+identifier)
            row=response['command']
            if row['state'] not in ('queued','running'):break
            time.sleep(.1)
        if row['state']!='completed':raise RuntimeError('实际人工命令未完成: '+json.dumps(row,ensure_ascii=False))
        proposal=row['result']['proposal']
        return (200 if proposal['state']=='accepted' else 422),{'proposal':proposal}
    def submit_manual(body):
        status,response=call(base+'/manual-proposals',body)
        if status!=202:return status,response
        checks['manual_command_accepted_without_waiting']=True
        return wait_command(response['command']['id'])
    base='/api/dispatch/tasks/'+task['id']
    try:
        status,response=call(base+'/manual-template');template=response['template']
        checks['owned_template_matches_revision']=status==200 and response['task_revision']==task['revision']
        checks['foreign_owner_denied']=call(base+'/manual-template',cookie='e'*64)[0]==404
        invalid=deepcopy(template);invalid['schedule'][train.train_id][0].update(arrival_time=stop.arrival_time,departure_time=stop.departure_time)
        invalid_command={'expected_revision':task['revision'],'command_key':'invalid','proposal':invalid}
        if args.worker_fault:
            from unittest.mock import patch
            real_start=Thread.start
            def fail_dispatch_worker(thread,*a,**kw):
                if thread.name=='karail-dispatch-worker':raise RuntimeError('explicit worker start failure fixture')
                return real_start(thread,*a,**kw)
            with patch('threading.Thread.start',new=fail_dispatch_worker):
                status,response=call(base+'/manual-proposals',invalid_command)
            failed_start=response['command']
            checks['worker_failure_returns_durable_receipt']=status==202 and failed_start['state']=='interrupted'
            service.close()
            checks['close_after_start_failure_is_safe']=True
            status,response=call(base+'/commands/'+failed_start['id']+'/retry',{
                'expected_command_revision':failed_start['revision'],'expected_task_revision':task['revision']})
            checks['failed_start_explicit_retry_accepted']=status==202
            status,rejected=wait_command(failed_start['id'])
        else:status,rejected=submit_manual(invalid_command)
        checks['invalid_manual_rejected_with_diagnostics']=status==422 and rejected['proposal']['state']=='rejected' and rejected['proposal']['summary']['validation_result']['is_valid'] is False
        checks['invalid_keeps_original_candidate']=service.store.read(owner,task['id'])['run_id']==task['run_id']
        checks['invalid_does_not_commit']=workspace.read()['version']==initial['version']
        checks['foreign_workbench_denied']=call(base+'/workbench',cookie='e'*64)[0]==404
        checks['stale_revision_denied']=call(base+'/manual-proposals',{'expected_revision':0,'command_key':'stale','proposal':template})[0]==409
        command={'expected_revision':task['revision'],'command_key':'valid','proposal':template}
        # Stop before dispatching a genuinely queued command; no domain result
        # or database state is fabricated to manufacture a recovery position.
        service.close()
        queued=service.commands.submit(owner,task['id'],'valid','manual',
            {'expected_revision':task['revision'],'proposal':template})
        status,workbench=call(base+'/workbench')
        actions=workbench['actions']
        checks['queued_command_blocks_conflicting_workbench_actions']=(status==200 and actions['stop']
            and not actions['confirm'] and not actions['manual'] and actions['input'] is None
            and queued['id'] in {row['id'] for row in workbench['commands']})
        service.close()
        _,interrupted=call(base+'/commands/'+queued['id']);record=interrupted['command']
        checks['shutdown_keeps_interrupted_command']=record['state']=='interrupted'
        checks['workbench_offers_interrupted_command_review']=queued['id'] in call(base+'/workbench')[1]['actions']['retry_commands']
        checks['interrupted_has_not_replaced_candidate']=service.store.read(owner,task['id'])['run_id']==task['run_id']
        checks['foreign_command_history_denied']=call(base+'/commands/'+queued['id'],cookie='e'*64)[0]==404
        retry={'expected_command_revision':record['revision'],'expected_task_revision':task['revision']}
        stale=dict(retry,expected_command_revision=record['revision']-1)
        checks['stale_command_review_denied']=call(base+'/commands/'+queued['id']+'/retry',stale)[0]==409
        status,response=call(base+'/commands/'+queued['id']+'/retry',retry)
        checks['explicit_retry_accepted']=status==202
        status,accepted=wait_command(queued['id'])
        checks['valid_manual_awaits_confirmation']=status==200 and accepted['proposal']['state']=='accepted' and workspace.read()['version']==initial['version']
        checks['manual_request_idempotent']=submit_manual(command)[1]['proposal']['proposal_id']==accepted['proposal']['proposal_id']
        checks['owned_attempt_history']=len(call(base+'/manual-proposals')[1]['proposals'])==2
        status,candidate=call(base+'/candidate');current=candidate['task']
        checks['candidate_reports_human_producer']=status==200 and candidate['candidate']['l3_result']['producer']=='human'
        checks['program_validation_admitted']=candidate['candidate']['l4_result']['validation_result']['is_valid'] is True
        checks['manual_version_and_provenance']=(current['input_version']=='2' and current['run_id']!=task['run_id']
            and current['summary'].get('producer')=='human')
        status,workbench=call(base+'/workbench')
        checks['admitted_candidate_exposes_separate_confirm']=(status==200 and workbench['actions']['confirm']
            and workbench['task']['revision']==current['revision'] and 'request' not in workbench['task'])
        status,view=call(base+'/candidate-view')
        checks['backend_diagram_and_timetable_view']=(status==200 and view['diagram_view']['contract_version']=='karail.timetable-view.v1'
            and view['task_revision']==current['revision'] and view['candidate_sha256']==current['summary']['candidate_sha256'])
        status,confirmed=call(base+'/confirm',{'expected_revision':current['revision'],
            'candidate_sha256':current['summary']['candidate_sha256'],'command_key':'confirm-manual'})
        checks['human_confirm_commits_and_acknowledges']=status==200 and confirmed['checkpoint_acknowledged'] is True
        checks['native_manual_completion']=call(base+'/execution')[1]['execution']['execution_done'] is True
        checks['effective_schedule_matches_human']=(workspace.read()['payload']['last_optimized_schedule']==
            candidate['candidate']['l3_result']['skill_execution_result']['optimized_schedule'])
        actions=call(base+'/workbench')[1]['actions']
        checks['completed_workbench_has_evidence_without_repeat_submit']=(actions['candidate'] and actions['diagram']
            and not any(actions[key] for key in ('confirm','manual','sync_receipt','stop')))
        if args.worker_fault:
            service.close()
            stop_task=workspace.submit_rolling(owner,{'train_id':train.train_id,'station_code':stop.station_code,
                'time':stop.arrival_time,'delay_minutes':1,'solver':'fcfs'},request_key='pending-command-stop')
            template=service.manual_template(owner,stop_task['id'])['template']
            pending=service.commands.submit(owner,stop_task['id'],'stop-before-validation','manual',
                {'expected_revision':stop_task['revision'],'proposal':template})
            stop_path=('/api/dispatch/tasks/'+stop_task['id']+'/stop' if args.stop_entrypoint=='tasks'
                else '/api/rolling_horizon/stop/'+stop_task['id'])
            status,_=call(stop_path,{})
            checks['http_task_stop_cancels_pending_command']=status==200 and service.commands.store.read(owner,pending['id'])['state']=='canceled'
            checks['canceled_pending_handler_never_runs']=service.commands.run_next() is None and not service.manual_attempts(owner,stop_task['id'])
            checks['stopped_task_is_terminated']=service.store.read(owner,stop_task['id'])['state']=='terminated'
        if args.governance_audit:
            from threading import Event
            from unittest.mock import patch
            from railway_agent.orchestration.manual_timetable import ManualTimetable
            status,created=call('/api/rolling_horizon/dispatch',{'train_id':train.train_id,
                'station_code':stop.station_code,'time':stop.arrival_time,'delay_minutes':1,'request_key':'governance-stop'})
            cancellation_task=created['task']['id'];deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                current=service.store.read(owner,cancellation_task)
                if current['state'] not in ('queued','running'):break
                time.sleep(.1)
            if current['state']!='awaiting_confirmation':raise RuntimeError('governance source candidate not ready')
            base='/api/dispatch/tasks/'+cancellation_task
            template=call(base+'/manual-template')[1]['template'];before=workspace.read()['version']
            import sqlite3
            from railway_agent.orchestration import manual_timetable as manual_module
            from harness.contracts import ExecutionIdentity
            failure=Event();native_scope=manual_module.execution_scope;native_validate=ManualTimetable._validate
            def validate_then_control_failure(instance,state):
                result=native_validate(instance,state);failure.set();return result
            def controlled_scope(context,writer,check_stop,*,seconds):
                def source():
                    if failure.is_set():raise sqlite3.OperationalError('controlled monitor source outage')
                    return check_stop()
                return native_scope(context,writer,source,seconds=seconds)
            with patch.object(ManualTimetable,'_validate',validate_then_control_failure), \
                    patch.object(manual_module,'execution_scope',controlled_scope):
                status,accepted=call(base+'/manual-proposals',{'expected_revision':current['revision'],
                    'command_key':'governance-control-outage','proposal':template})
                checks['control_outage_command_accepted']=status==202
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    row=call(base+'/commands/'+accepted['command']['id'])[1]['command']
                    if row['state'] not in ('queued','running'):break
                    time.sleep(.1)
            checks['control_outage_becomes_reviewable_interruption']=row['state']=='interrupted' and row['result'].get('retry_required') is True
            if not checks['control_outage_becomes_reviewable_interruption']:raise RuntimeError('control outage was not reviewable')
            workflow=ManualTimetable(workspace)
            prior=workflow.proposals.read(owner,cancellation_task,'governance-control-outage')
            with workflow.open() as runtime:snapshot=runtime.inspect(ExecutionIdentity(**prior['identity'])).state['outputs']['snapshot']
            checks['control_outage_preserves_original_candidate']=service.store.read(owner,cancellation_task)['run_id']==current['run_id'] and prior['state']=='validating'
            status,_=call(base+'/commands/'+row['id']+'/retry',{
                'expected_command_revision':row['revision'],'expected_task_revision':current['revision']})
            checks['control_outage_explicit_retry_accepted']=status==202
            _,continued=wait_command(row['id'])
            checks['control_outage_resumes_same_proposal']=continued['proposal']['state']=='accepted' and continued['proposal']['proposal_id']==prior['id']
            with workflow.open() as runtime:after=runtime.inspect(ExecutionIdentity(**prior['identity'])).state['outputs']['snapshot']
            checks['control_outage_reuses_native_snapshot']=snapshot==after
            current=service.store.read(owner,cancellation_task)
            template=call(base+'/manual-template')[1]['template']
            entered,release=Event(),Event();reviews=[]
            validate,review=ManualTimetable._validate,ManualTimetable._review
            def actual_validation_then_gate(instance,state):
                result=validate(instance,state);entered.set()
                if not release.wait(30):raise RuntimeError('controlled validation gate timeout')
                return result
            def actual_review(state):
                reviews.append(True)
                return review(state)
            with patch.object(ManualTimetable,'_validate',actual_validation_then_gate), \
                    patch.object(ManualTimetable,'_review',staticmethod(actual_review)):
                try:
                    status,accepted=call(base+'/manual-proposals',{'expected_revision':current['revision'],
                        'command_key':'stop-after-actual-validation','proposal':template})
                    checks['governance_manual_accepted_in_background']=status==202
                    checks['governance_reaches_actual_l3_gate']=entered.wait(20)
                    checks['governance_stop_returns_before_validation_releases']=call(base+'/stop',{})[0]==200 and not release.is_set()
                    release.set();_,result=wait_command(accepted['command']['id'])
                finally:release.set()
            proposal=result['proposal'];events=service.store.events(owner,cancellation_task)
            manual=[event for event in events if event['kind']=='stage' and event['run_id']==proposal['proposal_id']]
            checks['governance_l4_not_called_after_stop']=not reviews
            checks['governance_manual_proposal_canceled']=proposal['state']=='canceled'
            checks['governance_canceled_stage_has_proposal_identity']=any(
                row['payload']['stage']=='L3' and row['payload']['status']=='canceled_or_timed_out'
                and row['payload']['execution_context']['identity']['run_id']==proposal['proposal_id']
                and row['payload']['execution_context']['scope']=='manual_proposal' for row in manual)
            checks['governance_original_task_not_replaced']=service.store.read(owner,cancellation_task)['run_id']==current['run_id']
            checks['governance_workspace_unchanged']=workspace.read()['version']==before
            (root/'governance_events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        checks['engine_not_initialized']=service._engine is None
    except BaseException as exception:
        error=f'{type(exception).__name__}: {exception}'
        raise
    finally:
        service.close();server.shutdown();server.server_close();thread.join(timeout=5)
        (root/'receipts.json').write_text(json.dumps(receipts,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        report={'passed':bool(checks) and all(checks.values()) and error is None,'kind':'actual_product_manual_timetable_http','error':error,
            'checks':checks,'worker_start_fault_injected':args.worker_fault,'stop_entrypoint':args.stop_entrypoint,
            'governance_audit':args.governance_audit,
            'physical_generations':0,'boundary_reference_solver':'fcfs','production_timetable_committed':False}
        (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
