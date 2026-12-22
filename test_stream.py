from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from stream import run
from conversations import serial
import json

SKILL = "---\nname: audit\ndescription: Review work\n---\nReport.\n"


class Stream(TestCase):
    def test_native(self):
        calls = []

        def fake(prompt, model, **options):
            calls.append(prompt)
            return dict(
                answer="done",
                changes=[dict(old="Report.", new="Check sources. Report.")],
                notes="observed",
                text="<experience>cue: task\nlesson: keep evidence\nevidence: source cited\nconfidence: provisional</experience>",
            ), {}

        with TemporaryDirectory() as tmp, patch("stream.invoke", fake):
            tasks = {
                k: dict(
                    content=serial(
                        [
                            k,
                            None,
                            2,
                            dict(
                                type="response_item",
                                payload=dict(role="user", content="audit"),
                            ),
                        ]
                    ),
                    threads=[k],
                    root=k,
                )
                for k in ("first", "second")
            }
            folder = run(Path(tmp), "audit", SKILL, "fake", tasks, "1")
            report = json.loads((folder / "report.json").read_text())
            self.assertEqual(report["done"], 2)
            self.assertEqual(len(calls), 16)
            self.assertIn("keep evidence", calls[9])
            self.assertIn(SKILL.splitlines()[-1], calls[8])
            self.assertEqual(
                (folder / "base/.agents/skills/audit/SKILL.md").read_text(), SKILL
            )
            self.assertNotIn("Check sources.", calls[8])
            self.assertEqual(report["tasks"][1]["library_entries_before"], {"seq": 1})
            self.assertEqual(run(Path(tmp), "audit", SKILL, "fake", tasks, "1"), folder)
            self.assertEqual(len(calls), 16)
            self.assertEqual(
                json.loads((folder / "report.json").read_text())["tasks"][0]["status"],
                "skipped",
            )

    def test_no_entry(self):
        with (
            TemporaryDirectory() as tmp,
            patch(
                "stream.invoke",
                return_value=(
                    dict(
                        answer="unchanged",
                        changes=[],
                        notes="no reason",
                        text="NO_ENTRY",
                    ),
                    {},
                ),
            ),
        ):
            tasks = {
                "one": dict(
                    content=serial(
                        [
                            "one",
                            None,
                            2,
                            dict(
                                type="response_item",
                                payload=dict(role="user", content="audit"),
                            ),
                        ]
                    ),
                    threads=["one"],
                    root="one",
                )
            }
            folder = run(Path(tmp), "audit", SKILL, "fake", tasks, "1")
            self.assertFalse(list((folder / "library").rglob("EXPERIENCE.md")))
            self.assertEqual(
                next((folder / "runs").glob("**/harnesses/c1/**/SKILL.md")).read_text(),
                SKILL,
            )

    def test_no_tasks(self):
        with TemporaryDirectory() as tmp, patch("stream.invoke") as model:
            with self.assertRaises(ValueError):
                run(Path(tmp), "audit", SKILL, "fake", {}, "1")
            model.assert_not_called()
