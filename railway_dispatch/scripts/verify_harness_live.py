"""Verify persisted real-call evidence without loading weights or rerunning stages."""
import argparse
import hashlib
import json
from pathlib import Path

from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.codec import decode_result


def verify(output):
    summary = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
    events = [json.loads(line) for line in (output / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    checks = []
    details = []

    def check(name, passed):
        checks.append({'name': name, 'passed': bool(passed)})

    check('run_completed', summary.get('passed'))
    cases = summary.get('cases', [])
    check('cases_present', bool(cases))
    if summary.get('selected_source_sha256'):
        root = Path(__file__).resolve().parents[1]
        check('recorded_source_versions_unchanged',
              all(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
                  for name, digest in summary['selected_source_sha256'].items()))
    check('no_timetable_or_case_commit_reported', summary.get('timetable_committed') is False
          and summary.get('case_library_written') is False)
    if summary.get('controlled_fault_case_enabled'):
        check('controlled_failure_case_present', any(case['case'] == 'failure' for case in cases))
    for case in cases:
        name = case['case']
        state = json.loads((output / f'{name}_state.json').read_text(encoding='utf-8'))
        control = state['dispatch']
        history = control['history']
        records = [event for event in events if event.get('case') == name]
        calls = [event['service'] for event in records if event['event'] == 'domain_call']
        started = [event for event in records if event['event'] == 'model_generation_started']
        finished = [event for event in records if event['event'] == 'model_generation_finished']
        check(f'{name}:durable_confirmation_boundary', control['status'] == 'awaiting_confirmation'
              and case.get('interrupted'))
        check(f'{name}:each_iteration_routes_l3_l4', calls[:1] == ['L1']
              and calls[1:1 + 3 * len(history)] == ['L2', 'L3', 'L4'] * len(history))
        check(f'{name}:actual_generation_completed', len(started) == len(finished) == case['real_generations']
              and len(finished) >= 3 and all(event['output_tokens'] > 0 for event in finished))
        check(f'{name}:l1_adapter_and_base_routes_observed',
              any(event['phase'] == 'L1' and event['sampled_adapter_disabled'] is False for event in started)
              and any(event['phase'] == 'L2' and event['sampled_adapter_disabled'] is True for event in started)
              and any(event['phase'] == 'L4' and event['sampled_adapter_disabled'] is True for event in started))
        reference = control['candidate_ref']
        if reference['kind'] == 'iteration':
            selected = history[reference['index']]
            candidate = {f'{stage.lower()}_result': decode_result(stage, selected[stage])
                         for stage in ('L2', 'L3', 'L4')}
        elif reference['kind'] == 'terminal':
            candidate = {f'{stage.lower()}_result': decode_result(stage, state['outputs'][f'terminal_{stage}'])
                         for stage in ('L3', 'L4')}
        else:
            raise ValueError('Unknown selected-candidate reference')
        check(f'{name}:selected_candidate_program_admission',
              LLMWorkflowEngine._iter_policy_decision(candidate) == 'accept'
              and LLMWorkflowEngine._iter_is_valid_feasible(candidate))
        l4 = candidate['l4_result']
        check(f'{name}:rejected_draft_uses_grounded_fallback',
              l4.get('explanation_validation', {}).get('passed')
              or l4.get('llm_response_type') == 'grounded_fallback')
        if case['controlled_fault']:
            first = history[0]
            failed = decode_result('L3', first['L3'])
            evaluation = decode_result('L4', first['L4'])
            feedback = first['feedback']
            faults = [event for event in records if event['event'] == 'controlled_fault']
            check(f'{name}:exactly_one_controlled_outage', len(faults) == 1)
            check(f'{name}:failed_result_preserved', failed.get('success') is False
                  and not failed['skill_execution_result']['success'])
            check(f'{name}:failure_diagnosis_then_replan', evaluation['rollback_feedback'].needs_rerun
                  and feedback['failure_type'] == 'solver_error' and len(history) >= 2
                  and calls[:7] == ['L1', 'L2', 'L3', 'L4', 'L2', 'L3', 'L4'])
            check(f'{name}:actual_l2_regenerated', sum(event['phase'] == 'L2' for event in finished) >= 2)
        comparison = candidate['l3_result'].get('solver_response', {}).get('comparison_results') or {}
        for index, record in enumerate(history):
            plan = decode_result('L2', record['L2'])['planner_decision']
            scope = plan.get('solver_scope')
            if scope is not None:
                check(f'{name}:iteration_{index + 1}:scope_admission',
                      all(item['solver'] in scope['allowed_solvers'] for item in plan['recommended_solvers'])
                      and (scope['input_scope'] == 'snapshot_with_boundary_context'
                           and 'hierarchical' in scope['allowed_solvers']
                           or scope['input_scope'] == 'external_snapshot'
                           and 'hierarchical' not in scope['allowed_solvers']))
        details.append({'case': name, 'domain_calls': calls, 'selected_candidate': reference,
                        'real_generations': len(finished), 'seconds': case['seconds'],
                        'validation_passed': l4['validation_result']['is_valid'],
                        'explanation_validation': l4.get('explanation_validation'),
                        'explanation_response_type': l4.get('llm_response_type'),
                        'solver_scope': candidate.get('l2_result', {}).get('planner_decision', {}).get('solver_scope'),
                        'solver_outcomes': [{key: result.get(key) for key in ('scheduler', 'success', 'error')}
                                            for result in comparison.get('all_results', [])]})
    return {'passed': all(check['passed'] for check in checks), 'checks': checks, 'cases': details,
            'scope': 'Recorded local inference and domain calls; no browser, background worker or publication acceptance'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    report = verify(args.output)
    (args.output / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                      'failed': [check['name'] for check in report['checks'] if not check['passed']]}, ensure_ascii=False))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
