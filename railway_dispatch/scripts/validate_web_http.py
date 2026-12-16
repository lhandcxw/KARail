"""Read homepage/static resources through an actual temporary loopback HTTP server."""
import argparse
import json
from pathlib import Path
from threading import Thread
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

from werkzeug.serving import make_server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, help='Isolate mutable user state for validation')
    args = parser.parse_args()
    if args.state_dir is not None:
        from config import DispatchEnvConfig
        values = DispatchEnvConfig._load_config()
        values['harness']['state_dir'] = str(args.state_dir.resolve())
        values['app']['chat_store_path'] = str((args.state_dir/'chats.sqlite3').resolve())
    from web.app import app
    server = make_server('127.0.0.1', 0, app, threaded=True)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    report = {'passed': False, 'kind': 'actual_loopback_http', 'checks': []}
    try:
        opener = build_opener(ProxyHandler({}))
        for path in ('/', '/static/execution_evidence.js', '/static/memory_evidence.js', '/static/conversation_observations.js', '/static/rolling_workspace_controls.js','/static/dispatch_tasks.js', '/api/dispatch/tasks'):
            with opener.open(f'http://127.0.0.1:{server.server_port}{path}', timeout=10) as response:
                body = response.read()
                report['checks'].append({'path': path, 'status': response.status, 'bytes': len(body),
                                         'passed': response.status == 200 and bool(body)})
        retired = ('/api/dispatch', '/api/agent_chat_with_comparison', '/api/scheduler_comparison',
                   '/api/preprocess_debug', '/api/workflow/start', '/api/workflow/next',
                   '/api/workflow/continue', '/api/workflow/reset', '/api/workflow/status')
        for path in retired:
            req = Request(f'http://127.0.0.1:{server.server_port}{path}',
                          data=None if path.endswith('/status') else b'{}',
                          headers={'Content-Type': 'application/json'})
            try:
                with opener.open(req, timeout=10) as response:
                    status = response.status
            except HTTPError as error:
                status = error.code
                error.close()
            report['checks'].append({'path': path, 'status': status, 'passed': status == 404})
        report['passed'] = all(check['passed'] for check in report['checks'])
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=10)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
