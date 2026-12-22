import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from integrate import integrate
from stream import run
from test_stream import SKILL
from conversations import serial


def tasks(*ids):
    return {
        key: dict(
            content=serial(
                [
                    key,
                    None,
                    2,
                    dict(
                        type="response_item", payload=dict(role="user", content="audit")
                    ),
                ]
            ),
            threads=[key],
            root=key,
        )
        for key in ids
    }


class IntegrationTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = []

        def fake(prompt, model, **kwargs):
            self.calls.append(prompt)
            return dict(
                answer="offline comparison",
                notes="supported",
                changes=[dict(old="Report.", new="Check evidence. Report.")],
                text="<experience>cue: audit\nlesson: evidence first\nevidence: changed result\nconfidence: provisional</experience>",
            ), {}

        mock = patch("stream.invoke", fake)
        mock.start()
        self.addCleanup(mock.stop)

    def test_integrate_once(self):
        source = run(self.root, "audit", SKILL, "m", tasks("a", "b"), "1")
        before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
        self.calls.clear()
        with (
            patch("cycle.collect", side_effect=AssertionError),
            patch("stream.run", side_effect=AssertionError),
        ):
            folder = integrate(self.root, "audit", source.name, "m", "1")
            self.assertEqual(len(self.calls), 8)
            self.assertTrue(all("evidence first" in p for p in self.calls))
            self.assertIn("Check evidence.", (folder / "SKILL.md").read_text())
            self.assertIn("+Check evidence.", (folder / "changes.diff").read_text())
            self.assertEqual(
                integrate(self.root, "audit", source.name, "m", "1"), folder
            )
            self.assertEqual(len(self.calls), 8)
        self.assertEqual(
            before, {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
        )
        with self.assertRaises(ValueError):
            integrate(self.root, "other", source.name, "m", "1")

    def test_weekly_reuse(self):
        run(self.root, "audit", SKILL, "m", tasks("a", "b"), "1")
        self.calls.clear()
        folder = run(self.root, "audit", SKILL, "m", tasks("b", "c"), "2")
        self.assertIn("evidence first", self.calls[1])
        self.assertEqual(
            json.loads((folder / "report.json").read_text())["prior"], ["a"]
        )
        self.calls.clear()
        run(self.root, "other", SKILL.replace("audit", "other"), "m", tasks("d"), "2")
        self.assertNotIn("evidence first", self.calls[1])

    def test_cli_integrate_never_scans(self):
        from cycle import main
        import sys
        import os

        source = run(self.root, "audit", SKILL, "m", tasks("a", "b"), "1")
        installed = self.root / "audit" / "SKILL.md"
        installed.parent.mkdir()
        installed.write_text("installed snapshot differs")
        mask = os.umask(0o077)
        try:
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "cycle.py",
                        "--root",
                        str(self.root),
                        "--skill",
                        str(installed),
                        "--integrate",
                        source.name,
                    ],
                ),
                patch("cycle.collect", side_effect=AssertionError),
                patch("stream.run", side_effect=AssertionError),
            ):
                main()
        finally:
            os.umask(mask)
        self.assertEqual(installed.read_text(), "installed snapshot differs")
        self.assertEqual(len(self.calls), 24)

    def test_reject_modified_baseline(self):
        source = run(self.root, "audit", SKILL, "m", tasks("a"), "1")
        next((source / "base").rglob("SKILL.md")).write_text("edited")
        with self.assertRaisesRegex(ValueError, "baseline"):
            integrate(self.root, "audit", source.name, "m", "1")
        self.assertEqual(len(self.calls), 8)
