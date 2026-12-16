"""Actual local streaming generation and child-thread task telemetry, not dispatch quality."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    from railway_agent.adapters.local_llm import init_local_engine,get_local_engine
    from railway_agent.adapters.model_observability import observe_model_calls,model_stage
    from railway_agent.request_budget import request_scope
    from harness.ownership import WorkspaceLock
    from harness.task_store import TaskStore
    if not init_local_engine():raise RuntimeError('真实模型初始化失败')
    store=TaskStore(args.output/'tasks.sqlite3');store.register_workspace('telemetry-only','validation-only')
    text='只回答一个汉字：好'
    task=store.enqueue(owner='validation',session_id='telemetry-only',workspace_id='telemetry-only',
        request_key='stream',request={'user_input':text})
    with WorkspaceLock(args.output/'locks','telemetry-only').hold() as guard:
        lease=store.claim_next(guard,'stream-validation')
        with request_scope(180),observe_model_calls(lambda event:store.record_event(lease,'model',event)),model_stage('stream_probe'):
            chunks=list(get_local_engine().generate_chat_stream([{'role':'user','content':text}],
                use_lora=False,temperature=0,max_new_tokens=8))
        usage=store.model_usage('validation',task)
        store.finish_run(guard,lease,'needs_input',{'purpose':'telemetry component validation; no dispatch proposal'})
    checks={'one_actual_generation_recorded':usage['recorded_calls']==1,
        'actual_usage_known':usage['known_input_tokens']>0 and 0<usage['known_output_tokens']<=8,
        'worker_stage_context_propagated':usage['calls'][0]['stage']=='stream_probe',
        'worker_completed':usage['unfinished_calls']==0 and usage['calls'][0]['status']=='completed',
        'stream_yielded_text':bool(''.join(chunks)),'price_remains_unknown':usage['estimated_cost'] is None}
    report={'passed':all(checks.values()),'kind':'actual_local_stream_model_telemetry','checks':checks,
        'usage':usage,'text':''.join(chunks),'physical_generations':1,'production_timetable_committed':False}
    (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
