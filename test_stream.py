from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import json
from stream import run, frozen, GLOBAL
from conversations import serial, digest
from archive_reader import manifest

SKILL = "---\nname: audit\ndescription: Review work\n---\nReport.\n"


def samples(*names):
    tasks = {}
    for name in names:
        content = (
            serial(
                [
                    name,
                    None,
                    2,
                    dict(
                        type="response_item",
                        payload=dict(
                            type="message", role="user", content="private-" + name
                        ),
                    ),
                ]
            )
            + "\n"
        )
        tasks[digest(content)[:24]] = dict(
            content=content, root=name, threads=[name], events=1
        )
    return tasks


class Stream(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = []
        self.empty = False

        def fake(prompt, model, archive, trace):
            files = manifest(archive)
            assert (
                "private-" not in prompt
                and "previous-lesson" not in prompt
                and "Report." not in prompt
            )
            assert "source/INDEX.md" in files
            self.calls.append(files)
            trace.write_text(serial(dict(action="read", path="source/INDEX.md")) + "\n")
            return dict(
                answer="example",
                changes=[dict(old="Report.", new="Check sources. Report.")],
                notes="observed",
                text="NO_ENTRY"
                if self.empty
                else "<experience>cue: task\nlesson: previous-lesson\nevidence: cited\nconfidence: provisional</experience>",
            ), dict(
                usage=dict(input_tokens=123, cached_input_tokens=23, output_tokens=9)
            )

        mock = patch("stream.invoke", fake)
        self.addCleanup(mock.stop)
        mock.start()

    def test_agents_command(self):
        from cycle import main
        config = self.root / ".codex"
        config.mkdir()
        original = config / "AGENTS.md"
        original.write_text("Report.\n")
        output = self.root / "private"
        args = ["agentlab", "--agents", "--root", str(output), "--exclude", "skip"]
        with patch("sys.argv", args), patch("cycle.Path.home", return_value=self.root), patch(
            "cycle.collect", return_value=samples("one")
        ) as collect:
            main()
        self.assertIsNone(collect.call_args.args[2])
        self.assertEqual(collect.call_args.kwargs["days"], 7)
        self.assertEqual(original.read_text(), "Report.\n")
        self.assertEqual(len(list(output.glob("*/AGENTS.md"))), 1)

    def test_project_command(self):
        from cycle import main
        project = self.root / "repository"
        project.mkdir()
        original = project / "AGENTS.md"
        original.write_text("Report.\n")
        output = self.root / "private"
        args = ["agentlab", "--agents", str(original), "--root", str(output), "--exclude", "skip"]
        with patch("sys.argv", args), patch("cycle.collect", return_value=samples("one")) as collect:
            main()
        self.assertEqual(collect.call_args.kwargs["project"], project.resolve())
        self.assertEqual(original.read_text(), "Report.\n")
        candidate, = output.glob("*/AGENTS.md")
        self.assertEqual(candidate.read_text(), "Check sources. Report.\n")
        self.assertTrue(json.loads(candidate.with_name("report.json").read_text())["domain"].startswith("project-"))

    def test_global(self):
        folder = run(self.root, GLOBAL, "Report.\n", "m", samples("a", "b"), "1")
        self.assertEqual((folder / "AGENTS.md").read_text(), "Check sources. Report.\n")
        self.assertEqual((folder / "base/AGENTS.md").read_text(), "Report.\n")
        self.assertIn("candidate/AGENTS.md", (folder / "changes.diff").read_text())
        self.assertFalse(any(p.endswith("SKILL.md") for files in self.calls for p in files))
        self.assertEqual(len(self.calls), 8)

    def test_single(self):
        tasks = samples("a", "b", "c", "d", "e")
        folder = run(self.root, "audit", SKILL, "m", tasks, "1")
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(
            all(sum(p.endswith("events.jsonl") for p in f) == 5 for f in self.calls)
        )
        self.assertTrue(any("rollouts/base1.md" in f for f in self.calls))
        self.assertTrue(any(any(p.startswith("pool/") for p in f) for f in self.calls))
        self.assertIn("Check sources.", (folder / "SKILL.md").read_text())
        report = json.loads((folder / "report.json").read_text())
        self.assertFalse(report["fallback"])
        self.assertEqual(report["tokens"]["total"], 8 * 132)
        self.assertEqual(len(report["calls"]), 8)
        self.assertEqual(report["calls"]["base1"]["opened"], ["source/INDEX.md"])
        (folder / "SKILL.md").unlink()
        self.assertEqual(run(self.root, "audit", SKILL, "m", tasks, "1"), folder)
        self.assertIn("Check sources.", (folder / "SKILL.md").read_text())
        self.assertEqual(json.loads((folder / "report.json").read_text()), report)
        self.assertEqual(len(self.calls), 8)

    def test_no_entry(self):
        self.empty = True
        folder = run(self.root, "audit", SKILL, "m", samples("a"), "1")
        self.assertEqual(
            json.loads((folder / "report.json").read_text())["library_after"], []
        )
        self.assertFalse(list(self.root.rglob("EXPERIENCE.md")))

    def test_native_library_and_isolation(self):
        old = self.root / "memory" / digest("audit") / "entries.json"
        old.parent.mkdir(parents=True)
        old.write_text("never import")
        folder = run(self.root, "audit", SKILL, "m", samples("a"), "1")
        self.assertFalse((folder / "prior.json").exists())
        self.assertEqual(old.read_text(), "never import")
        self.assertFalse(any("library/INDEX.md" in f for f in self.calls))
        report = json.loads((folder / "report.json").read_text())
        self.assertEqual(report["library_before"], [])
        self.assertEqual(report["library_after"], [report["task"]])
        self.assertTrue((self.root / "native-library/audit/INDEX.md").exists())
        self.calls.clear()
        run(self.root, "audit", SKILL, "m", samples("b"), "1")
        self.assertIn("library/INDEX.md", self.calls[1])
        self.assertTrue(any(p.endswith("EXPERIENCE.md") for p in self.calls[1]))
        self.assertNotIn("library/INDEX.md", self.calls[0])
        self.calls.clear()
        run(self.root, "other", SKILL.replace("audit", "other"), "m", samples("b"), "1")
        self.assertFalse(any("library/INDEX.md" in f for f in self.calls))

    def test_frozen(self):
        folder = self.root / ("a" * 64)
        asset = folder / "base/.agents/skills/audit/SKILL.md"
        asset.parent.mkdir(parents=True)
        asset.write_text(SKILL)
        tasks = samples("a", "b")
        for k, t in tasks.items():
            p = folder / "sources" / k / "events.jsonl"
            p.parent.mkdir(parents=True)
            p.write_text(t["content"])
        (folder / "report.json").write_text(
            serial(
                dict(
                    base=digest(SKILL),
                    domain="audit",
                    failed=0,
                    n_tasks=2,
                    tasks=[dict(task=k) for k in tasks],
                )
            )
        )
        self.assertEqual(
            frozen(self.root, folder.name, "audit", {"other"}), (SKILL, tasks)
        )
        with self.assertRaises(ValueError):
            frozen(self.root, folder.name, "audit", {"b"})
        p.write_text("changed")
        with self.assertRaises(ValueError):
            frozen(self.root, folder.name, "audit", {"other"})
