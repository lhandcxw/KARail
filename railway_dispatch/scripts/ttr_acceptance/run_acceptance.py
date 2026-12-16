"""Single repeatable entry. Keep this runner, tests, logs and summaries permanent."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--include-real',action='store_true')
    parser.add_argument('--budget',type=float,default=5)
    args=parser.parse_args();args.output=args.output.resolve()
    args.output.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[2];workspace=root.parent
    version_paths=[]
    for directory in ('solver','rules','models','scheduler_comparison','railway_agent','knowledge'):
        version_paths.extend((root/directory).rglob('*.py'))
    version_paths.extend((root/'tests/ttr_acceptance').glob('*.py'))
    version_paths.extend((root/'scripts/ttr_acceptance').glob('*.py'))
    version_paths.extend([root/'config.py',root/'config/dispatch_env.yaml'])
    source_hashes={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in sorted(set(version_paths)) if p.is_file()}
    phases=[('diagnosis','diagnose_original.py',['--output',str(args.output/'original_plan_diagnosis.json')]),
            ('unit','run_tests.py',['--output',str(args.output/'unit')])]
    if args.include_real:phases.append(('real','run_real_matrix.py',['--output',str(args.output/'real_matrix.json'),'--budget',str(args.budget)]))
    environment=os.environ.copy();environment.update(PYTHONIOENCODING='utf-8',PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    payload={'command':[sys.executable,'-B',*sys.argv],'git_head_at_run':subprocess.check_output(['git','rev-parse','HEAD'],cwd=workspace,text=True).strip(),
        'environment':{'interpreter':sys.executable,'python':sys.version,'platform':platform.platform(),
            'packages':{name:importlib.metadata.version(name) for name in ('pulp','highspy','pydantic','PyYAML')}},
        'formal_performance_ranking':'PAUSED_BY_USER','source_hashes_at_start':source_hashes,'phases':[]}
    for name,script,options in phases:
        command=[sys.executable,'-B',str(Path(__file__).parent/script),*options]
        log=args.output/f'{name}.log';started=time.perf_counter()
        with log.open('w',encoding='utf-8') as stream:
            result=subprocess.run(command,cwd=workspace,env=environment,stdout=stream,stderr=subprocess.STDOUT)
        payload['phases'].append({'name':name,'command':command,'exit_code':result.returncode,
                                 'wall_seconds':time.perf_counter()-started,'log':str(log)})
        payload['successful']=all(p['exit_code']==0 for p in payload['phases'])
        (args.output/'run_summary.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(payload['phases'][-1]),flush=True)
    payload['source_unchanged_during_run']=all(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==source_hashes[p.relative_to(root).as_posix()]
                                             for p in sorted(set(version_paths)) if p.relative_to(root).as_posix() in source_hashes)
    (args.output/'run_summary.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    if not payload['source_unchanged_during_run']:return 1
    return 0 if payload['successful'] else 1

if __name__=='__main__':raise SystemExit(main())
