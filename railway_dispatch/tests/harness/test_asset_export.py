"""Runtime export verifies originals and excludes training artifacts."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.materialize_qa_runtime import materialize


class AssetExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'research/exports/frozen_fixture'
        self.source.mkdir(parents=True)
        raw = self.root / 'research/raw/original.txt'
        raw.parent.mkdir()
        raw.write_text('fixture original', encoding='utf-8')
        self.raw = raw
        self.hash = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        source = {'source_id': 'fixture', 'raw_path': 'raw/original.txt', 'sha256': self.hash(raw)}
        (self.source / 'sources.snapshot.jsonl').write_text(json.dumps(source) + '\n', encoding='utf-8')
        (self.source / 'evidence_units.jsonl').write_text('{}\n', encoding='utf-8')
        (self.source / 'train.jsonl').write_text('training fixture\n', encoding='utf-8')
        members = [{'path': name, 'sha256': self.hash(self.source / name)}
                   for name in ('sources.snapshot.jsonl', 'evidence_units.jsonl', 'train.jsonl')]
        (self.source / 'manifest.json').write_text(json.dumps({'members': members}), encoding='utf-8')
        self.pin = self.hash(self.source / 'manifest.json')
        self.target = self.root / 'product'

    def test_export_is_reproducible_and_does_not_include_training(self):
        first = materialize(self.source, self.target, self.pin)
        second = materialize(self.source, self.target, self.pin)
        self.assertEqual(first, second)
        export = Path(first['corpus_path'])
        self.assertFalse((export / 'train.jsonl').exists())
        self.assertEqual((self.target / 'raw/original.txt').read_bytes(), self.raw.read_bytes())
        self.assertEqual(self.hash(self.source / 'manifest.json'), self.pin)

    def test_changed_original_is_rejected_before_export(self):
        self.raw.write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            materialize(self.source, self.target, self.pin)
        self.assertFalse(self.target.exists())

    def test_different_destination_file_is_not_overwritten(self):
        raw = self.target / 'raw/original.txt'
        raw.parent.mkdir(parents=True)
        raw.write_text('unrelated existing file', encoding='utf-8')
        with self.assertRaises(ValueError):
            materialize(self.source, self.target, self.pin)
        self.assertEqual(raw.read_text(encoding='utf-8'), 'unrelated existing file')


if __name__ == '__main__':
    unittest.main()
