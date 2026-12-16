"""Actual program queries -> L2 generation -> native checkpoint, in isolated state.

The two initial query requests are deliberately seeded by the verification
program, not attributed to model choice. All tool returns and generation are real.
"""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

from harness.contracts import ExecutionIdentity, Stage
from harness.json_preview import canonical_json
from harness.runtime import open_stage_runtime

CONTRACT = 'karail_tool_observation_validation_v1'


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def source_hash(value):
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


def inspect_only(output):
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    identity = ExecutionIdentity(**manifest['identity'])
    def forbidden(state):
        raise AssertionError('Inspection unexpectedly executed L2')
    with open_stage_runtime(output / 'checkpoints.sqlite3', [Stage('L2', forbidden)],
            contract_version=CONTRACT, review_after=('L2',)) as runtime:
        view = runtime.inspect(identity)
    records = view.state['outputs']['L2']['tool_evidence']['observations']
    receipt = {'passed': bool(view.interrupts) and
        source_hash(records) == manifest['observations_sha256'],
        'observations_sha256': source_hash(records), 'records': len(records),
        'generation_executed': False, 'next_nodes': list(view.next_nodes)}
    write(output / 'new_process_readback.json', receipt)
    if not receipt['passed']:
        raise SystemExit(1)


def run(output, *, enable_rag=False):
    from config import DispatchEnvConfig, LLMConfig
    from harness.task_store import TaskStore
    from models.data_loader import get_trains_pydantic, get_stations_pydantic
    from models.workflow_models import AccidentCard
    from railway_agent.adapters.local_llm import init_local_engine, get_local_engine
    from railway_agent.adapters.model_observability import observe_model_calls, model_stage
    from railway_agent.adapters.skill_registry import SkillRegistry
    from railway_agent.adapters.tool_protocol import normalize_tool_response
    from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
    from railway_agent.orchestration.workspace_queries import timetable_from_workspace
    from railway_agent.workflow.layer2_planner import Layer2Planner, TOOLS, _L2_SKELETON_TEXT, _L2_USER_TEXT
    from scripts.validate_harness_live import Recorder

    output.mkdir(parents=True, exist_ok=False)
    checks, events = {}, []
    report = {'kind': 'actual_program_queries_l2_generation_native_checkpoint',
        'seeded_queries_actor': 'verification_program', 'passed': False,
        'enable_rag': enable_rag,
        'checks': checks, 'error': None, 'physical_generations': 0,
        'production_timetable_committed': False}
    recorder = Recorder(output)
    started = time.perf_counter()
    try:
        if LLMConfig.PROVIDER != 'local':
            raise ValueError('This validation requires the configured local provider')
        trains, stations = get_trains_pydantic(), get_stations_pydantic()
        original_data = source_hash([t.model_dump(mode='json') for t in trains])
        store = TaskStore(output / 'state' / 'tasks.sqlite3')
        workspace = EffectiveWorkspace(store, output / 'state', trains, stations)
        working = workspace.initialize()
        read_view = timetable_from_workspace(working)
        planner = Layer2Planner(read_view.trains, read_view.stations)
        planner._registry = SkillRegistry(read_view.trains, read_view.stations,
            read_provenance=read_view.provenance)
        station = next(station for station in read_view.stations if station.station_code == 'XSD')
        request_text = (f'{station.station_name}（{station.station_code}）设备故障预计持续5分钟；'
            '基于实际查询返回制定总延误优化策略。')
        card = AccidentCard(scene_category='突发故障', fault_type='设备故障',
            location_code=station.station_code, location_name=station.station_name,
            expected_duration=5, affected_train_ids=['G1215'], is_complete=True)
        checks['input_station_matches_operating_data'] = card.location_name == station.station_name
        report['planning_input'] = {'user_input': request_text, 'accident_card': card.model_dump(mode='json')}
        calls = [{'name': 'query_timetable', 'id': 'program-station-query', 'arguments': {'station_code': 'XSD'}},
                 {'name': 'query_timetable', 'id': 'program-train-query', 'arguments': {'train_id': 'G1215'}}]
        original_loop = planner._run_agent_loop
        def seeded_loop(llm, messages, accident_card):
            messages[1]['content'] += '\n以下两次工具查询由验收程序发起，结果为实际执行返回，不表示模型自主选择。'
            messages.append(normalize_tool_response({'tool_calls': calls})['assistant_message'])
            for call in calls:
                result = planner._execute_tool(call['name'], accident_card, call['arguments'],
                    call_id=call['id'], actor='verification_program')
                observation = planner._record_tool_observation(call, result)
                messages.append({'role': 'tool', 'tool_call_id': call['id'],
                    'content': _L2_SKELETON_TEXT['awareness_result_head'].format(
                        tool_name=call['name'], dump=canonical_json(observation)) +
                        _L2_USER_TEXT['awareness_success_tail']})
            write(output / 'actual_input_messages.json', messages)
            return original_loop(llm, messages, accident_card)
        if not init_local_engine():
            raise RuntimeError('Local model initialization failed')
        recorder.instrument_generation(get_local_engine())
        recorder.phase = 'L2'
        identity = ExecutionIdentity('observation-live-run', 'observation-live-task',
            'observation-live-input', working['version'])
        def plan(state):
            return planner.execute(card, enable_rag=enable_rag, optimization_objective='min_total_delay',
                user_input=request_text)
        with patch.object(planner, '_run_agent_loop', side_effect=seeded_loop), \
                observe_model_calls(events.append), model_stage('L2'), \
                open_stage_runtime(output / 'checkpoints.sqlite3', [Stage('L2', plan)],
                    contract_version=CONTRACT, review_after=('L2',)) as runtime:
            view = runtime.start(identity, {'user_input': 'actual query preview validation'})
        result = view.state['outputs']['L2']
        write(output / 'result.json', result)
        write(output / 'model_events.json', events)
        records = result['tool_evidence']['observations']
        checks['actual_queries_succeeded'] = all(r['result']['success'] for r in records[:2])
        checks['same_tool_distinct_calls_retained'] = [r['call_id'] for r in records[:2]] == [c['id'] for c in calls]
        checks['actual_station_response_truncated_explicitly'] = records[0]['model_observation']['result']['truncated']
        checks['actual_timetable_row_visible_in_preview'] = any(
            sample.get('path') == ['data', 'trains', 0] and
            sample.get('value') == records[0]['result']['data']['trains'][0]
            for sample in records[0]['model_observation']['result']['data']['samples'])
        checks['retired_oracle_not_in_tool_schema'] = 'query_oracle_stats' not in {tool['function']['name'] for tool in TOOLS}
        checks['retired_oracle_not_in_tool_audit'] = all(e['tool'] != 'query_oracle_stats' for e in result['tool_evidence']['calls'])
        checks['retired_oracle_not_in_prequery_results'] = 'query_oracle_stats' not in result['tool_evidence']['results']
        checks['retired_oracle_not_requested_by_actual_prompt'] = 'query_oracle_stats' not in (output / 'actual_input_messages.json').read_text(encoding='utf-8')
        checks['preview_bounds_and_source_hashes'] = all(
            len(canonical_json(r['model_observation']['result'])) <= 1500 and
            r['model_observation']['result']['content_sha256'] == source_hash(r['result']) for r in records)
        checks['audit_hashes_match_retained_sources'] = all(any(
            e['call_id'] == r['call_id'] and e.get('result_sha256') == source_hash(r['result'])
            for e in result['tool_evidence']['calls']) for r in records)
        checks['workspace_provenance_preserved'] = all(
            r['model_observation']['read_provenance']['workspace_version'] == working['version'] for r in records)
        checks['seeded_calls_not_attributed_to_model'] = all(
            r['model_observation']['actor'] == 'verification_program' for r in records[:2])
        completed = [e for e in events if e['status'] == 'completed']
        checks['actual_generation_recorded'] = recorder.generations > 0 and len(completed) == recorder.generations
        checks['actual_context_fits_token_window'] = bool(completed) and all(
            e['context_budget']['input_tokens'] + e['context_budget']['reserve_tokens'] <=
            e['context_budget']['total_limit'] for e in completed)
        checks['planning_objective_and_solver_admitted'] = (
            result['planner_decision']['optimization_objective'] == 'min_total_delay' and
            result['planner_decision']['recommended_solvers'][0]['solver'] == 'fcfs')
        checks['generated_explanation_kept_unadmitted'] = result['planning_explanation']['generated_claims_admitted'] is False
        checks['native_review_boundary_reached'] = bool(view.interrupts)
        write(output / 'manifest.json', {'identity': asdict(identity), 'observations_sha256': source_hash(records)})
        subprocess.run([sys.executable, '-B', '-m', 'scripts.validate_tool_observations_live',
            '--output', str(output), '--inspect-only'], cwd=Path(__file__).resolve().parents[1], check=True)
        readback = json.loads((output / 'new_process_readback.json').read_text(encoding='utf-8'))
        checks['new_process_reads_original_without_execution'] = readback['passed'] and not readback['generation_executed']
        checks['original_engine_data_unchanged'] = source_hash([t.model_dump(mode='json') for t in trains]) == original_data
        report['agent_max_tokens'] = DispatchEnvConfig.get('llm_params.agent_max_tokens', 512)
        report['passed'] = all(checks.values())
    except Exception as error:
        report['error'] = repr(error)
    finally:
        report.update(seconds=time.perf_counter() - started, physical_generations=recorder.generations)
        write(output / 'summary.json', report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['passed']:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--inspect-only', action='store_true')
    parser.add_argument('--enable-rag', action='store_true')
    args = parser.parse_args()
    if args.inspect_only:
        inspect_only(args.output.resolve())
    else:
        run(args.output.resolve(), enable_rag=args.enable_rag)


if __name__ == '__main__':
    main()
