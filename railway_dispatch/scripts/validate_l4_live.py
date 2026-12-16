"""Call actual L4/local inference on a persisted actual L3 result, without substitutes."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from scripts.validate_harness_live import Recorder, json_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-state', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=3600)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    sources = ('railway_agent/workflow/l4_summary.py', 'railway_agent/workflow/l4_summary_contract.py',
               'railway_agent/workflow/l4_grounding.py', 'railway_agent/workflow/layer4_evaluation.py',
               'railway_agent/prompts/templates.yaml')
    def source_hashes():
        return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in sources}
    before = source_hashes()
    recorder = Recorder(args.output)
    recorder.case, recorder.phase = 'actual_l4', 'initialization'
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.codec import decode_result
    from railway_agent.request_budget import request_scope
    engine = LLMWorkflowEngine()
    recorder.instrument_generation(get_local_engine())
    source = json.loads(args.input_state.read_text(encoding='utf-8'))
    # Both formats are actual persisted outputs: a native stage checkpoint or
    # the exact selected candidate exported by the domain runtime.
    l3 = source['l3_result'] if 'l3_result' in source else decode_result('L3', source['outputs']['L3'])
    original = engine.layer4._generate_comprehensive_evaluation

    def record_context(context, **kwargs):
        (args.output / 'evaluation_context.json').write_text(
            json.dumps(json_data(context), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return original(context, **kwargs)

    engine.layer4._generate_comprehensive_evaluation = record_context
    recorder.phase = 'L4'
    started = time.perf_counter()
    with request_scope(args.seconds):
        result = engine.layer4.execute(l3['skill_execution_result'], l3['solver_response'], enable_rag=True)
    summary = {'passed': bool(result['validation_result']['is_valid']
                              and result['policy_decision']['decision'] == 'accept'
                              and result['explanation_validation']['passed']),
               'kind': 'actual_local_l4_on_persisted_actual_solver_result',
               'seconds': time.perf_counter() - started, 'physical_generations': recorder.generations,
               'explanation_validation': result['explanation_validation'],
               'response_type': result['llm_response_type'], 'model_token_cap': 1024,
               'input_state': str(args.input_state),
               'input_state_sha256': hashlib.sha256(args.input_state.read_bytes()).hexdigest(),
               'timetable_committed': False}
    summary['source_sha256'] = before
    summary['source_stable'] = before == source_hashes()
    summary['passed'] = summary['passed'] and summary['source_stable']
    for name, data in (('result.json', result), ('summary.json', summary)):
        (args.output / name).write_text(json.dumps(json_data(data), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not summary['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
