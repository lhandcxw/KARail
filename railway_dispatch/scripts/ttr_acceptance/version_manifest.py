"""Declare the backend dependency snapshot; exclude unrelated user changes."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess

def snapshot_paths(root):
    sources=set()
    for directory in ('solver','rules','models','scheduler_comparison'):
        sources.update((root/directory).rglob('*.py'))
    sources.update((root/'railway_agent/portfolio').glob('*.py'))
    sources.update(root/relative for relative in (
        'config.py','railway_agent/hierarchical_scheduler.py','railway_agent/workflow/l4_grounding.py',
        'railway_agent/workflow/layer3_scheduler.py','railway_agent/workflow/layer4_evaluation.py'))
    pending=list(sources)
    def candidate(parts):
        base=root.joinpath(*parts)
        if base.with_suffix('.py').is_file():return base.with_suffix('.py')
        if (base/'__init__.py').is_file():return base/'__init__.py'
        return None
    while pending:
        path=pending.pop()
        tree=ast.parse(path.read_text(encoding='utf-8-sig'))
        package=list(path.relative_to(root).parent.parts)
        module_names=[]
        # Package __init__ participates in actual imports and may import further dependencies.
        for i in range(1,len(package)+1):module_names.append(package[:i])
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):module_names.extend(alias.name.split('.') for alias in node.names)
            elif isinstance(node,ast.ImportFrom):
                prefix=package[:len(package)-node.level+1] if node.level else []
                parts=prefix+(node.module.split('.') if node.module else [])
                module_names.append(parts)
                module_names.extend(parts+[alias.name] for alias in node.names if alias.name!='*')
            elif isinstance(node,ast.Constant) and isinstance(node.value,str):
                if all(part.isidentifier() for part in node.value.split('.')):module_names.append(node.value.split('.'))
        for parts in module_names:
            found=candidate(parts)
            if found is not None and found not in sources:sources.add(found);pending.append(found)
    paths=set(sources)
    paths.add(root/'config/dispatch_env.yaml')
    paths.update((root/'railway_agent/prompts').glob('*.yaml'))
    paths.update(p for p in (root/'data').iterdir() if p.suffix in ('.csv','.json'))
    paths.add(root/'tests/__init__.py')
    paths.update((root/'tests/ttr_acceptance').glob('*.py'))
    paths.update((root/'scripts/ttr_acceptance').glob('*.py'))
    return sorted(p for p in paths if p.is_file())

def main():
    root=Path(__file__).resolve().parents[2];workspace=root.parent
    paths=snapshot_paths(root)
    records=[]
    for path in paths:
        relative=path.relative_to(workspace).as_posix()
        content=path.read_bytes()
        records.append({'path':relative,'sha256':hashlib.sha256(content).hexdigest(),
                        'canonical_text_sha256':hashlib.sha256(content.replace(b'\r\n',b'\n')).hexdigest()})
    output=root/'docs/ttr_acceptance_20261013/evidence/version_snapshot.json'
    payload={'scope':'Current TTR backend and import dependencies, explicit configuration/data, permanent focused tests/runners',
        'snapshot_contains_preexisting_product_changes':True,
        'not_claimed_all_authored_this_round':True,
        'canonical_text_policy':'Only CRLF-to-LF normalization, recorded separately from original raw-byte hashes',
        'excluded':'unrelated frontend/web/root history/deletions/experiments/chat database/old portfolio weights',
        'base_git_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=workspace,text=True).strip(),
        'records':records}
    output.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'files':len(records),'source_records':sum(p.suffix=='.py' for p in paths),'paths':[r['path'] for r in records]}))

if __name__=='__main__':main()
