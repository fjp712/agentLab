import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from isolation import passes
from weekly import install, weekly
from test_weekly import SKILL, ROWS, item


def result(verdict):
    return ROWS.replace("helped", verdict)


class Isolation(TestCase):
    def test_threshold(self):
        rows = [result("confounded")] * 3
        self.assertTrue(passes(rows, "audit", ROWS))
        for decision in ("hurt", "confounded", "no observed effect", "unrecognized"):
            self.assertFalse(passes([ROWS] * 3, "audit", result(decision)))
        self.assertFalse(passes(rows[:2], "audit", ROWS))
        self.assertFalse(passes([ROWS, ROWS, result("hurt")], "audit", ROWS))

    def setUp(self):
        self.synthetic = True
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "audit/SKILL.md"
        self.path.parent.mkdir()
        self.path.write_text(SKILL)
        self.edits = [
            dict(op="append", text=t) for t in ("Keep A.", "Skip B.", "Keep C.")
        ]
        self.votes = {
            "edit-1": "confounded",
            "edit-2": "hurt",
            "edit-3": "no observed effect",
            "merged": "confounded",
        }

    def run_week(self, preview=False):
        def fake(prompt, model):
            self.assertNotIn("mock-value", prompt)
            if "一组独立历史任务" in prompt:
                self.assertNotIn("historical evidence", prompt)
                return dict(answers={"0": "first", "1": "second"}), {}
            return dict(
                notes="test",
                edits=self.edits,
                text="<edits>\n"
                + (
                    ROWS
                    if "independent_rollouts" in prompt
                    and getattr(self, "positive", False)
                    else result("confounded")
                )
                + "\n</edits>\nNO_ENTRY",
            ), {}

        with (
            patch("optimize.invoke", fake),
            patch("isolation.review", return_value=ROWS)
            if self.synthetic
            else nullcontext(),
        ):
            return weekly(
                self.root, self.path, "mock", [item(1), item(2)], apply=not preview
            )

    def compare(self, work, visible, changed, model, training, number):
        stage = work.parents[2].name
        if stage == "merged":
            self.assertNotIn("Skip B.", changed)
            self.assertIn("Keep A.", changed)
            self.assertIn("Keep C.", changed)
        else:
            self.assertEqual(sum(e["text"] in changed for e in self.edits), 1)
        return result("helped" if number < 3 else self.votes[stage])

    def test_preview_reuse_install_recheck_rollback(self):
        with patch("isolation.compare", side_effect=self.compare) as compare:
            self.assertEqual(self.run_week(True), "supported")
            self.assertEqual(self.path.read_text(), SKILL)
            self.assertEqual(self.run_week(), "installed")
            self.assertEqual(compare.call_count, 12)
        folder = next(self.root.glob("*/backup.md")).parent
        self.assertNotIn("Skip B.", self.path.read_text())
        self.assertEqual(install(self.path, folder, rollback=True), "rolled_back")
        self.assertEqual(self.path.read_text(), SKILL)
        for stage in ("merged", "edit-1"):
            path = next(self.root.glob("*/" + stage + "/*/1/result.json"))
            saved = path.read_bytes()
            path.write_text(json.dumps({"rows": result("hurt")}))
            with self.assertRaisesRegex(ValueError, "evidence"):
                with patch("isolation.review", return_value=ROWS):
                    install(self.path, folder)
            path.write_bytes(saved)

    def test_merged_hurt(self):
        self.votes["merged"] = "hurt"
        with patch("isolation.compare", side_effect=self.compare):
            self.assertEqual(self.run_week(), "keep_baseline")
        self.assertEqual(self.path.read_text(), SKILL)
        self.assertFalse(list(self.root.glob("*/backup.md")))

    def test_native_no_survivors_skip_merge(self):
        self.synthetic = False
        self.edits = self.edits[:1]
        self.assertEqual(self.run_week(), "keep_baseline")
        self.assertEqual(len(list(self.root.glob("*/edit-1/*/*/result.json"))), 3)
        self.assertFalse(list(self.root.glob("*/merged")))

    def test_failed_round_resumes_without_repeating_votes(self):
        self.edits = self.edits[:1]

        def interrupted(work, visible, changed, model, training, number):
            if number == 2:
                raise TimeoutError()
            return ROWS

        with patch("isolation.compare", side_effect=interrupted):
            with self.assertRaises(TimeoutError):
                self.run_week()
        self.assertEqual(self.path.read_text(), SKILL)
        with patch("isolation.compare", return_value=ROWS) as resumed:
            self.assertEqual(self.run_week(), "installed")
            self.assertEqual(resumed.call_count, 4)
        self.assertEqual(len(list(self.root.glob("*/merged/*/*/result.json"))), 3)

    def test_dependent_edit_cannot_ride_along(self):
        self.edits = [
            self.edits[0],
            dict(op="replace", match="Keep A.", text="Dependent."),
        ]
        with patch("isolation.compare", return_value=ROWS) as compare:
            self.assertEqual(self.run_week(), "installed")
            self.assertEqual(compare.call_count, 6)
        self.assertNotIn("Dependent.", self.path.read_text())
        self.assertIn("Keep A.", self.path.read_text())

    def test_native_summary_reuses_rounds_and_verifies_install(self):
        self.synthetic = False
        self.positive = True
        self.edits = self.edits[:1]
        self.assertEqual(self.run_week(True), "supported")
        folder = next(self.root.glob("*/merged/*/summary.json")).parents[2]
        with (
            patch("isolation.compare", side_effect=AssertionError),
            patch("isolation.aggregate", side_effect=AssertionError),
        ):
            self.assertEqual(self.run_week(), "installed")
        self.assertEqual(install(self.path, folder, rollback=True), "rolled_back")
        summary = next(folder.glob("merged/*/summary.json"))
        record = json.loads(summary.read_text())
        record["rows"] = result("hurt")
        summary.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "Changed summary"):
            install(self.path, folder)
        self.assertEqual(self.path.read_text(), SKILL)
