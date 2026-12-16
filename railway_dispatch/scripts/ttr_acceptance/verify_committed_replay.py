"""Export a named commit and replay the permanent entry without the dirty sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--commit',required=True)
    parser.add_argument('--include-real',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[2];workspace=root.parent
    manifest=json.loads((root/'docs/ttr_acceptance_20261013/evidence/version_snapshot.json').read_text(encoding='utf-8'))
    commit=subprocess.check_output(['git','rev-parse',args.commit],cwd=workspace,text=True).strip()
    selected=[r['path'] for r in manifest['records']]
    archive=args.output/'committed_backend.zip'
    archive_command=['git','archive','--format=zip','--output',str(archive),commit,*selected]
    subprocess.run(archive_command,cwd=workspace,check=True)
    exported=args.output/'source'
    exported.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as zip_source:
        for item in zip_source.infolist():
            resolved=(exported/item.filename).resolve()
            if not resolved.is_relative_to(exported.resolve()):raise ValueError('Archive path outside replay directory')
        zip_source.extractall(exported)
    mismatches=[];newline_differences=[]
    for row in manifest['records']:
        path=exported/row['path']
        if not path.is_file():mismatches.append(row['path']);continue
        content=path.read_bytes()
        if hashlib.sha256(content.replace(b'\r\n',b'\n')).hexdigest()!=row['canonical_text_sha256']:
            mismatches.append(row['path'])
        elif hashlib.sha256(content).hexdigest()!=row['sha256']:
            newline_differences.append(row['path'])
    if mismatches:raise RuntimeError('Commit/source mismatch: '+repr(mismatches))
    # The exported project has its own imports/configuration/data. No production
    # path in the dirty checkout is injected into PYTHONPATH.
    results=args.output/'results'
    command=[sys.executable,'-B',str(exported/'railway_dispatch/scripts/ttr_acceptance/run_acceptance.py'),
             '--output',str(results),'--budget','5']
    if args.include_real:command.append('--include-real')
    env=os.environ.copy();env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',PYTHONUTF8='1')
    with (args.output/'replay.log').open('w',encoding='utf-8') as stream:
        result=subprocess.run(command,cwd=exported,env=env,stdout=stream,stderr=subprocess.STDOUT)
    payload={'commit':commit,'source_hash_mismatches':mismatches,'verified_snapshot_files':len(selected),
             'git_line_ending_normalization_only':newline_differences,
             'archive_command':archive_command,'replay_command':command,'exit_code':result.returncode,
             'source_checkout':str(exported),'results':str(results),
             'scope':'Focused backend replay; not old experiments or full application deployment certification'}
    (args.output/'replay_summary.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(payload,ensure_ascii=False))
    return result.returncode

if __name__=='__main__':raise SystemExit(main())
