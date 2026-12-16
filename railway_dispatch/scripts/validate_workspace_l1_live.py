"""Actual L1 extraction with detached knowledge of an archived confirmed version."""
import argparse
import json
from pathlib import Path

from harness.task_store import TaskStore
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from scripts.validate_harness_live import Recorder,json_data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    task=json.loads((args.directory/'task.json').read_text(encoding='utf-8'))
    store=TaskStore(args.directory/'tasks.sqlite3')
    workspace=EffectiveWorkspace(store,args.directory,get_trains_pydantic(),get_stations_pydantic())
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    engine=LLMWorkflowEngine()
    original=engine.layer1._knowledge
    recorder=Recorder(args.output)
    recorder.case,recorder.phase='actual_workspace_l1','L1'
    recorder.instrument_generation(get_local_engine())
    services=workspace.bind_services(engine,task['workspace_version'])
    result=services.model_incident(user_input=task['request']['user_input'],enable_rag=True)
    trace=result.get('knowledge_trace',{})
    checks={'actual_generation':recorder.generations==1,'complete_card':result['accident_card'].is_complete,
        'current_timetable_grounding':trace.get('timetable_consistent') is True,
        'workspace_provenance':result.get('workspace_input_version')==task['workspace_version']
            and trace.get('workspace_version')==task['workspace_version'],
        'source_label_uses_workspace':any(line.startswith('workspace:'+task['workspace_version']+':') for line in trace.get('evidence_ids',[])),
        'original_engine_knowledge_not_replaced':engine.layer1._knowledge is original}
    report={'passed':all(checks.values()),'checks':checks,'physical_generations':recorder.generations,
        'kind':'actual_local_l1_on_confirmed_workspace','production_timetable_committed':False}
    for name,value in (('summary.json',report),('result.json',result)):
        (args.output/name).write_text(json.dumps(json_data(value),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
