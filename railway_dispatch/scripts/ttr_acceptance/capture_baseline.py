"""Capture current files without changing original inputs or historical results."""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
import sys

def main():
    root=Path(__file__).resolve().parents[2]; workspace=root.parent
    output=root/'docs/ttr_acceptance_20261013/evidence'
    output.mkdir(parents=True,exist_ok=True)
    def git(*args):return subprocess.check_output(['git',*args],cwd=workspace)
    protected=[]
    for directory in (root/'data',root/'experiments',workspace/'datasets',root/'knowledge/portfolio'):
        if directory.exists():protected.extend(p for p in directory.rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    protected=sorted(set(protected))
    hashes={p.relative_to(workspace).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
    payload={'git_head':git('rev-parse','HEAD').decode().strip(),
        'branch':git('branch','--show-current').decode().strip(),
        'environment':{'interpreter':sys.executable,'python':sys.version,'platform':platform.platform(),
            'packages':{p:importlib.metadata.version(p) for p in ('pulp','highspy','pydantic','PyYAML')}},
        'protected_hashes':hashes,'protected_count':len(hashes)}
    (output/'baseline.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'git_status_before.z').write_bytes(git('status','--porcelain=v1','-z'))
    print(json.dumps({'protected_count':len(hashes),'head':payload['git_head']}))

if __name__=='__main__':main()
