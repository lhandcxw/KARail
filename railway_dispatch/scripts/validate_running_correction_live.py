"""Interrupt actual local L2 generation through owned HTTP and validate replacement."""
import argparse
import json
from pathlib import Path
from threading import Event,Thread
import time
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve()
    from config import DispatchEnvConfig
    values=DispatchEnvConfig._load_config();values['harness']['state_dir']=str(root)
    values['app']['chat_store_path']=str(root/'chats.sqlite3')
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from scripts.validate_harness_live import Recorder
    engine=LLMWorkflowEngine();recorder=Recorder(root);recorder.case='actual_running_correction';recorder.phase='background_task'
    recorder.instrument_generation(get_local_engine())
    model=get_local_engine()._model;generate=model.generate;active=Event()
    def observed_generate(*a,**kw):
        active.set()
        try:return generate(*a,**kw)
        finally:active.clear()
    model.generate=observed_generate
    from web.app import app,all_trains
    from web.dispatch_service import get_dispatch_service
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    service=get_dispatch_service();service._engine=engine
    server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    opener=build_opener(ProxyHandler({}));checks={};started=time.perf_counter();error=None
    def call(path,body=None,owner='b'*64):
        req=Request(f'http://127.0.0.1:{server.server_port}'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Content-Type':'application/json','Cookie':COOKIE+'='+owner})
        try:
            with opener.open(req,timeout=900) as response:return response.status,json.loads(response.read())
        except HTTPError as error:return error.code,json.loads(error.read())
    try:
        _,chat=call('/api/conversations',{})
        train,stop=all_trains[0],all_trains[0].schedule.stops[0]
        service_day=service.workspace().service_date.strftime('%Y年%m月%d日')
        raw=f'{service_day}{stop.arrival_time}，{train.train_id}列车在{stop.station_name}站发生信号设备故障，预计持续5分钟。请调整运行图，优化总延误。'
        _,submitted=call('/api/dispatch/tasks',{'session_id':chat['session_id'],'request_key':'initial',
            'user_input':raw,'optimization_objective':'min_total_delay'})
        task_id=submitted['task']['id'];deadline=time.monotonic()+900
        while time.monotonic()<deadline:
            _,current=call('/api/dispatch/tasks/'+task_id);task=current['task']
            _,events=call('/api/dispatch/tasks/'+task_id+'/events')
            if active.is_set() and recorder.generations>=2 and any(
                    e['kind']=='stage' and e['payload'].get('stage')=='L2' and e['payload'].get('status')=='running' for e in events['events']):break
            if task['state'] not in ('queued','running'):raise RuntimeError('未进入可观察的实际L2生成')
            time.sleep(.1)
        checks['correction_during_actual_generation']=active.is_set() and recorder.generations>=2
        old_run=task['run_id']
        command={'expected_revision':task['revision'],'user_input':'预计持续时间改为8分钟，其他事故事实不变。',
                 'optimization_objective':'min_total_delay','command_key':'actual-correction'}
        status,response=call('/api/dispatch/tasks/'+task_id+'/correct',command)
        (root/'correction_http.json').write_text(json.dumps(response,ensure_ascii=False,indent=2),encoding='utf-8')
        checks['correction_registered']=status==202
        repeated,_=call('/api/dispatch/tasks/'+task_id+'/correct',command)
        checks['correction_command_idempotent']=repeated==202
        checks['wrong_owner_rejected']=call('/api/dispatch/tasks/'+task_id+'/correct',command,owner='c'*64)[0]==404
        deadline=time.monotonic()+1200
        while time.monotonic()<deadline:
            _,response=call('/api/dispatch/tasks/'+task_id);task=response['task']
            if task['state'] not in ('queued','running','stop_requested'):break
            time.sleep(.5)
        checks['replacement_reaches_confirmation']=task['state']=='awaiting_confirmation'
        checks['new_run_and_version']=task['input_version']=='2' and task['run_id']!=old_run
        _,inputs=call('/api/dispatch/tasks/'+task_id+'/inputs')
        checks['both_raw_inputs_preserved']=[r['request']['user_input'] for r in inputs['inputs']]==[raw,command['user_input']]
        status,candidate=call('/api/dispatch/tasks/'+task_id+'/candidate')
        (root/'candidate_http.json').write_text(json.dumps(candidate,ensure_ascii=False,indent=2),encoding='utf-8')
        checks['corrected_duration_and_program_admission']=(status==200
            and candidate['candidate']['accident_card']['expected_duration']==8
            and candidate['candidate']['l4_result']['validation_result']['is_valid'] is True
            and candidate['candidate']['l4_result']['policy_decision']['decision']=='accept')
        with service.store._db() as db:
            checks['old_run_superseded']=db.execute('SELECT state FROM task_runs WHERE id=?',(old_run,)).fetchone()['state']=='superseded'
        _,events=call('/api/dispatch/tasks/'+task_id+'/events')
        (root/'task_events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf-8')
        checks['durable_transition_events']=all(any(e['kind']==name for e in events['events'])
            for name in ('correction_requested','run_superseded','correction_applied'))
    except Exception as failure:
        error=repr(failure)
    finally:
        service.close();server.shutdown();server.server_close();thread.join(timeout=5)
        report={'passed':error is None and bool(checks) and all(checks.values()),'error':error,'kind':'actual_generation_correction_http',
            'checks':checks,'seconds':time.perf_counter()-started,'physical_generations':recorder.generations,
            'production_timetable_committed':False}
        (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
