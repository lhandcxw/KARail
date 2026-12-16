"""Real LangGraph/SQLite tests with deterministic, explicitly substituted stages."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness.contracts import ExecutionIdentity, Stage
from harness.runtime import open_stage_runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "checkpoint.db"
        self.identity = ExecutionIdentity("run-1", "task-1", "input-1", "workspace-1")
        self.calls = []

    def stages(self, *, failing=False):
        def execute(name):
            def call(state):
                self.calls.append(name)
                if name == "L3" and failing:
                    state["outputs"]["L1"]["value"] = "corrupted"
                    raise RuntimeError("deliberate L3 fixture failure")
                return {"value": name, "dependencies": list(state["outputs"])}
            return Stage(name, call)
        return [execute(name) for name in ("L1", "snapshot", "L2", "L3", "L4")]

    def open(self, *, failing=False, version="test-contract-1", review_after=()):
        return open_stage_runtime(self.database, self.stages(failing=failing),
                                  contract_version=version, review_after=review_after)

    def test_success_and_duplicate_start_guard(self):
        with self.open() as runtime:
            view = runtime.start(self.identity, {"incident": "fixture"})
            self.assertTrue(view.execution_done)
            self.assertEqual(self.calls, ["L1", "snapshot", "L2", "L3", "L4"])
            with self.assertRaises(ValueError):
                runtime.start(self.identity, {})
            with self.assertRaises(ValueError):
                runtime.resume(self.identity)

    def test_failed_l3_resume_keeps_successful_outputs(self):
        with self.open(failing=True) as runtime:
            with self.assertRaisesRegex(RuntimeError, "deliberate L3"):
                runtime.start(self.identity, {})
            view = runtime.inspect(self.identity)
            self.assertEqual(view.next_nodes, ("L3",))
            self.assertEqual(view.state["outputs"]["L1"]["value"], "L1")
            self.assertTrue(view.errors)
        self.calls.clear()
        with self.open() as runtime:
            # Reopening and inspection do not execute anything.
            self.assertEqual(runtime.inspect(self.identity).next_nodes, ("L3",))
            self.assertEqual(self.calls, [])
            self.assertTrue(runtime.resume(self.identity).execution_done)
        self.assertEqual(self.calls, ["L3", "L4"])

    def test_fresh_process_requires_explicit_resume(self):
        with self.open(failing=True) as runtime:
            with self.assertRaises(RuntimeError):
                runtime.start(self.identity, {})
        script = '''
import sys
from harness.contracts import ExecutionIdentity, Stage
from harness.runtime import open_stage_runtime
calls=[]
def stage(name):
    def execute(state):
        calls.append(name)
        return {"value":name}
    return Stage(name, execute)
identity=ExecutionIdentity("run-1","task-1","input-1","workspace-1")
with open_stage_runtime(sys.argv[1], [stage(n) for n in ("L1","snapshot","L2","L3","L4")], contract_version="test-contract-1") as runtime:
    assert runtime.inspect(identity).next_nodes == ("L3",)
    assert calls == []
    assert runtime.resume(identity).execution_done
    assert calls == ["L3","L4"], calls
'''
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.database)],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_human_review_survives_reopen_without_replaying_l2(self):
        with self.open(review_after=("L2",)) as runtime:
            view = runtime.start(self.identity, {})
            self.assertFalse(view.execution_done)
            self.assertEqual(view.interrupts[0]["after_stage"], "L2")
            with self.assertRaises(ValueError):
                runtime.resume(self.identity)
        self.calls.clear()
        with self.open(review_after=("L2",)) as runtime:
            view = runtime.resume(self.identity, review={"action": "continue", "actor": "test"})
            self.assertTrue(view.execution_done)
            self.assertEqual(view.state["reviews"]["L2"]["actor"], "test")
        self.assertEqual(self.calls, ["L3", "L4"])

    def test_changed_identity_or_contract_is_rejected(self):
        with self.open(failing=True) as runtime:
            with self.assertRaises(RuntimeError):
                runtime.start(self.identity, {})
            for field in ("task_id", "input_version", "workspace_version"):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    runtime.resume(replace(self.identity, **{field: "changed"}))
        with self.open(version="incompatible-contract") as runtime:
            with self.assertRaises(ValueError):
                runtime.resume(self.identity)

    def test_executions_are_isolated(self):
        with self.open() as runtime:
            runtime.start(self.identity, {"incident": "A"})
            other = replace(self.identity, run_id="run-2", task_id="task-2")
            runtime.start(other, {"incident": "B"})
            self.assertEqual(runtime.inspect(self.identity).state["request"]["incident"], "A")

    def test_nonportable_stage_output_is_not_checkpointed(self):
        stages = [Stage("L1", lambda state: {"invalid": float("nan")})]
        with open_stage_runtime(self.database, stages, contract_version="invalid-output") as runtime:
            with self.assertRaises(ValueError):
                runtime.start(self.identity, {})
            self.assertEqual(runtime.inspect(self.identity).state["outputs"], {})

    def test_unknown_execution_cannot_resume(self):
        with self.open() as runtime:
            self.assertFalse(runtime.inspect(self.identity).execution_done)
            with self.assertRaises(ValueError):
                runtime.resume(self.identity)


if __name__ == "__main__":
    unittest.main()
