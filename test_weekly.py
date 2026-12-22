from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from weekly import contexts, supported, weekly, install

SKILL = (
    "---\nname: audit\ndescription: Check facts\n---\nCheck task.\n密码 mock-value\n"
)
ROWS = "component: SKILL.md\ncandidates: c1\nchange: clarified\nobserved: checked second case\nverdict: helped"


def item(i):
    return dict(
        id=str(i),
        source=str(i),
        line=i,
        day="today",
        request=f"Inspect {i}",
        answer="historical evidence",
        interrupted=False,
        skills=["audit"],
        tools={},
        evidence=[],
        gaps=[],
        progress=[],
    )


class Weekly(TestCase):
    def test_joint(self):
        rows = [item(i) for i in range(15)] + [
            dict(item(22), answer="", interrupted=True),
            dict(item(23), skills=[]),
        ]
        tasks, sources = contexts(rows, "audit")
        self.assertEqual(len(sources), 16)
        self.assertEqual(len(tasks), 15)
        self.assertIn("interrupted", str(tasks[0]["history"]))

    def test_support(self):
        self.assertTrue(supported("c1", ROWS, "audit"))
        for text in (
            "",
            ROWS.replace("c1", "inv1"),
            ROWS.replace("SKILL.md", ".agents/skills/unrelated/SKILL.md"),
            ROWS.replace("helped", "confounded"),
            ROWS + "\n" + ROWS.replace("helped", "hurt"),
        ):
            self.assertFalse(supported("c1", text, "audit"))

    def test_full(self):
        calls = []

        def model(prompt, model):
            calls.append(prompt)
            self.assertNotIn("mock-value", prompt)
            if "一组独立历史任务" in prompt:
                self.assertNotIn("historical evidence", prompt)
                return {"answers": {"0": "first", "1": "second"}}, {}
            return dict(
                notes="check",
                edits=[dict(op="append", text="Record the result.")],
                text="<edits>\n" + ROWS + "\n</edits>\nNO_ENTRY",
            ), {}

        with TemporaryDirectory() as d, patch("optimize.invoke", model):
            root = Path(d)
            path = root / "audit/SKILL.md"
            path.parent.mkdir()
            path.write_text(SKILL)
            self.assertEqual(
                weekly(root, path, "mock", [item(1), item(2)]), "installed"
            )
            self.assertEqual(len(calls), 8)
            self.assertIn("mock-value", path.read_text())
            self.assertIn("Record the result.", path.read_text())
            folder = next(root.glob("*/report.json")).parent
            self.assertEqual((folder / "backup.md").read_text(), SKILL)
            updated = path.read_bytes()
            path.write_text("independent edit")
            with self.assertRaises(ValueError):
                install(path, folder, rollback=True)
            self.assertEqual(path.read_text(), "independent edit")
            path.write_bytes(updated)
            self.assertEqual(install(path, folder, rollback=True), "rolled_back")
            self.assertEqual(path.read_text(), SKILL)

    def test_unfavorable_candidate_is_never_published(self):
        def model(prompt, model):
            return dict(
                notes="try",
                edits=[dict(op="append", text="Additional check.")],
                text="<edits>\n"
                + ROWS.replace("helped", "no observed effect")
                + "\n</edits>\nNO_ENTRY",
            ), {}

        with (
            TemporaryDirectory() as d,
            patch("optimize.invoke", model),
            patch("optimize.answer", return_value=("same", {})),
        ):
            root = Path(d)
            path = root / "audit/SKILL.md"
            path.parent.mkdir()
            path.write_text(SKILL)
            self.assertEqual(weekly(root, path, "mock", [item(1)]), "keep_baseline")
            self.assertEqual(path.read_text(), SKILL)
            self.assertFalse(list(root.glob("*/backup.md")))

    def test_mentions_and_copies(self):
        mention = dict(item(7), skills=[], request="Use $audit now")
        rows = [
            mention,
            dict(mention, id="copy"),
            dict(item(1), skills=[], request="Use audit-later"),
        ]
        tasks, sources = contexts(rows, "audit")
        self.assertEqual(len(tasks), 1)
        self.assertEqual(len(sources), 2)
        self.assertEqual(len(tasks[0]["history"]["observations"]), 1)

    def test_archive_and_active_dedup(self):
        from datetime import date
        from history import sessions

        with TemporaryDirectory() as d:
            parent = Path(d).resolve()
            active = parent / "sessions/2026/12/22"
            archive = parent / "archived_sessions"
            active.mkdir(parents=True)
            archive.mkdir()
            for folder, letter in [
                (active, "a"),
                (archive, "a"),
                (archive, "b"),
                (archive, "c"),
            ]:
                (
                    folder / ("rollout-2026-12-22T12-00-00-" + letter * 36 + ".jsonl")
                ).touch()
            (archive / ("rollout-2026-12-14T12-00-00-" + "d" * 36 + ".jsonl")).touch()
            found = list(sessions(parent / "sessions", date(2026, 12, 22), ["c" * 36]))
            self.assertEqual(len(found), 2)
            self.assertEqual(found[0][1].parent, active)
