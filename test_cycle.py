import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import closing

from cycle import cycle, memory, prior_focus
from daily import discover, plan_for, LABEL, topic_of
from cases import DISPLAY, catalog_for, PREVIOUS
from jev import OPTIONS, payload


def classification(choice="verification"):
    return dict(
        model="jev-1.14.0",
        choice=choice,
        probabilities={k: float(choice == k) for k in OPTIONS},
        confidence=1,
    )


class Daily(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "2026/05/01"
        self.source.mkdir(parents=True)
        self.day = date(2026, 5, 1)
        self.message = "PRIVATE 下降时有箭头，不用显示负号。"
        self.hits = {"a" * 24: dict(topic=LABEL)}

    def fixture(self, letter, text):
        file = self.source / ("rollout-2026-05-01T01-00-00-" + letter * 36 + ".jsonl")
        file.write_text(
            json.dumps(
                dict(
                    type="response_item",
                    payload=dict(type="message", role="user", content=text),
                )
            )
            + "\n"
        )

    def test_local_allowlist(self):
        self.fixture("a", self.message)
        self.fixture("b", self.message)
        self.fixture("c", "是否下降时有箭头就不用显示负号？")
        self.fixture("d", "下降时有箭头，不要去掉负号")
        hits = discover(self.root, 7, {"a" * 36}, self.day)
        self.assertEqual(len(hits), 1)
        self.assertNotIn("PRIVATE", json.dumps(hits))
        self.assertNotIn("PRIVATE", json.dumps(payload(LABEL)))
        self.assertRaises(ValueError, discover, self.root, 7, set(), self.day)
        self.assertEqual(topic_of("没有权限不能返回字段"), "restricted_field")

    def test_reject_non_audit(self):
        with (
            patch("cycle.jev.token", return_value="fake"),
            patch("cycle.jev.predict", return_value=classification("scope")),
            patch("cycle.execute") as execute,
        ):
            cycle(self.root, self.hits, "skill", "model", True)
            execute.assert_not_called()

    def test_feedback_boundaries(self):
        plan = plan_for(dict(hits=self.hits, classification=classification()))
        self.assertIs(catalog_for(["pack-1"]), PREVIOUS)
        self.assertTrue(
            all(
                DISPLAY[k]["split"] == split
                for split, ids in plan["suite"].items()
                for k in ids
            )
        )
        with closing(memory(self.root)) as db:
            db.execute(
                "insert into experiments values(?,?,?,?,?)",
                ("a", LABEL, "old", "reject", "hash"),
            )
            folder = self.root / "old"
            folder.mkdir()
            for split in ["holdout", "validation", "opt"]:
                sample = plan["suite"][split][0]
                (folder / "issues.json").write_text(
                    json.dumps(
                        dict(
                            issues=[
                                dict(
                                    group="bad_evidence/value",
                                    events=[dict(sample=sample, role="baseline")],
                                )
                            ]
                        )
                    )
                )
                prior_focus(db, self.root, LABEL, plan)
                self.assertEqual("evidence" in plan["focus"], split == "opt")

    def test_end_to_end(self):
        skill = "---\nname: verify-implementation\ndescription: Verify output.\n---\nVerify.\n"

        def agent(prompt, model):
            self.assertNotIn("PRIVATE", prompt)
            return dict(
                marker=prompt.split()[-1],
                results={
                    k: dict(verdict=v["expected"], evidence=v["input"]["detail"])
                    for k, v in DISPLAY.items()
                    if k in prompt
                },
            ), {}

        def editor(prompt, model):
            self.assertNotIn("direction-holdout", prompt)
            self.assertIn("direction-opt", prompt)
            return dict(
                general="核对展示与预期是否一致。", domain="检查数值与方向是否重复。"
            ), {}

        with (
            patch("cycle.jev.token", return_value="fake"),
            patch("cycle.jev.predict", return_value=classification()) as predict,
            patch("optimize.invoke", editor),
            patch("replay.evaluate.__defaults__", (agent,)),
        ):
            cycle(self.root, self.hits, skill, "fake", True)
            cycle(self.root, self.hits, skill, "fake", True)
            predict.assert_called_once()
        with closing(memory(self.root)) as db:
            run, verdict = db.execute("select run,verdict from experiments").fetchone()
            self.assertEqual(verdict, "keep_baseline")
            self.assertTrue((self.root / run / "issues.sqlite").is_file())
            (self.root / run / "report.json").write_text("{}")
            self.assertRaises(
                ValueError, cycle, self.root, self.hits, skill, "fake", True
            )

    def test_direction_scoring(self):
        from cases import grade

        for key, case in DISPLAY.items():
            evidence = case["input"]["detail"]
            verdict = case["expected"]
            self.assertEqual(
                grade(key, dict(verdict=verdict, evidence=evidence)), "pass"
            )
            self.assertEqual(
                grade(key, dict(verdict=verdict, evidence={})), "bad_evidence"
            )
            flipped = "ok" if verdict == "mismatch" else "mismatch"
            self.assertIn(
                grade(key, dict(verdict=flipped, evidence=evidence)),
                ("miss", "false_alarm"),
            )

    def test_restricted_only(self):
        from cases import EXTRA

        plan = plan_for(
            {
                "hits": {"f" * 24: {"topic": "restricted_field"}},
                "classification": classification(),
            }
        )
        for split, ids in plan["suite"].items():
            self.assertEqual({EXTRA[k]["topic"] for k in ids}, {"hidden", "exposed"})
            self.assertTrue(all(EXTRA[k]["split"] == split for k in ids))
        self.assertNotIn("PRIVATE", json.dumps(plan))

    def test_context_and_empty_window(self):
        self.fixture("a", "# AGENTS.md " + self.message)
        self.fixture("b", "请保留原有格式")
        self.assertFalse(discover(self.root, 7, {"c" * 36}, self.day))
        with patch("cycle.jev.predict") as predict:
            cycle(self.root, {}, "skill", "fake", True)
            predict.assert_not_called()
