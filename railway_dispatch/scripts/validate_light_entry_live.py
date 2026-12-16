"""Actual SSE Light request with restored real conversation history and protected prefix."""
import argparse
import hashlib
import json
from pathlib import Path
from threading import Thread
from urllib.request import Request,build_opener,ProxyHandler


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--bundle',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False);root=args.output.resolve()
    from harness.state_backup import restore_backup
    restored=restore_backup(args.bundle,root/'restored')
    from config import DispatchEnvConfig
    config=DispatchEnvConfig._load_config();config['harness']['state_dir']=restored['harness_state_dir'];config['app']['chat_store_path']=restored['chat_store_path']
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from scripts.validate_harness_live import Recorder
    engine=LLMWorkflowEngine();recorder=Recorder(root);recorder.case='actual-light-sse-protected-history';recorder.instrument_generation(get_local_engine())
    from web.app import app
    from web.conversation_store import get_conversation_store
    from web.conversation_api import COOKIE
    from werkzeug.serving import make_server
    token='f'*64;owner=hashlib.sha256(token.encode()).hexdigest();store=get_conversation_store();session=store.list(owner)[0]['id']
    before=store.read(owner,session);before_prompts=[turn['prompt'] for turn in before['turns']]
    server=make_server('127.0.0.1',0,app,threaded=True);worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    try:
        body={'prompt':'查询G1215列车的时刻表，只需简要报告停站数量。','session_id':session,'request_id':'actual-light-protected-history'}
        request=Request(f'http://127.0.0.1:{server.server_port}/api/agent_chat_stream',data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Cookie':COOKIE+'='+token})
        with build_opener(ProxyHandler({})).open(request,timeout=900) as response:raw=response.read()
        (root/'chat_sse.txt').write_bytes(raw)
        events=[json.loads(line[6:]) for line in raw.decode().splitlines() if line.startswith('data: ')]
        result=next((event['data'] for event in events if event.get('type')=='result'),{})
        observation=store.observations(owner,session)
        (root/'observations.json').write_text(json.dumps(observation,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        fresh=[row for row in observation['models']['calls'] if row['run_id']==body['request_id']]
        checks={'actual_light_result':result.get('mode')=='light','actual_model_calls':bool(fresh),
            'history_boundary_recorded':any((row.get('context_budget') or {}).get('protected_from_original',0)>0 for row in fresh),
            'input_and_reserve_fit':all(row['context_budget']['input_tokens']+row['max_new_tokens']<=row['context_budget']['total_limit'] for row in fresh),
            'actual_read_tool_recorded':any(row['run_id']==body['request_id'] for row in observation['tools']['calls']),
            'old_user_prompts_unchanged':[turn['prompt'] for turn in store.read(owner,session)['turns'][:len(before_prompts)]]==before_prompts}
    finally:server.shutdown();server.server_close();worker.join(timeout=5)
    report={'passed':all(checks.values()),'kind':'actual_sse_light_with_protected_real_history','checks':checks,
        'physical_generations':recorder.generations,'production_timetable_committed':False}
    (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
