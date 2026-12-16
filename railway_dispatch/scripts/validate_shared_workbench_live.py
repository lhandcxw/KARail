"""Actual browser rolling submission -> L3 outage -> shared recovery -> confirm.

Only the first rolling L3 invocation raises a declared dependency outage. The
snapshot, resumed FCFS/L4 and confirmation are original product implementations.
Browser uses normal product cookie/controls. All state lives in --output.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from threading import Lock, Thread
import time
from unittest.mock import patch


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve(); root.mkdir(parents=True, exist_ok=False)
    from config import DispatchEnvConfig
    config = DispatchEnvConfig._load_config()
    config['harness']['state_dir'] = str(root)
    config['app']['chat_store_path'] = str(root / 'chats.sqlite3')
    from flask import g, request
    from web.app import app, all_trains
    from web.dispatch_service import get_dispatch_service
    from railway_agent.orchestration.execution_checkpoints import inspect_execution, locate_execution
    from railway_agent.orchestration.rolling_execution import RollingExecution
    from werkzeug.serving import make_server

    service = get_dispatch_service(); workspace = service.workspace()
    initial = workspace.read(); train = all_trains[0]; stop = train.schedule.stops[0]
    owner = {}; receipts = []; lock = Lock(); checks = {}; error = None
    calls = {'snapshot': 0, 'L3': 0}
    original_snapshot, original_solve = RollingExecution._rolling_snapshot, RollingExecution._rolling_solve
    def snapshot(instance, state):
        calls['snapshot'] += 1
        if calls['snapshot'] > 1:
            raise AssertionError('Saved snapshot was replayed during shared workbench recovery')
        return original_snapshot(instance, state)
    def solve(instance, state):
        calls['L3'] += 1
        if calls['L3'] == 1:
            raise RuntimeError('controlled shared-workbench L3 dependency outage')
        return original_solve(instance, state)

    @app.after_request
    def observe(response):
        if request.path.startswith('/api/'):
            with lock:
                receipts.append({'path': request.path, 'method': request.method, 'status': response.status_code})
                value = response.get_json(silent=True) if response.is_json else None
                if request.path == '/api/rolling_horizon/dispatch' and request.method == 'POST' and response.status_code == 202:
                    owner.update(owner=g.chat_owner, task_id=value['task']['id'])
                    write(root / 'browser_task.json', owner)
                if request.path.endswith('/recovery') and response.status_code == 200:
                    write(root / 'recovery_readback.json', value)
        return response

    @app.before_request
    def before_confirmation():
        if owner and request.path == '/api/dispatch/tasks/' + owner['task_id'] + '/confirm' and request.method == 'POST':
            write(root / 'before_confirm.json', {'workspace_version': workspace.read()['version'],
                'task_state': service.store.read(owner['owner'], owner['task_id'])['state']})

    def until(read, predicate, label):
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            value = read()
            if predicate(value):
                return value
            time.sleep(.25)
        raise TimeoutError(label)
    def phase(name):
        write(root / 'phase.json', {'phase': name})
    server = make_server('127.0.0.1', 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    try:
        with ExitStack() as stack:
            stack.enter_context(patch.object(RollingExecution, '_rolling_snapshot', snapshot))
            stack.enter_context(patch.object(RollingExecution, '_rolling_solve', solve))
            thread.start()
            write(root / 'server.json', {'url': 'http://127.0.0.1:' + str(server.server_port),
                'event': {'train_id': train.train_id, 'station_code': stop.station_code,
                    'time': stop.arrival_time, 'delay_minutes': 5}, 'scope': 'isolated normal browser submission'})
            phase('awaiting_browser_event')
            until(lambda: bool(owner), bool, 'Browser did not submit a rolling event')
            read = lambda: service.store.read(owner['owner'], owner['task_id'])
            task = until(read, lambda row: row['state'] == 'recovery_pending', 'Declared outage did not reach recovery')
            saved = inspect_execution(locate_execution(root, task)).state['outputs']['snapshot']
            checks['real_outage_persisted'] = 'controlled shared-workbench' in task['summary']['error']
            checks['failure_did_not_publish'] = workspace.read()['version'] == initial['version']
            phase('awaiting_browser_recovery_and_confirm')
            task = until(read, lambda row: row['state'] == 'completed' and 'checkpoint_commit_ack' in row['summary'],
                'Browser did not recover and independently confirm')
            candidate = service.candidate_record(owner['owner'], task['id'])['candidate']
            resumed = inspect_execution(locate_execution(root, task)).state['outputs']['snapshot']
            before = json.loads((root / 'before_confirm.json').read_text(encoding='utf-8'))
            review = json.loads((root / 'recovery_readback.json').read_text(encoding='utf-8'))['recovery']
            checks.update({
                'actual_backend_l3_choice_used': review['expected_next_stage'] == 'L3' and review['persisted_stages'] == ['snapshot'],
                'actual_exception_displayed_in_backend_summary': 'controlled shared-workbench' in review['display_text'],
                'snapshot_not_replayed': calls['snapshot'] == 1 and saved == resumed,
                'original_l3_retried_after_declared_fault': calls['L3'] == 2,
                'resumed_program_admission_valid': candidate['l4_result']['validation_result']['is_valid'] is True and candidate['l4_result']['policy_decision']['decision'] == 'accept',
                'candidate_waited_for_separate_confirmation': before['task_state'] == 'awaiting_confirmation' and before['workspace_version'] == initial['version'],
                'shared_task_confirmation_endpoint_used': any(row['path'].endswith('/confirm') and row['path'].startswith('/api/dispatch/tasks/') and row['status'] == 200 for row in receipts),
                'native_commit_ack_recorded': task['summary']['checkpoint_commit_ack']['recorded'] is True,
                'effective_workspace_is_committed_candidate': workspace.read()['version'] == task['summary']['committed_version'] != initial['version'],
                'model_not_initialized': service._engine is None,
            })
            write(root / 'committed_task.json', task)
            phase('awaiting_browser_completed_history')
            until(lambda: (root / 'browser_receipt.json').exists(), bool, 'Browser history was not inspected')
            browser = json.loads((root / 'browser_receipt.json').read_text(encoding='utf-8'))
            checks['actual_browser_checks_passed'] = browser['passed'] is True and all(browser['checks'].values())
            checks['manual_template_complete'] = browser['manual_template_train_count'] == len(all_trains)
    except Exception as failure:
        error = repr(failure); phase('failed')
    finally:
        service.close()
        if thread.is_alive():
            server.shutdown(); thread.join(timeout=5)
        server.server_close()
    report = {'passed': error is None and bool(checks) and all(checks.values()), 'error': error,
        'checks': checks, 'calls': calls, 'new_physical_generations': 0,
        'controlled_fault': 'First rolling L3 invocation raises a dependency outage; subsequent invocation uses real FCFS/L4.',
        'production_timetable_committed': False, 'task_owner_source': 'Normal product browser cookie, no owner substitution',
        'scope': 'Actual browser rolling event, shared task recovery/template/query/confirm and persisted recent history.'}
    write(root / 'http_receipts.json', receipts); write(root / 'summary.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
