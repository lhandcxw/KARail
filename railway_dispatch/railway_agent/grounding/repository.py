"""Load the versioned L1 reference snapshot independently of experiment folders."""
import csv
import hashlib
import json
from pathlib import Path

from .incident_card import Knowledge


REFERENCE_ROOT = Path(__file__).resolve().parents[2] / 'data' / 'grounding' / 'l1_reference_v1'


def load_grounding_knowledge(root=REFERENCE_ROOT):
    root = Path(root).resolve()
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('schema_version') != 'karail_l1_reference_v1':
        raise ValueError('Unsupported L1 reference schema')
    required = {'stations.json', 'station_alias.json', 'trains.json', 'train_id_mapping.csv', 'plan_timetable.csv'}
    members = {item['path']: item['sha256'] for item in manifest['members']}
    if set(members) != required:
        raise ValueError('L1 reference members do not match the runtime contract')
    for name, expected in members.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'L1 reference hash mismatch: {name}')
    def read_json(name):
        return json.loads((root / name).read_text(encoding='utf-8-sig'))
    def read_csv(name, *, empty_as_none=False):
        with (root / name).open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        if empty_as_none:
            return [{key: value if value != '' else None for key, value in row.items()} for row in rows]
        return rows
    return Knowledge(read_json('stations.json'), read_json('station_alias.json'), read_json('trains.json'),
                     read_csv('train_id_mapping.csv'), read_csv('plan_timetable.csv', empty_as_none=True))
