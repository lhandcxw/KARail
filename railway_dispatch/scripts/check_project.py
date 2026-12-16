"""Run repeatable KARail engineering checks from the product directory."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]


def check_commands(output, *, full, mcp_python):
    python = [sys.executable, '-X', 'utf8', '-B', '-m']
    yield 'architecture', [*python, 'scripts.audit_architecture', '--strict',
                           '--output', output / 'architecture.json']
    yield 'assets', [*python, 'scripts.audit_runtime_assets', '--strict',
                     '--output', output / 'assets.json']
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required for the Web checks')
    for pattern, options in [('web/static/*.js', ['--check']), ('tests/harness/*_test.cjs', [])]:
        files = sorted(ROOT.glob(pattern))
        if not files:
            raise RuntimeError(f'No Web checks found for {pattern}')
        for path in files:
            yield path.relative_to(ROOT).as_posix(), [node, *options, path]
    if full:
        yield 'python', [*python, 'unittest', 'discover', '-s', 'tests', '-t', '.', '-v']
    else:
        yield 'python_smoke', [*python, 'unittest',
                               'tests.harness.test_task_store.TaskContractTests',
                               'tests.harness.test_incident_fields', 'tests.harness.test_agent_routing',
                               'tests.harness.test_evidence_transport', 'tests.harness.test_solver_scope',
                               'tests.harness.test_workspace_queries', 'tests.harness.test_domain_codec',
                               'tests.harness.test_dispatch_graph', 'tests.harness.test_failure_routing',
                               'tests.harness.test_local_http_boundary',
                               'tests.harness.test_langchain_tools', 'tests.ttr_acceptance.test_rolling',
                               'tests.ttr_acceptance.test_timetable_metrics']
    if mcp_python is not None:
        yield 'mcp', [mcp_python, '-X', 'utf8', '-B', '-m', 'unittest', '-v',
                      'tests.mcp.test_retrieval_tools']


def run_checks(output, *, full, mcp_python):
    report = {'mode': 'full' if full else 'smoke', 'separate_mcp': mcp_python is not None,
              'passed': False, 'checks': []}
    try:
        for name, command in check_commands(output, full=full, mcp_python=mcp_python):
            print(f'[RUN] {name}', flush=True)
            started = time.perf_counter()
            result = subprocess.run(command, cwd=ROOT)
            report['checks'].append({'name': name, 'exit_code': result.returncode,
                                     'seconds': round(time.perf_counter() - started, 3)})
            if result.returncode:
                print(f'[FAIL] {name}', file=sys.stderr)
                break
        else:
            report['passed'] = True
    except (OSError, RuntimeError) as exc:
        report['error'] = str(exc)
        print(f'[FAIL] {exc}', file=sys.stderr)
    (output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report['passed']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full', action='store_true', help='Use unittest discovery instead of smoke tests')
    parser.add_argument('--mcp-python', type=Path, help='Also run retrieval contracts in this interpreter')
    parser.add_argument('--output', type=Path, help='Save local reports in a new directory')
    args = parser.parse_args()
    if args.mcp_python:
        args.mcp_python = args.mcp_python.absolute()
        if not args.mcp_python.is_file():
            parser.error('MCP interpreter does not exist')
    if args.output:
        if args.output.exists():
            parser.error('Choose a new output directory to preserve previous reports')
        args.output.mkdir(parents=True)
        passed = run_checks(args.output.absolute(), full=args.full, mcp_python=args.mcp_python)
    else:
        with TemporaryDirectory() as directory:
            passed = run_checks(Path(directory), full=args.full, mcp_python=args.mcp_python)
    if not passed:
        raise SystemExit(1)
    print('[PASS] Requested checks completed')


if __name__ == '__main__':
    main()
