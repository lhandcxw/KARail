"""Permanent unittest entry with raw log, cases and public-call evidence."""
import argparse
import contextlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tests.ttr_acceptance import fixtures,test_core

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    suite=unittest.defaultTestLoader.loadTestsFromModule(test_core)
    with (args.output/'tests.log').open('w',encoding='utf-8') as stream,contextlib.redirect_stderr(stream):
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    payload={'command':[sys.executable,'-B',*sys.argv],'tests_run':result.testsRun,'successful':result.wasSuccessful(),
        'failures':[(str(case),trace) for case,trace in result.failures],
        'errors':[(str(case),trace) for case,trace in result.errors],'calls':fixtures.json_safe(fixtures.CALLS)}
    (args.output/'tests.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({'tests':result.testsRun,'passed':result.wasSuccessful(),'calls':len(fixtures.CALLS)}))
    return 0 if result.wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(main())
