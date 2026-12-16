"""Actual retained-checkpoint/HTTP/browser readback on a copied acceptance store.

Reads the earlier real automatic exhaustion and accepted human timetable. No
inference, solver, confirmation, owner substitution or task replay is performed.
The source must be a prior isolated acceptance directory, never a live user DB.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import Lock, Thread
import time


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    source, root = args.source.resolve(), args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    names = ('tasks.sqlite3', 'chats.sqlite3', 'checkpoints.sqlite3', 'manual_checkpoints.sqlite3')
    fingerprints = {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in names}
    for name in names:
        with sqlite3.connect((source / name).as_uri() + '?mode=ro', uri=True) as prior:
            with sqlite3.connect(root / name) as copied:
                prior.backup(copied)

    from config import DispatchEnvConfig
    config = DispatchEnvConfig._load_config()
    config['harness']['state_dir'] = str(root)
    config['app']['chat_store_path'] = str(root / 'chats.sqlite3')
    from flask import g, request
    from web.app import app
    from web.dispatch_service import get_dispatch_service
    from werkzeug.serving import make_server
    from harness.json_preview import canonical_json

    owner = json.loads((source / 'browser_session.json').read_text(encoding='utf-8'))['owner']
    original_state = json.loads((source / 'automatic_state.json').read_text(encoding='utf-8'))
    service = get_dispatch_service()
    task = service.store.list(owner)[0]
    workspace = service.workspace(task['workspace_id'])
    initial_version = workspace.read()['version']
    initial_task = service.store.read(owner, task['id'])
    initial_commands = service.command_history(owner, task['id'])
    summary = service.handoff(owner, task['id'])
    full = service.handoff(owner, task['id'], run_id=summary['source_identity']['run_id'], full=True)
    write(root / 'handoff_direct.json', summary)
    checks = {
        'historical_automatic_source_distinct_from_manual_candidate': summary['historical'] is True and summary['source_identity']['run_id'] != task['run_id'],
        'exact_original_real_checkpoint_retained': full['state'] == original_state,
        'source_hash_matches_full_record': summary['source_sha256'] == hashlib.sha256(canonical_json(original_state).encode('utf-8')).hexdigest(),
        'real_three_rounds_and_terminal_failure_reported': summary['attempts_total'] == 3 and summary['terminal']['success'] is False,
        'real_l4_feedback_retained': summary['attempts'][-1]['feedback']['action'] == original_state['dispatch']['history'][-1]['feedback']['action'],
        'missing_terminal_l4_not_reported_as_invalid': summary['terminal']['validation'] is None and summary['terminal']['policy'] is None,
        'readback_did_not_initialize_model': service._engine is None,
        'current_completed_task_context_visible': summary['task_status_label'] == '已完成' and summary['display_text'].startswith('当前任务状态：已完成'),
        'historical_automatic_context_explicit': '历史自动阶段记录' in summary['display_text'],
        'latest_dispatch_lookup_returns_one_owned_record': len(service.store.run_history(owner, task['id'], request_kind='dispatch', limit=1)) == 1,
    }
    receipts = []; lock = Lock(); error = None
    base = '/api/dispatch/tasks/' + task['id']
    @app.after_request
    def observe(response):
        if request.path.startswith('/api/'):
            with lock:
                receipts.append({'path': request.path, 'method': request.method,
                    'status': response.status_code, 'bytes': len(response.get_data()) if not response.is_streamed else None})
                if request.path in (base + '/handoff', base + '/commands', base + '/handoff/source') and response.status_code == 200:
                    payload = response.get_json()
                    checks['browser_owner_matches_original_test_owner'] = g.chat_owner == owner
                    if request.path == base + '/handoff':
                        checks['actual_http_handoff_matches_native_record'] = payload['handoff']['source_sha256'] == summary['source_sha256']
                    elif request.path == base + '/commands':
                        checks['actual_http_command_list_bounded'] = len(response.get_data()) < 12000 and len(payload['commands']) == 2
                        checks['actual_http_rejection_and_acceptance_retained'] = {row['result']['proposal']['state'] for row in payload['commands']} == {'accepted', 'rejected'}
                    else:
                        checks['actual_http_full_source_unchanged'] = payload['source']['state'] == original_state
        return response

    server = make_server('127.0.0.1', args.port, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    try:
        thread.start()
        write(root / 'server.json', {'url': 'http://127.0.0.1:' + str(server.server_port),
            'task_id': task['id'], 'mode': 'copied completed acceptance record; normal browser cookie; read-only business operations'})
        deadline = time.monotonic() + 1800
        while not (root / 'browser_receipt.json').exists():
            if time.monotonic() > deadline:
                raise TimeoutError('Browser evidence receipt was not recorded')
            time.sleep(.25)
        browser = json.loads((root / 'browser_receipt.json').read_text(encoding='utf-8'))
        checks['actual_browser_checks_passed'] = browser['passed'] is True and all(browser['checks'].values())
        checks['task_unchanged'] = service.store.read(owner, task['id']) == initial_task
        checks['workspace_unchanged'] = workspace.read()['version'] == initial_version
        checks['commands_unchanged'] = service.command_history(owner, task['id']) == initial_commands
        checks['model_still_not_initialized'] = service._engine is None
        checks['source_databases_unchanged'] = all(hashlib.sha256((source / name).read_bytes()).hexdigest() == sha for name, sha in fingerprints.items())
    except Exception as failure:
        error = repr(failure)
    finally:
        service.close()
        if thread.is_alive():
            server.shutdown(); thread.join(timeout=5)
        server.server_close()
    report = {'passed': error is None and all(checks.values()), 'error': error, 'checks': checks,
        'new_physical_generations': 0, 'business_operations_replayed': 0,
        'source': str(source), 'source_database_sha256': fingerprints,
        'scope': 'Real prior v5 automatic-exhaustion evidence and manual results; copied SQLite stores, actual current HTTP/browser projection. No new full inference chain.'}
    write(root / 'http_receipts.json', receipts)
    write(root / 'summary.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
