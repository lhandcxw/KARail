"""Actual LLM/solver HTTP resume, with one explicit infrastructure fault and gate."""
import argparse
import hashlib
import json
from pathlib import Path
from threading import Event, Thread
import time
import traceback
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--source',type=Path,help='Clone a prior actual recovery-pending validation state before continuing')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve()
    state_root,chat_path=root,root/'chats.sqlite3'
    if args.source is not None:
        from harness.state_backup import create_backup,restore_backup
        create_backup(args.source,args.source/'chats.sqlite3',root/'source-bundle')
        restored=restore_backup(root/'source-bundle',root/'restored')
        state_root,chat_path=Path(restored['harness_state_dir']),Path(restored['chat_store_path'])
    from config import DispatchEnvConfig
    values=DispatchEnvConfig._load_config();values['harness']['state_dir']=str(state_root)
    values['app']['chat_store_path']=str(chat_path)
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.dispatch_graph import inspect_dispatch
    from scripts.validate_harness_live import Recorder
    engine=LLMWorkflowEngine();recorder=Recorder(root);recorder.case='actual-background-command-resume'
    recorder.instrument_generation(get_local_engine())
    original=engine.layer3.execute;injected=args.source is not None;entered=Event();release=Event()
    def gated_schedule(*a,**kw):
        nonlocal injected
        if not injected:
            injected=True
            raise RuntimeError('explicit validation infrastructure fault before actual L3')
        entered.set()
        if not release.wait(30):raise RuntimeError('validation gate was not released')
        return original(*a,**kw)
    engine.layer3.execute=gated_schedule
    from web.app import app,all_trains
    from web.dispatch_service import get_dispatch_service
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    service=get_dispatch_service();service.engine_factory=lambda:engine
    server=make_server('127.0.0.1',0,app,threaded=True);worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    opener=build_opener(ProxyHandler({}));token='d'*64;owner=hashlib.sha256(token.encode()).hexdigest()
    checks={};receipts=[];started=time.perf_counter();error=None
    def call(path,body=None,cookie=token):
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Content-Type':'application/json','Cookie':COOKIE+'='+cookie})
        try:
            with opener.open(req,timeout=30) as response:status,value=response.status,json.loads(response.read())
        except HTTPError as failure:status,value=failure.code,json.loads(failure.read())
        receipts.append({'path':path,'status':status,'response':value})
        return status,value
    def until(path,terminal,timeout=1200):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            _,response=call(path)
            if terminal(response):return response
            time.sleep(.25)
        raise TimeoutError('实际后台命令未在验证预算内完成')
    try:
        if args.source is None:
            _,chat=call('/api/conversations',{})
            train=all_trains[0];stop=train.schedule.stops[0]
            prompt=f'2026年11月5日{stop.arrival_time}，{train.train_id}列车在{stop.station_name}站发生信号设备故障，预计持续5分钟。请调整运行图。'
            status,submitted=call('/api/dispatch/tasks',{'session_id':chat['session_id'],'request_key':'real-command-source',
                'user_input':prompt,'optimization_objective':'min_total_delay'})
            task_id=submitted['task']['id'];base='/api/dispatch/tasks/'+task_id
            failed=until(base,lambda r:r['task']['state'] not in ('queued','running'))['task']
        else:
            failed=next(row for row in service.store.list(owner) if row['state']=='recovery_pending')
            task_id=failed['id'];base='/api/dispatch/tasks/'+task_id
        checks['explicit_fault_reaches_recovery_pending']=failed['state']=='recovery_pending'
        workspace=service.workspace(failed['workspace_id']);identity=workspace.identity(failed)
        configuration=failed['summary']['workflow_contract']
        def inspect():return inspect_dispatch(state_root/'checkpoints.sqlite3',identity,
            contract_version=configuration['version'],max_attempts=configuration.get('max_attempts',3))
        before=inspect()
        upstream=json.dumps(before.state['outputs'],sort_keys=True,ensure_ascii=False)
        checks['actual_upstream_l1_snapshot_l2']=set(before.state['outputs'])=={'L1','snapshot','L2'}
        _,response=call(base+'/recovery');review=response['recovery']
        checks['backend_resume_node_l3']=review['resume_allowed'] and review['expected_next_stage']=='L3'
        command={'expected_revision':review['revision'],'expected_next_stage':review['expected_next_stage'],'command_key':'real-explicit-resume'}
        status,response=call(base+'/resume',command);command_id=response['command']['id']
        checks['http_accepts_before_solver_gate_released']=status==202 and not release.is_set()
        checks['worker_reaches_gate']=entered.wait(20)
        _,active=call(base+'/commands/'+command_id)
        checks['durable_running_command']=active['command']['state']=='running'
        checks['foreign_command_denied']=call(base+'/commands/'+command_id,cookie='e'*64)[0]==404
        status,repeated=call(base+'/resume',command)
        checks['duplicate_command_reuses_receipt']=status==202 and repeated['command']['id']==command_id
        release.set()
        complete=until(base+'/commands/'+command_id,lambda r:r['command']['state'] not in ('queued','running'))['command']
        checks['command_completes']=complete['state']=='completed'
        _,current=call(base);task=current['task']
        checks['actual_l3_l4_candidate_awaits_human']=task['state']=='awaiting_confirmation'
        after=inspect()
        checks['upstream_not_recomputed']=json.dumps({key:after.state['outputs'][key] for key in before.state['outputs']},sort_keys=True,ensure_ascii=False)==upstream
        _,history=call(base+'/commands')
        checks['owned_summary_excludes_raw_command_input']='payload' not in history['commands'][0] and len(history['commands'])==1
        status,confirmed=call(base+'/confirm',{'expected_revision':task['revision'],
            'candidate_sha256':task['summary']['candidate_sha256'],'command_key':'command-final-confirm'})
        checks['separate_human_confirmation']=status==200 and confirmed['checkpoint_acknowledged'] is True
    except Exception as failure:
        error=repr(failure);traceback.print_exc()
    finally:
        release.set();service.close(timeout=900);server.shutdown();server.server_close();worker.join(timeout=5)
        (root/'http_receipts.json').write_text(json.dumps(receipts,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report={'passed':bool(checks) and all(checks.values()) and error is None,'checks':checks,'error':error,
        'kind':'actual_llm_solver_background_resume_http_with_explicit_fault','physical_generations':recorder.generations,
        'controlled_fault':'one infrastructure exception before first L3; scheduling gate before actual resumed solver',
        'seconds':time.perf_counter()-started,'source_state':str(args.source) if args.source else None,
        'production_timetable_committed':False}
    (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
