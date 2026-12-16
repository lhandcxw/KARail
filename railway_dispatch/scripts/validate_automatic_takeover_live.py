"""One real browser-owned Heavy failure -> manual proposal -> confirmation chain.

Only the automatic solver factory is made unavailable. Inference, native graph,
reference FCFS, manual validation, browser actions and commits are real. The
reference proposal is test input from the exact preserved snapshot, not a claim
that a dispatcher independently authored it. All state is isolated in --output.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from threading import Lock, Thread
import time
import uuid
from unittest.mock import patch


def write(path, value):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=3600)
    args = parser.parse_args()
    root = args.output.resolve(); root.mkdir(parents=True, exist_ok=False)
    from config import DispatchEnvConfig
    config = DispatchEnvConfig._load_config()
    config['harness']['state_dir'] = str(root)
    config['app']['chat_store_path'] = str(root / 'chats.sqlite3')
    from railway_agent.llm_workflow_engine import LLMWorkflowEngine
    from railway_agent.adapters.local_llm import get_local_engine
    from railway_agent.orchestration.dispatch_graph import inspect_dispatch
    from railway_agent.orchestration.manual_timetable import ManualTimetable
    from railway_agent.orchestration.codec import decode_result
    from harness.task_store import TaskConflict
    from models.workflow_models import AccidentCard
    from scripts.validate_harness_live import Recorder, json_data
    from web.app import app
    from web.dispatch_service import get_dispatch_service
    from flask import g, request, Response
    from werkzeug.serving import make_server

    engine = LLMWorkflowEngine(); recorder = Recorder(root)
    recorder.case = 'browser_automatic_failure_takeover'; recorder.phase = 'product_browser'
    recorder.instrument_generation(get_local_engine())
    service = get_dispatch_service(); service._engine = engine
    workspace = service.workspace(); initial = workspace.read()
    train, stop = engine.trains_pydantic[0], engine.trains_pydantic[0].schedule.stops[0]
    prompt = (f'{workspace.service_date.strftime("%Y年%m月%d日")}{stop.arrival_time}，'
        f'{train.train_id}列车在{stop.station_name}站发生信号设备故障，预计持续5分钟。'
        '请调整运行图，优化总延误。')
    owner = {}; capture_lock = Lock(); fault_calls = []; checks = {}; error = None
    started = time.perf_counter(); task = None; reference = None
    baseline_hash = hashlib.sha256(json.dumps(json_data(engine.trains_pydantic), ensure_ascii=False,
        sort_keys=True).encode('utf-8')).hexdigest()

    @app.after_request
    def observe_acceptance_request(response):
        # Observation only: use the browser's normal product-generated cookie.
        if request.path.startswith('/api/'):
            payload = response.get_json(silent=True) if response.is_json else None
            with capture_lock:
                if request.path == '/api/conversations' and request.method == 'POST' and response.status_code == 201:
                    owner.update(owner=g.chat_owner, session_id=payload['session_id'])
                    write(root / 'browser_session.json', dict(owner))
                with (root / 'http_receipts.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps({'method': request.method, 'path': request.path,
                        'status': response.status_code, 'origin': request.headers.get('Origin'),
                        'user_agent': request.headers.get('User-Agent'),
                        'command_id': (payload.get('command') or {}).get('id') if isinstance(payload, dict) else None},
                        ensure_ascii=False) + '\n')
        return response

    @app.before_request
    def observe_before_confirmation():
        if task is not None and request.path == '/api/dispatch/tasks/' + task['id'] + '/confirm' and request.method == 'POST':
            current = service.store.read(owner['owner'], task['id'])
            write(root / 'before_browser_confirm.json', {'workspace_version': workspace.read()['version'],
                'task_state': current['state'], 'task_revision': current['revision']})

    @app.get('/__acceptance/reference-proposal')
    def reference_proposal():
        # Test-fixture asset, served only by this isolated process to its owner.
        if not owner or g.chat_owner != owner.get('owner'):
            return Response('Not found', status=404)
        if reference is None:
            return Response('Reference not ready', status=409)
        return Response(json.dumps(reference, ensure_ascii=False, separators=(',', ':')),
            content_type='text/plain; charset=utf-8')

    server = make_server('127.0.0.1', 0, app, threaded=True)
    worker = Thread(target=server.serve_forever, daemon=True)
    def unavailable(*arguments, **kwargs):
        fault_calls.append(str(arguments[0]) if arguments else 'unknown')
        return None
    def phase(name, **details):
        write(root / 'phase.json', {'phase': name, **details})
    def until(read, predicate, label):
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            result = read()
            if predicate(result):
                return result
            time.sleep(.25)
        raise TimeoutError(label)

    try:
        with patch.object(engine.layer3, '_get_scheduler', side_effect=unavailable):
            worker.start()
            write(root / 'server.json', {'url': f'http://127.0.0.1:{server.server_port}',
                'prompt': prompt, 'reference_url': f'http://127.0.0.1:{server.server_port}/__acceptance/reference-proposal',
                'pid_scope': 'isolated acceptance server; no user service stopped'})
            phase('awaiting_browser_incident')
            def submitted():
                if not owner:
                    return None
                for row in service.store.list(owner['owner']):
                    current = service.store.read(owner['owner'], row['id'])
                    if current['request'].get('user_input') == prompt:
                        return current
            task = until(submitted, lambda result: result is not None, 'Browser did not submit the incident')
            phase('automatic_running', task_id=task['id'])
            task = until(lambda: service.store.read(owner['owner'], task['id']),
                lambda result: result['state'] not in ('queued', 'running', 'stop_requested'), 'Automatic flow did not reach a waiting boundary')
            checks['automatic_failure_reaches_needs_manual'] = task['state'] == 'needs_manual'
            if not checks['automatic_failure_reaches_needs_manual']:
                raise RuntimeError('Unexpected automatic terminal state: ' + task['state'])
            automatic_identity = workspace.identity(task)
            config_run = task['summary']['workflow_contract']
            view = inspect_dispatch(root / 'checkpoints.sqlite3', automatic_identity,
                contract_version=config_run['version'], max_attempts=config_run['max_attempts'])
            write(root / 'automatic_state.json', view.state)
            checks['current_v5_product_graph'] = config_run['version'] == 'karail_dispatch_graph_v5'
            checks['native_manual_interrupt_retained'] = bool(view.interrupts) and view.state['dispatch']['status'] == 'needs_manual'
            checks['terminal_fcfs_actually_failed'] = decode_result('L3', view.state['outputs']['terminal_L3'])['skill_execution_result']['success'] is False
            checks['automatic_failure_not_published'] = workspace.read()['version'] == initial['version']
            write(root / 'solver_factory_fault.json', {'controlled_fault': 'Automatic solver factory unavailable until needs_manual',
                'calls': fault_calls, 'iterations': len(view.state['dispatch']['history']), 'physical_generations': recorder.generations})

        phase('preparing_actual_reference', task_id=task['id'])
        source = ManualTimetable(workspace).source(task)
        services = workspace.bind_services(engine, task['workspace_version'])
        result = services.schedule(accident_card=AccidentCard.model_validate(source['card']),
            network_snapshot=decode_result('snapshot', source['snapshot'])['network_snapshot'],
            planner_decision={'recommended_solvers': [{'solver': 'fcfs', 'time_limit': 120,
                'optimality_gap': .05}], 'optimization_objective': source['objective']}, enable_rag=False)
        skill = result['skill_execution_result']
        checks['reference_fcfs_actually_succeeded'] = skill['success'] is True
        validation = engine.layer4.execute(skill, result['solver_response'], enable_rag=False, generate_explanation=False)
        checks['reference_program_validation_passed'] = validation['validation_result']['is_valid'] is True and validation['policy_decision']['decision'] == 'accept'
        write(root / 'reference_validation.json', json_data(validation))
        if not checks['reference_fcfs_actually_succeeded'] or not checks['reference_program_validation_passed']:
            raise RuntimeError('Actual reference proposal was not admitted by program checks')
        reference = {'schedule': {tid: [{key: row[key] for key in ('station_code', 'arrival_time', 'departure_time')}
            for row in rows] for tid, rows in skill['optimized_schedule'].items()},
            'resource_orders': deepcopy(skill['solver_metadata'].get('resource_orders'))}
        write(root / 'reference_proposal.json', reference)
        phase('awaiting_browser_manual', task_id=task['id'], task_revision=task['revision'])

        def completed():
            current = service.store.read(owner['owner'], task['id'])
            attempts = service.manual_attempts(owner['owner'], task['id'])
            if any(row['state'] == 'rejected' for row in attempts) and not (root / 'invalid_manual_observed.json').exists():
                write(root / 'invalid_manual_observed.json', {'task_state': current['state'],
                    'run_id': current['run_id'], 'workspace_version': workspace.read()['version']})
            return current
        current = until(completed, lambda result: result['state'] in ('completed', 'terminated'), 'Browser did not finish manual confirmation')
        attempts = service.manual_attempts(owner['owner'], task['id'])
        def stable_candidate():
            # Commit acknowledgement may revise the task after the timetable
            # transaction is durable. A read conflict is not a failed commit.
            try:
                return service.candidate_record(owner['owner'], task['id'])
            except TaskConflict:
                return None
        candidate = until(stable_candidate, lambda result: result is not None,
            'Committed candidate did not reach a stable readable revision')
        current = candidate['task']
        before = json.loads((root / 'before_browser_confirm.json').read_text(encoding='utf-8'))
        checks['invalid_manual_was_rejected'] = any(row['state'] == 'rejected' and row['summary']['validation_result']['is_valid'] is False for row in attempts)
        checks['valid_manual_was_accepted'] = any(row['state'] == 'accepted' for row in attempts)
        checks['manual_candidate_not_automatically_published'] = before['task_state'] == 'awaiting_confirmation' and before['workspace_version'] == initial['version']
        checks['browser_confirm_completed_same_task'] = current['id'] == task['id'] and current['state'] == 'completed'
        checks['human_producer_and_program_admission'] = candidate['candidate']['l3_result']['producer'] == 'human' and candidate['candidate']['l4_result']['validation_result']['is_valid'] is True and candidate['candidate']['l4_result']['policy_decision']['decision'] == 'accept'
        committed = workspace.read()
        checks['confirmed_version_is_effective'] = current['summary']['committed_version'] == committed['version'] != initial['version']
        actual = {tid: [{key: row[key] for key in ('station_code', 'arrival_time', 'departure_time')}
            for row in rows] for tid, rows in committed['payload']['last_optimized_schedule'].items()}
        checks['effective_schedule_matches_browser_proposal'] = actual == reference['schedule']
        checks['engine_baseline_not_mutated'] = hashlib.sha256(json.dumps(json_data(engine.trains_pydantic), ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest() == baseline_hash
        write(root / 'manual_candidate.json', json_data(candidate))
        phase('completed_waiting_browser_history', task_id=task['id'], committed_version=committed['version'])
        until(lambda: (root / 'browser_receipt.json').exists(), bool, 'Browser history/evidence inspection not acknowledged')
        browser = json.loads((root / 'browser_receipt.json').read_text(encoding='utf-8'))
        checks['browser_continuous_operation_verified'] = browser.get('passed') is True and all(browser.get('checks', {}).values())
    except Exception as failure:
        error = repr(failure)
        phase('failed', error=error)
    finally:
        service.close()
        if worker.is_alive():
            server.shutdown(); worker.join(timeout=5)
        server.server_close()
        report = {'kind': 'actual_browser_v5_automatic_exhaustion_manual_confirmation',
            'passed': error is None and bool(checks) and all(checks.values()), 'error': error,
            'checks': checks, 'physical_generations': recorder.generations,
            'seconds': time.perf_counter() - started, 'production_timetable_committed': False,
            'controlled_fault': 'Automatic solver factory unavailable until needs_manual; restored before actual reference FCFS',
            'manual_input_origin': 'Actual reference FCFS on the same card/snapshot, browser-entered as verification input; not an independently authored dispatcher plan'}
        write(root / 'summary.json', report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
