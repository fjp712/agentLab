import io
import sqlite3
from contextlib import closing
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge import route, execute, guidance, record_result
from cases import ALL, CATALOG, catalog_for
from history import FORMAT
from history_signals import detect
from replay import write


class Bridge(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.p2 = self.root / "p2"
        self.p2.mkdir()
        self.run_dir = self.root / "run"
        self.fixtures([], "我指的是修改范围")

    def fixtures(self, rows, text):
        messages = [
            dict(
                type="response_item",
                payload=dict(type="message", role=role, content=content),
            )
            for role, content in [
                ("assistant", "结果"),
                ("user", text + " PRIVATE_SENTINEL"),
            ]
        ]
        stats, findings = detect(
            io.BytesIO(b"".join((json.dumps(x) + "\n").encode() for x in messages))
        )
        write(
            self.root / "history.json",
            dict(
                version=FORMAT,
                files={
                    "a" * 24: dict(stats=stats, day="2026-01-01", findings=findings)
                },
            ),
        )
        write(
            self.p2 / "issues.json",
            dict(
                issues=[
                    dict(
                        group=group,
                        events=[dict(role=role, sample=sample, trial="b" * 32)],
                    )
                    for group, role, sample in rows
                ]
            ),
        )

    def test_no_match_no_model(self):
        plan = route([self.p2], self.root)
        with patch("bridge.optimize") as model, self.assertRaises(ValueError):
            execute(plan, self.run_dir, "skill", "fake")
        model.assert_not_called()
        self.assertFalse(self.run_dir.exists())

    def test_exclusions_and_dedup(self):
        self.fixtures(
            [
                ("miss/value", "baseline", "inventory-02"),
                ("miss/value", "baseline", "shipping-07"),
                ("miss/exposed", "baseline", "billing-15"),
                ("miss/exposed", "candidate", "inventory-05"),
                ("timeout/value", "baseline", "inventory-02"),
            ],
            "不对，浏览器工具",
        )
        plan = route([self.p2, self.p2], self.root)
        self.assertEqual(len(plan["links"]), 1)
        self.assertEqual(plan["focus"], ["value"])
        self.assertEqual(plan["suite"]["opt"].count("inventory-02"), 1)
        self.assertTrue(
            all(
                ALL[k]["split"] == split
                for split, ids in plan["suite"].items()
                for k in ids
            )
        )
        self.assertIs(catalog_for(["inventory-02"]), CATALOG)

    def test_history_only(self):
        self.fixtures([], "你漏了验收证据")
        plan = route([self.p2], self.root)
        self.assertEqual(plan["focus"], ["evidence"])
        self.assertIn("证据", guidance(plan))

    def test_joint_run(self):
        self.fixtures([("miss/exposed", "baseline", "inventory-05")], "还是没验证")
        plan = route([self.p2], self.root)
        self.assertEqual(len(plan["links"]), 2)
        skill = "---\nname: verify-implementation\ndescription: Verify output.\n---\nVerify.\n"

        def editor(prompt, model):
            self.assertNotIn("PRIVATE_SENTINEL", prompt)
            self.assertIn("证据", prompt)
            self.assertIn("无权限", prompt)
            self.assertIn("inventory-05", prompt)
            for key in plan["suite"]["holdout"] + plan["suite"]["validation"]:
                self.assertNotIn(key, prompt)
            return {
                "general": "逐项核实每一条原始证据。",
                "domain": "区分字段缺失与未授权显示。",
            }, {}

        def agent(prompt, model):
            self.assertNotIn("PRIVATE_SENTINEL", prompt)
            ids = [k for k in ALL if k in prompt]
            answers = {
                k: dict(verdict=ALL[k]["expected"], evidence=ALL[k]["input"]["detail"])
                for k in ids
            }
            if "batch-0" in ids and "未授权显示" in prompt:
                answers["batch-0"]["verdict"] = "ok"
            return dict(marker=prompt.split()[-1], results=answers), {}

        with (
            patch("optimize.invoke", editor),
            patch("replay.evaluate.__defaults__", (agent,)),
        ):
            self.assertEqual(execute(plan, self.run_dir, skill, "fake"), "reject")
        self.assertEqual(record_result(self.run_dir), "reject")
        with closing(sqlite3.connect(self.run_dir / "issues.sqlite")) as db:
            self.assertEqual(
                db.execute(
                    "select count(*) from experiment_feedback where outcome='reject'"
                ).fetchone()[0],
                2,
            )
        result = json.loads((self.run_dir / "outcome.json").read_text())
        self.assertEqual(set(result["source_outcomes"]), set(plan["links"]))
        self.assertTrue(
            json.loads((self.run_dir / "issues.json").read_text())["issues"]
        )
        self.assertFalse(
            any(
                b"PRIVATE_SENTINEL" in p.read_bytes()
                for p in self.run_dir.rglob("*")
                if p.is_file()
            )
        )
