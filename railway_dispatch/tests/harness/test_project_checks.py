"""Orchestration contracts for the local engineering checks."""
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import check_project


class ProjectCheckTests(unittest.TestCase):
    def test_failed_step_stops_later_checks_and_records_exit_code(self):
        with TemporaryDirectory() as directory, patch('builtins.print'), \
                patch.object(check_project.subprocess, 'run', return_value=CompletedProcess([], 3)) as run:
            root = Path(directory)
            self.assertFalse(check_project.run_checks(root, full=True, mcp_python=None))
            run.assert_called_once()
            report = json.loads((root / 'summary.json').read_text(encoding='utf-8'))
            self.assertFalse(report['passed'])
            self.assertEqual(report['checks'][0]['exit_code'], 3)

    def test_missing_node_is_not_a_silent_skip(self):
        with TemporaryDirectory() as directory, patch('builtins.print'), \
                patch.object(check_project.shutil, 'which', return_value=None), \
                patch.object(check_project.subprocess, 'run', return_value=CompletedProcess([], 0)):
            root = Path(directory)
            self.assertFalse(check_project.run_checks(root, full=False, mcp_python=None))
            report = json.loads((root / 'summary.json').read_text(encoding='utf-8'))
            self.assertIn('Node.js', report['error'])

    def test_full_discovery_and_optional_mcp_are_distinct(self):
        with patch.object(check_project.shutil, 'which', return_value='node'):
            commands = dict(check_project.check_commands(Path('.'), full=True, mcp_python=sys.executable))
        self.assertIn('discover', commands['python'])
        self.assertNotIn('python_smoke', commands)
        self.assertIn('tests.mcp.test_retrieval_tools', commands['mcp'])
        self.assertTrue(any(name.endswith('_test.cjs') for name in commands))
