import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from outbound import task, project
from replay import experiment
from test_blind import SKILL


class Native(TestCase):
    def test_single(self):
        row = dict(
            request="Inspect records",
            id="first",
            source="s",
            answer="historical observation",
            tools={},
            evidence=[],
        )
        commands = []

        def editor(prompt, model):
            commands.append(prompt)
            return dict(
                edits=[
                    dict(op="after", match="Report.", text="Preserve observations.")
                ],
                notes="Check observations",
                text="<experience>cue: audits\nlesson: keep observations\nevidence: probe cited records\nconfidence: provisional</experience>",
            ), {}

        def respond(prompt, model):
            self.assertNotIn(row["answer"], prompt)
            return dict(answer="fresh response"), {}

        with (
            tempfile.TemporaryDirectory() as d,
            patch("blind.invoke", respond),
            patch("optimize.invoke", editor),
        ):
            report = experiment(Path(d) / "one", dict(opt=[task(row)]), SKILL, "mock")
            self.assertEqual(report["outcome"], "pending_validation")
            self.assertEqual(len(commands), 4)
            self.assertIn("historical observation", commands[0])
            self.assertIn("fresh response", commands[0])
            self.assertIn("Preserve observations.", commands[2])
            self.assertTrue(report["reflection"]["retained"])
            second = experiment(
                Path(d) / "two",
                dict(opt=[task(dict(row, id="another", source="another"))]),
                SKILL,
                "mock",
            )
            self.assertEqual(second["reflection"]["prior"], 1)
            self.assertIn("keep observations", commands[4])

    def test_projection(self):
        raw = (
            "任务\n密码 abc\nuserName=demo\n```js\nconst x=1;\n```\n![pic](a.jpg)\n结论"
        )
        self.assertNotIn("abcXYZ", project("密码：\nabcXYZ"))
        self.assertEqual(project(raw).replace("[已省略]", "").split(), ["任务", "结论"])

    def test_later_validation_does_not_refit(self):
        from native import trial
        from history import fingerprint
        from replay import digest
        from ledger import snapshot

        items = [
            dict(
                request=name,
                id=str(i),
                source=str(i),
                answer="hidden",
                tools={},
                evidence=[],
            )
            for i, name in enumerate(["flow", "stock", "fees"])
        ]
        reviews = [
            dict(
                id=str(i),
                expected=dict(
                    rule="1", facts="short by one", criterion="state quantity"
                ),
                review_rule="1",
                rules={"1": "count"},
                topic=fingerprint(item["request"]),
                pattern=item["request"],
                lines=[5],
            )
            for i, item in enumerate(items)
            if i
        ]

        def editor(prompt, model):
            return dict(
                edits=[dict(op="append", text="Recheck.")],
                notes="comparison",
                text="NO_ENTRY",
            ), {}

        def respond(prompt, model):
            self.assertNotIn("hidden", prompt)
            if "rubric" in prompt:
                return dict(
                    duty="pass" if "strong" in prompt else "miss",
                    business="unknown",
                    quote="reply",
                    basis="checked",
                ), {}
            return dict(
                answer="strong reply" if "Recheck." in prompt else "reply"
            ), dict(seconds=1, usage=dict(input_tokens=20, output_tokens=2))

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("blind.invoke", respond),
            patch("optimize.invoke", editor),
        ):
            root = Path(tmp)
            report = trial(root, items, SKILL, "mock", "audit")
            self.assertEqual(report["outcome"], "pending_validation")
            key = next(root.glob("*/report.json")).parent.name
            with patch(
                "optimize.optimize", side_effect=AssertionError("must not refit")
            ):
                result = trial(
                    root, items, SKILL, "mock", "audit", evaluate=key, reviews=reviews
                )
                self.assertEqual(result["candidate"], report["candidate"])
                self.assertEqual(result["outcome"], "review")
                self.assertEqual(digest(snapshot(root, key)), report["base"])
                with self.assertRaises(ValueError):
                    trial(root, items, SKILL, "mock", "audit", selected="2")

    def test_private_patch_and_no_tool_payload(self):
        from native import trial

        raw = SKILL + "密码 mock-pass\n```js\nconst demo=42;\n```\n"
        item = dict(
            request="Review shipment",
            source="src",
            id="new",
            answer="Context",
            tools={"ok": 1},
            evidence=[
                dict(line=3, status="ok", text="tool-dump", images=["attachment"])
            ],
        )

        def editor(prompt, model):
            for secret in (
                "mock-pass",
                "const demo",
                "tool-dump",
                "attachment-private",
            ):
                self.assertNotIn(secret, prompt)
            return dict(
                notes="Improve",
                edits=[dict(op="append", text="Check delivery.")],
                text="NO_ENTRY",
            ), {}

        with (
            tempfile.TemporaryDirectory() as d,
            patch("optimize.invoke", editor),
            patch("blind.invoke", return_value=({"answer": "done"}, {})),
        ):
            root = Path(d)
            trial(root, [item], raw, "mock", "audit")
            private = next(root.glob("*/candidate.local.md")).read_text()
            self.assertIn("mock-pass", private)
            self.assertIn("Check delivery.", private)
            self.assertNotIn("mock-pass", next(root.glob("*/candidate.md")).read_text())
