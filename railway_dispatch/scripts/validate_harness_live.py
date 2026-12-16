"""Opt-in real local inference validation; never commits a timetable or writes cases.

Normal run uses unchanged domain services. The optional unavailable-solver case
explicitly injects one scheduler-factory outage, then restores the real factory.
All model generations and subsequent domain stages remain real.
"""
import argparse
from dataclasses import replace
from datetime import datetime
from enum import Enum
import functools
import hashlib
import json
import logging
from pathlib import Path
import time
import traceback
from unittest.mock import patch


def json_data(value):
    if hasattr(value, 'model_dump'):
        return json_data(value.model_dump(mode='json'))
    if isinstance(value, Enum):
        return json_data(value.value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_data(item) for item in value]
    return value


class Recorder:
    def __init__(self, output):
        self.output = output
        self.phase = 'initialization'
        self.case = None
        self.generations = 0

    def write(self, event, **data):
        record = {'event': event, 'case': self.case, 'phase': self.phase,
                  'timestamp': datetime.now().isoformat(), **data}
        with (self.output / 'events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(json_data(record), ensure_ascii=False, default=str) + '\n')

    def progress(self, event):
        self.phase = event['stage']
        self.write('stage', **event)

    def instrument_generation(self, local_engine):
        model = local_engine._model
        original = model.generate
        @functools.wraps(original)
        def generate(*args, **kwargs):
            self.generations += 1
            call_id = self.generations
            started = time.perf_counter()
            inputs = kwargs.get('input_ids')
            if inputs is None and args:
                inputs = args[0]
            length = int(inputs.shape[-1]) if hasattr(inputs, 'shape') else 0
            adapter_disabled = next((module.disable_adapters for module in model.modules()
                                     if isinstance(getattr(module, 'disable_adapters', None), bool)), None)
            self.write('model_generation_started', call_id=call_id, input_tokens=length,
                       max_new_tokens=kwargs.get('max_new_tokens'), sampled_adapter_disabled=adapter_disabled)
            try:
                output = original(*args, **kwargs)
                sequences = getattr(output, 'sequences', output)
                generated = sequences[0][length:]
                self.write('model_generation_finished', call_id=call_id,
                           seconds=time.perf_counter() - started, output_tokens=int(generated.shape[-1]),
                           raw_output=local_engine._tokenizer.decode(generated, skip_special_tokens=False))
                return output
            except BaseException as error:
                self.write('model_generation_error', call_id=call_id,
                           seconds=time.perf_counter() - started, error=repr(error))
                raise
        model.generate = generate

    def instrument_services(self, services, *, unavailable_once):
        schedule = services.schedule
        fired = False
        def wrap(name, function):
            @functools.wraps(function)
            def call(*args, **kwargs):
                self.phase = name
                self.write('domain_call', service=name)
                result = function(*args, **kwargs)
                self.write('domain_result', service=name, result=result)
                return result
            return call
        def scheduled(**kwargs):
            nonlocal fired
            if unavailable_once and not fired:
                fired = True
                self.write('controlled_fault', kind='scheduler_factory_unavailable_once',
                           note='Only this first L3 call has its scheduler factory made unavailable')
                # The actual L3 implementation constructs the returned failure.
                with patch.object(self.engine.layer3, '_get_scheduler', return_value=None):
                    return schedule(**kwargs)
            return schedule(**kwargs)
        return replace(services,
                       model_incident=wrap('L1', services.model_incident),
                       plan=wrap('L2', services.plan),
                       schedule=wrap('L3', scheduled),
                       evaluate=wrap('L4', services.evaluate))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=3600)
    parser.add_argument('--cases', choices=('normal', 'failure', 'both'), default='normal')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(levelname)s %(message)s')
    recorder = Recorder(args.output)
    summary = {'kind': 'real_local_model_validation', 'passed': False, 'cases': [],
               'seconds_budget_per_case': args.seconds,
               'controlled_fault_case_enabled': args.cases != 'normal',
               'timetable_committed': False, 'case_library_written': False}
    def save():
        (args.output / 'summary.json').write_text(json.dumps(json_data(summary), ensure_ascii=False,
                                                          indent=2, default=str) + '\n', encoding='utf-8')
    save()
    try:
        root = Path(__file__).resolve().parents[1]
        sources = ('railway_agent/orchestration/dispatch_graph.py',
                   'railway_agent/orchestration/services.py', 'railway_agent/llm_workflow_engine.py',
                   'railway_agent/snapshot_builder.py', 'railway_agent/snapshot_scope.py',
                   'models/workflow_models.py', 'solver/hierarchical_scheduler.py',
                   'railway_agent/workflow/layer2_planner.py',
                   'railway_agent/workflow/layer3_scheduler.py',
                   'railway_agent/workflow/layer4_evaluation.py',
                   'scheduler_comparison/scheduler_interface.py')
        summary['selected_source_sha256'] = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                                             for name in sources}
        from config import DispatchEnvConfig, LLMConfig
        from harness.contracts import ExecutionIdentity
        from railway_agent.llm_workflow_engine import LLMWorkflowEngine
        from railway_agent.adapters.local_llm import get_local_engine
        from railway_agent.orchestration.dispatch_graph import open_dispatch_runtime
        from railway_agent.orchestration.services import DispatchServices
        from railway_agent.request_budget import request_scope
        recorder.write('initialization_started')
        engine = LLMWorkflowEngine()
        recorder.engine = engine
        local = get_local_engine()
        if not local.is_initialized:
            raise RuntimeError('Actual local model did not initialize')
        recorder.instrument_generation(local)
        summary['models'] = {'base': LLMConfig.LOCAL_BASE_MODEL_PATH, 'l1_adapter': LLMConfig.LOCAL_LORA_ADAPTER_PATH,
                             'local_initialized': local.is_initialized, 'lora_loaded': local.is_lora_loaded}
        recorder.write('initialization_finished', **summary['models'])
        train = engine.trains_pydantic[0]
        stop = train.schedule.stops[0]
        prompt = (f'2026年11月4日{stop.arrival_time}，{train.train_id}列车在{stop.station_name}站发生信号设备故障，'
                  '预计持续5分钟。请基于当前运行图进行调度调整，优化目标为最小化总延误。')
        summary['synthetic_incident_prompt'] = prompt
        cases = ('normal', 'failure') if args.cases == 'both' else (args.cases,)
        for case in cases:
            recorder.case = case
            recorder.phase = 'start'
            before = recorder.generations
            started = time.perf_counter()
            identity = ExecutionIdentity(f'live-{case}', f'live-task-{case}', 'input-1', 'configured-operating-fixture-20261104')
            services = recorder.instrument_services(DispatchServices.from_engine(engine), unavailable_once=case == 'failure')
            result = {'case': case, 'controlled_fault': case == 'failure'}
            try:
                with request_scope(args.seconds):
                    with open_dispatch_runtime(args.output / f'{case}.sqlite3', services,
                                               max_attempts=DispatchEnvConfig.get('agent_workflow.ardo_max_attempts', 3),
                                               progress_callback=recorder.progress) as runtime:
                        view = runtime.start(identity, {'user_input': prompt, 'enable_rag': True,
                                                       'optimization_objective': 'min_total_delay'})
                        result.update(status=view.state.get('dispatch', {}).get('status'),
                                      interrupted=bool(view.interrupts),
                                      iterations=len(view.state.get('dispatch', {}).get('history', [])))
                        if result['status'] == 'awaiting_confirmation':
                            candidate = runtime.candidate(identity)
                            validation = candidate['l4_result'].get('validation_result') or {}
                            result.update(validation={key: value for key, value in validation.items() if key != 'model_scope'},
                                          policy=candidate['l4_result'].get('policy_decision'))
                        result['passed'] = result['status'] == 'awaiting_confirmation'
                        (args.output / f'{case}_state.json').write_text(
                            json.dumps(view.state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            except BaseException as error:
                result.update(passed=False, error=repr(error), traceback=traceback.format_exc())
                recorder.write('case_error', error=repr(error), traceback=result['traceback'])
            result.update(seconds=time.perf_counter() - started, real_generations=recorder.generations - before)
            summary['cases'].append(result)
            recorder.write('case_finished', result=result)
            save()
        summary['passed'] = all(result['passed'] and result['real_generations'] > 0 for result in summary['cases'])
    except BaseException as error:
        summary.update(error=repr(error), traceback=traceback.format_exc())
        recorder.write('fatal_error', error=repr(error))
    finally:
        summary['real_generations'] = recorder.generations
        save()
    print(json.dumps(json_data(summary), ensure_ascii=False, indent=2, default=str))
    if not summary['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
