"""Actual FCFS/L4 gates with explicit corrupt-input and authored-commentary faults.

No model output is fabricated as inference. Real local inference is validated
separately by validate_l4_live. All workspace state stays in --output.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch

from scripts.validate_harness_live import json_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    from harness.task_store import TaskStore
    from models.data_loader import get_trains_pydantic, get_stations_pydantic
    from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
    from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
    from railway_agent.workflow.layer4_evaluation import Layer4Evaluation

    started = time.perf_counter()
    store = TaskStore(root/'tasks.sqlite3')
    trains, stations = get_trains_pydantic(), get_stations_pydantic()
    workspace = EffectiveWorkspace(store, root, trains, stations)
    initial = workspace.initialize()
    train, stop = trains[0], trains[0].schedule.stops[0]
    task = workspace.submit_rolling('summary-validation', {
        'train_id': train.train_id, 'station_code': stop.station_code,
        'time': stop.arrival_time, 'delay_minutes': 5}, request_key='actual-fcfs')
    candidate = workspace.candidate(task)
    l3, layer4 = candidate['l3_result'], Layer4Evaluation()
    skill, response = l3['skill_execution_result'], l3['solver_response']
    checks = {'actual_fcfs_candidate': task['state'] == 'awaiting_confirmation'}
    cases = {}

    def save(name, data):
        (root/name).write_text(json.dumps(json_data(data), ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

    # All calls inside this guard must use program facts or reject before the
    # explanation adapter. An accidental model call fails this acceptance run.
    with patch.object(layer4, '_generate_comprehensive_evaluation',
                      side_effect=AssertionError('unexpected explanation model invocation')):
        result = layer4.execute(skill, response, enable_rag=False, generate_explanation=False)
        cases['program_only'] = result
        checks['program_facts_keep_admission'] = result['explanation_admitted'] and result['explanation_validation']['passed']
        checks['primary_summary_uses_defined_average'] = (
            '固定列车集合平均最大出发延误' in result['llm_summary'] and '上游平均指标' not in result['llm_summary'])

        def rejected(name, bad_skill, bad_response):
            result = layer4.execute(bad_skill, bad_response, enable_rag=False)
            cases[name] = result
            checks[name+'_blocks_explanation'] = (not result['explanation_admitted']
                and result['explanation_validation']['status'] == 'not_generated'
                and not result['natural_language_plan']
                and result['policy_decision']['decision'] != 'accept')
            return result

        bad = deepcopy(skill)
        bad['total_delay_minutes'] += 1
        rejected('metric_mismatch', bad, response)
        bad = deepcopy(skill)
        bad['solver_metadata']['constraint_profile_fingerprint'] = 'declared-invalid-fingerprint'
        rejected('metadata_mismatch', bad, response)

        bad = deepcopy(skill)
        row = bad['optimized_schedule'][train.train_id][0]
        row.update(arrival_time=stop.arrival_time, departure_time=stop.departure_time, delay_seconds=0)
        aligned = deepcopy(response)
        aligned['optimized_schedule'] = bad['optimized_schedule']
        result = rejected('hard_constraint_failure', bad, aligned)
        checks['actual_ttr_detects_injection_violation'] = (result['validation_result']['status'] == 'checked'
            and not result['validation_result']['is_valid'])

        bad = deepcopy(skill)
        del bad['optimized_schedule'][train.train_id][0]['original_departure']
        aligned = deepcopy(response)
        aligned['optimized_schedule'] = bad['optimized_schedule']
        result = rejected('incomplete_schedule', bad, aligned)
        checks['incomplete_input_is_not_constraint_certified'] = result['validation_result']['status'] == 'unavailable'

        # Only dependency availability is injected; original L3 constructs the
        # real failure and L4 constructs its actual diagnosis/replan feedback.
        scheduler = Layer3Scheduler()
        with patch.object(scheduler, '_get_scheduler', return_value=None):
            failed = scheduler.execute(accident_card=candidate['accident_card'],
                network_snapshot=candidate['network_snapshot'], enable_rag=False,
                planner_decision={'recommended_solvers': [{'solver': 'fcfs'}]})
        checks['original_l3_constructs_dependency_failure'] = not failed['skill_execution_result']['success']
        rejected('solver_dependency_failure', failed['skill_execution_result'], failed['solver_response'])

    # These are explicitly authored fault probes at the explanation boundary.
    # Real solver, metrics, TTR and PolicyEngine are used on every evaluation.
    drafts = {
        'relabel_metric': '项目准点率52%。',
        'false_publication': '方案已确认提交并发布，可执行现场调度。',
        'waive_confirmation': '计划无需人工确认即可执行。',
        'contradict_constraints': '尚未通过项目硬约束验证，需重新求解。'}
    for name, text in drafts.items():
        with patch.object(layer4, '_generate_comprehensive_evaluation',
                          return_value={'overview': text, 'review_points': []}):
            result = layer4.execute(skill, response, enable_rag=False)
        cases[name] = result
        checks[name+'_falls_back_without_changing_admission'] = (
            result['explanation_admitted'] and not result['explanation_validation']['passed']
            and result['llm_response_type'] == 'grounded_fallback'
            and result['policy_decision']['decision'] == 'accept'
            and text not in result['natural_language_plan'])
    checks['candidate_and_effective_graph_unchanged'] = (
        store.read('summary-validation', task['id'])['revision'] == task['revision']
        and workspace.read()['version'] == initial['version'])
    save('actual_l3.json', {'l3_result': l3})
    save('cases.json', cases)
    source = Path(__file__).resolve().parents[1]
    report = {'passed': all(checks.values()), 'kind': 'actual_fcfs_l4_gates_and_declared_faults',
        'seconds': time.perf_counter()-started, 'checks': checks, 'physical_generations': 0,
        'faults': {'dependency': 'scheduler factory unavailable', 'inputs': 'copied actual result explicitly corrupted',
                   'commentary': 'authored boundary probes, not actual model output'},
        'source_sha256': {p: hashlib.sha256((source/p).read_bytes()).hexdigest() for p in (
            'railway_agent/workflow/l4_summary_contract.py', 'railway_agent/workflow/l4_summary.py',
            'railway_agent/workflow/l4_grounding.py', 'railway_agent/workflow/layer4_evaluation.py')},
        'production_timetable_committed': False}
    save('summary.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
