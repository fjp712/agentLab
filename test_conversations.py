from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from datetime import date
import json
import io
from archive_reader import serve
from conversations import collect, serial, digest
from rollback import rollback


class Archive(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root / "sessions"
        self.day = date(2026, 12, 22)

    def file(self, key, events, parent=None, day=22, archive=False, source="vscode"):
        d = self.root / "archived_sessions" if archive else self.base / f"2026/12/{day}"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"rollout-2026-12-{day}T12-01-00-{key * 36}.jsonl"
        meta = dict(
            type="session_meta",
            payload=dict(
                id=key * 36,
                parent_thread_id=parent * 36 if parent else None,
                source=source,
            ),
        )
        p.write_text(
            "\n".join(
                map(
                    serial,
                    [meta] + [dict(type="response_item", payload=e) for e in events],
                )
            )
        )
        return p

    def tasks(self):
        return list(collect(self.base, {"c" * 36}, "audit", self.day))

    def test_global_without_skill_mentions(self):
        msg = dict(type="message", role="user", content="unrelated")
        self.file("a", [msg])
        self.file("b", [msg], archive=True)
        self.file("c", [msg])
        self.file("d", [msg], parent="c")
        self.file("e", [msg], day=15)
        self.file("f", [msg], source={"subagent": {"other": "guardian"}})
        tasks = dict(collect(self.base, {"c" * 36}, None, self.day))
        self.assertEqual({t["root"] for t in tasks.values()}, {"a" * 36, "b" * 36})

    def test_project_scope(self):
        project = self.root / "repo"
        for key, cwd in [("a", project), ("b", project / "app"), ("d", self.root / "repo2"),
                         ("e", project / ".." / "other"), ("f", None)]:
            path = self.file(key, [dict(type="message", role="user", content="request")])
            meta, rest = path.read_text().split("\n", 1)
            data = json.loads(meta)
            if cwd:
                data["payload"]["cwd"] = str(cwd)
            path.write_text(serial(data) + "\n" + rest)
        tasks = dict(collect(self.base, {"skip"}, None, self.day, project=project))
        self.assertEqual({t["root"] for t in tasks.values()}, {"a" * 36, "b" * 36})

    def test_family(self):
        msg = dict(type="message", role="user", content="Same")
        self.file(
            "a",
            [msg, msg, dict(type="function_call_output", output="raw code; {}")],
            day=16,
        )
        self.file(
            "b",
            [dict(type="custom_tool_call", input="read /skills/audit/SKILL.md")],
            parent="a",
            archive=True,
        )
        self.file("d", [dict(type="agent_message", content="audit")], parent="a")
        tasks = self.tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0][1]["events"], 5)
        self.assertEqual(tasks[0][1]["content"].count("Same"), 2)
        self.assertIn("raw code; {}", tasks[0][1]["content"])

    def test_thirty_day_window(self):
        msg = dict(type="message", role="user", content="audit")
        self.file("a", [msg], day=15)
        self.file("b", [msg], day=16, archive=True)
        self.file("d", [msg], day=22)
        def scan(days):
            return [t["root"] for _, t in collect(
                self.base, {"c" * 36}, "audit", date(2027, 1, 14), days=days
            )]
        self.assertEqual(scan(30), ["b" * 36, "d" * 36])
        self.assertEqual(scan(7), [])
        with self.assertRaises(ValueError):
            scan(0)

    def test_exclusions(self):
        msg = dict(type="message", role="user", content="audit")
        self.file("a", [msg], day=15)
        self.file("b", [msg], parent="c")
        self.file("c", [msg])
        self.file("d", [msg], parent="b")
        self.file("e", [msg], source=dict(subagent=dict(other="guardian")))
        self.file("f", [dict(msg, content="# AGENTS.md audit")])
        self.assertFalse(self.tasks())

    def test_separate_same_requests(self):
        for k in "ab":
            self.file(k, [dict(type="message", role="user", content="audit")])
        self.assertEqual(len(self.tasks()), 2)

    def test_reader(self):
        data = self.root / "archive"
        data.write_text("one\ntwo data:image/png;base64,YQ==\n" + "x" * 20000)
        bundle = self.root / "files.json"
        bundle.write_text(serial({"demo": str(data)}))
        calls = [
            ("read", dict(start=2)),
            ("image", dict(number=1)),
            ("find", dict(text="one")),
            ("read", dict(start=3, offset=16000)),
            ("read", dict(start=0)),
            ("shell", dict(command="no")),
        ]
        requests = "\n".join(
            serial(
                dict(
                    id=i,
                    method="tools/call",
                    params=dict(name=k, arguments=dict(path="demo", count=1, **v)),
                )
            )
            for i, (k, v) in enumerate(calls)
        )
        with (
            patch("sys.stdin", io.StringIO(requests)),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            serve(bundle, self.root / "trace")
            responses = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertIn("[image 1]", responses[0]["result"]["content"][0]["text"])
        self.assertEqual(responses[1]["result"]["content"][0]["data"], "YQ==")
        self.assertEqual(responses[2]["result"]["content"][0]["text"], "[1]")
        self.assertIn("x" * 4000, responses[3]["result"]["content"][0]["text"])
        self.assertTrue(all("error" in r for r in responses[-2:]))

    def test_rollback(self):
        path = self.root / "SKILL.md"
        path.write_text("other")
        for filename in ("original.local.md", "backup.md"):
            (self.root / filename).write_text("original")
        (self.root / "candidate.local.md").write_text("new")
        (self.root / "report.json").write_text(
            serial(
                dict(
                    path=str(path),
                    decision="supported",
                    base=digest("original"),
                    candidate=digest("new"),
                )
            )
        )
        with self.assertRaises(ValueError):
            rollback(path, self.root)
        path.write_text("new")
        self.assertEqual(rollback(path, self.root), "rolled_back")
        self.assertEqual(path.read_text(), "original")

    def test_duplicate_archive_is_one_thread(self):
        msg = dict(type="message", role="user", content="use $audit")
        self.file("a", [msg])
        self.file("a", [msg], archive=True)
        self.file("b", [dict(msg, content="audit-followup")])
        self.assertEqual(len(self.tasks()), 1)

    def test_tool_isolation(self):
        from runner import invoke, CallError
        from subprocess import CompletedProcess

        with patch(
            "runner.subprocess.run",
            return_value=CompletedProcess(
                [],
                0,
                stdout=serial(dict(item=dict(type="mcp_tool_call", server="business"))),
            ),
        ) as call:
            with self.assertRaisesRegex(CallError, "tool_use"):
                invoke(
                    "fake", "fake", archive={"source": self.root}, trace=self.root / "b"
                )
            args = call.call_args.args[0]
            self.assertIn("--ignore-user-config", args)
            self.assertIn("read-only", args)
            self.assertIn("shell_tool", args)
            self.assertIn("unified_exec", args)
            self.assertIn('web_search="disabled"', args)
            self.assertIn("multi_agent", args)

    def test_workspace_allowlist(self):
        from archive_reader import manifest

        source = self.root / "allowed"
        source.mkdir()
        secret = self.root / "outside"
        secret.write_text("not mounted")
        (source / "escape").symlink_to(secret)
        (source / "INDEX.md").write_text("safe")
        bundle = self.root / "manifest"
        files = manifest({"library": source})
        self.assertEqual(list(files), ["library/INDEX.md"])
        bundle.write_text(serial(files))
        paths = [
            "context/library/INDEX.md",
            "library/escape",
            "../outside",
            str(secret),
        ]
        calls = "\n".join(
            serial(
                dict(
                    id=i,
                    method="tools/call",
                    params=dict(name="read", arguments=dict(path=p)),
                )
            )
            for i, p in enumerate(paths)
        )
        with (
            patch("sys.stdin", io.StringIO(calls)),
            patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            serve(bundle, self.root / "trace")
            results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIn("safe", results[0]["result"]["content"][0]["text"])
        self.assertTrue(all("error" in row for row in results[1:]))
        self.assertEqual(
            json.loads((self.root / "trace").read_text())["path"], "library/INDEX.md"
        )
