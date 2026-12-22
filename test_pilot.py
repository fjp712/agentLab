import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optimize import optimize
from replay import evaluate
from cases import grade, sample_ids


class Pilot(unittest.TestCase):
    def test_no_marker(self):
        result = evaluate("skill", ["inventory-01"], "test", lambda *args: ({}, {}))
        self.assertEqual(result["status"]["inventory-01"], "unloaded")

    def test_typed_evidence(self):
        self.assertEqual(
            grade("shipping-08", {"verdict": "ok", "evidence": {"expedited": 0}}),
            "bad_evidence",
        )

    def test_optimization_split(self):
        skill = "---\nname: verify-implementation\ndescription: Verify fields.\n---\nCheck output.\n"

        def run(root, text, ids, *args):
            self.assertEqual(ids, sample_ids("opt"))
            return {"status": dict.fromkeys(ids, "pass")}

        def model(prompt, name):
            for key in sample_ids("holdout") + sample_ids("validation"):
                self.assertNotIn(key, prompt)
            return {
                "general": "逐项核实输入与输出证据。",
                "domain": "分别核实字段权限和值类型。",
            }, {}

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("optimize.run_batch", run),
            patch("optimize.invoke", model),
        ):
            candidate = optimize(Path(tmp), skill, "fake")
            self.assertIn("核实字段权限", candidate)
            self.assertIn("逐项核实", candidate)


class Evaluation(unittest.TestCase):
    def test_declines_regression_and_missing_evidence(self):
        from pilot import compare

        def decision(before, after):
            pair = {
                role: {"status": {"inventory-01": status}}
                for role, status in [("baseline", before), ("candidate", after)]
            }
            return compare([pair])["outcome"]

        self.assertEqual(decision("pass", "miss"), "reject")
        self.assertEqual(decision("pass", "pass"), "keep_baseline")
        self.assertEqual(decision("miss", "pass"), "review")
        self.assertEqual(decision("timeout", "pass"), "inconclusive")

    def test_trace_and_replay(self):
        from feedback import loop
        from pilot import collect

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "example"
            result = loop(root)
            self.assertEqual(
                [x["result"] for x in result["replayed"]], ["miss", "miss"]
            )
            self.assertEqual(result["comparison"]["metrics"]["baseline"]["correct"], 7)
            self.assertEqual(
                result["comparison"]["metrics"]["candidate"]["correct"], 10
            )
            self.assertEqual(collect(root)["added"], 0)

    def test_snapshot_excludes_environment(self):
        from replay import snapshot, SECTIONS

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "skill.md"
            body = "---\nname: verify-implementation\n---\n## excluded\nPRIVATE\n"
            source.write_text(body + "".join("## " + s + "\ntext\n" for s in SECTIONS))
            self.assertNotIn("PRIVATE", snapshot(source))
            source.write_text(source.read_text() + "https://example.com")
            with self.assertRaises(ValueError):
                snapshot(source)

    def test_replay_preserves_batch_and_detects_drift(self):
        from replay import replay, run_batch
        from runner import CallError

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ids = sample_ids("opt")
            trial = "a" * 32
            from replay import digest

            skill = "fake"
            result = {"status": dict.fromkeys(ids, "timeout"), "skill": digest(skill)}
            with patch("replay.evaluate", return_value=result):
                run_batch(root, skill, ids, "fake", "baseline", trial)
            with patch("replay.run_batch") as rerun:
                replay(root, trial, "baseline", ids[0])
                self.assertEqual(rerun.call_args.args[2], ids)
            next((root / "skills").glob("*.md")).write_text("changed")
            with self.assertRaises(ValueError):
                replay(root, trial, "baseline", ids[0])

            def timeout(*args):
                raise CallError("timeout")

            self.assertEqual(
                evaluate("fake", ids, "fake", timeout)["status"][ids[0]], "timeout"
            )
