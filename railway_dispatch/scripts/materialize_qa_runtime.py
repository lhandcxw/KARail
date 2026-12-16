"""Materialize verified QA runtime evidence without exporting training artifacts.

Original research data remains untouched. Existing destination files must match;
this tool does not overwrite a different corpus or alter the active configuration.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contained(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError(f"Asset path escapes its root: {relative}")
    return path


def verify(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"Asset missing or hash mismatch: {path}")


def copy_verified(source, target, expected):
    verify(source, expected)
    if target.exists():
        verify(target, expected)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    verify(target, expected)


def materialize(source_export, destination_root, expected_manifest_sha256):
    source_export = Path(source_export).resolve()
    source_domain = source_export.parent.parent
    destination_root = Path(destination_root).resolve()
    verify(source_export / 'manifest.json', expected_manifest_sha256)
    original = json.loads((source_export / 'manifest.json').read_text(encoding='utf-8'))
    members = {member['path']: member['sha256'] for member in original['members']}
    required = ('sources.snapshot.jsonl', 'evidence_units.jsonl')
    for name in required:
        verify(contained(source_export, name), members[name])
    sources = [json.loads(line) for line in (source_export / required[0]).read_text(encoding='utf-8').splitlines() if line.strip()]
    # Validate every source before creating destination files.
    for source in sources:
        verify(contained(source_domain, source['raw_path']), source['sha256'])
        contained(destination_root, source['raw_path'])
    export = contained(destination_root, 'exports/' + source_export.name)
    for source in sources:
        copy_verified(contained(source_domain, source['raw_path']),
                      contained(destination_root, source['raw_path']), source['sha256'])
    for name in required:
        copy_verified(contained(source_export, name), contained(export, name), members[name])
    manifest = {
        'schema_version': 'karail_qa_runtime_v1',
        'scope': 'runtime_evidence_only',
        'origin_export': source_export.name,
        'origin_manifest_sha256': expected_manifest_sha256,
        'members': [{'path': name, 'sha256': members[name]} for name in required],
    }
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    manifest_path = export / 'manifest.json'
    if manifest_path.exists() and manifest_path.read_bytes() != body:
        raise ValueError('Destination manifest differs; refusing to overwrite it')
    manifest_path.write_bytes(body)
    return {'corpus_path': str(export), 'corpus_manifest_sha256': digest(manifest_path),
            'source_count': len(sources), 'runtime_member_count': len(required),
            'origin_manifest_sha256': expected_manifest_sha256}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-export', type=Path, required=True)
    parser.add_argument('--destination-root', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    print(json.dumps(materialize(args.source_export, args.destination_root, args.manifest_sha256), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
