"""Replay actual L2 records through the current program presentation boundary."""
import argparse
import json
from pathlib import Path

from harness.workspace_store import digest
from railway_agent.workflow.planning_presentation import project_planning_explanation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    checks = {}
    for name in ('original_total_delay_request','explicit_objective_priority'):
        record = json.loads((args.records/(name+'.json')).read_text(encoding='utf-8'))
        original = record['result']
        before = digest(original)
        projected = project_planning_explanation(original,
            explicit_objective=record['request']['optimization_objective'])
        decision = projected['planner_decision']
        generated = projected['planning_explanation']['generated_text']
        visible = '\n'.join(decision[key] for key in ('agent_reasoning','objective_reasoning','fallback_plan'))
        checks[name] = (record['passed'] and digest(original)==before
            and projected['tool_evidence']==original['tool_evidence']
            and decision['optimization_objective']==record['expected_objective']
            and decision['recommended_solvers']==original['planner_decision']['recommended_solvers']
            and generated['agent_reasoning']==original['planner_decision']['agent_reasoning']
            and 'Oracle' not in visible
            and projected['planning_explanation']['generated_claims_admitted'] is False)
        (args.output/(name+'.json')).write_text(json.dumps({
            'actual_input_sha256':before,'result':projected},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report = {'passed':all(checks.values()),'kind':'actual_recorded_planning_projection',
              'checks':checks,'physical_generations':0,'solver_calls':0,
              'records':str(args.records.resolve())}
    (args.output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
