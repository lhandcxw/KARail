"""Reconcile durable commits with their actual native checkpoints; no inference."""
import argparse
import json
from pathlib import Path

from harness.task_store import TaskStore
from harness.workspace_store import digest
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from railway_agent.orchestration.execution_checkpoints import inspect_execution, locate_execution


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    args=parser.parse_args()
    store=TaskStore(args.directory/'tasks.sqlite3')
    workspace=EffectiveWorkspace(store,args.directory,get_trains_pydantic(),get_stations_pydantic())
    before=workspace.read()['version']
    checks={}
    with store._db() as db:
        committed=[dict(row) for row in db.execute("SELECT actor,task_id,command_key FROM workspace_versions WHERE kind='confirmed'").fetchall()]
    for row in committed:
        task=store.read(row['actor'],row['task_id'])
        candidate_before=workspace.candidate(task)
        signature=digest(candidate_before['l3_result'])
        result=workspace.confirm(row['actor'],task['id'],expected_revision=task['revision'],
            candidate_sha256=task['summary']['candidate_sha256'],command_key=row['command_key'])
        view = inspect_execution(locate_execution(args.directory, task))
        checks[task['id']]={'acknowledged':result['checkpoint_acknowledged'],'native_execution_done':view.execution_done,
            'solver_output_retained':digest(workspace.candidate(task)['l3_result'])==signature,
            'ledger_ack_persisted':store.read(row['actor'],task['id'])['summary']['checkpoint_commit_ack']['recorded']}
    report={'passed':bool(checks) and all(all(values.values()) for values in checks.values()) and workspace.read()['version']==before,
        'checks':checks,'current_effective_version_unchanged':workspace.read()['version']==before,
        'kind':'actual_commit_checkpoint_reconciliation','model_generations':0,'solver_replays':0}
    (args.directory/'commit_receipts.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
