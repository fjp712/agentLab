from pathlib import Path
import json
import unittest
import tempfile
import subprocess
from unittest.mock import patch
from datetime import date
from cases import reviewed, serial, split
from cycle import private, run
from history import scan, fingerprint
from local import cluster
from reconstruct import inspect_revision, git
from strata import desktop
from test_cycle import sample


class Pipeline(unittest.TestCase):
    def test_rollback(self):
        rows = [sample(i) for i in range(3)]
        locks = {}
        suite = split(rows, locks)
        self.assertTrue(suite["holdout"])
        self.assertEqual(split([rows[2]], locks)["holdout"], [rows[2]])
        self.assertFalse(
            split([rows[0], dict(rows[2], topic=rows[0]["topic"])], locks)["opt"]
        )

    def test_review(self):
        case = sample(0)
        review = dict(
            case=fingerprint(serial(case["input"])), line=8, rule="0", expected="ok"
        )
        self.assertTrue(reviewed(case, dict(line=8), review)["reviewed"])
        with self.assertRaises(ValueError):
            reviewed(sample(1), dict(line=8), review)
        with self.assertRaises(ValueError):
            reviewed(case, dict(line=9), review)

    def test_missing_evidence_and_reuse(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "replay.evaluate", return_value={"status": {"0": "unverified"}}
            ) as call,
        ):
            root = Path(tmp)
            row = dict(sample(0), expected=None, status="review")
            for _ in range(2):
                self.assertEqual(
                    run(root, [row], "skill", "m", "target")["outcome"],
                    "insufficient_evidence",
                )
            call.assert_called_once()
            index = json.loads(next(root.glob("*/issues.json")).read_text())
            self.assertEqual(len(index["pending"]), 1)
            self.assertFalse(index["issues"])

    def test_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            d = base / "2026/12/21"
            d.mkdir(parents=True)
            for c in "ab":
                (d / ("rollout-2026-12-21T13-00-00-" + c * 36 + ".jsonl")).write_text(
                    json.dumps(
                        dict(
                            type="response_item",
                            payload=dict(type="message", role="user", content="abc"),
                        )
                    )
                )
            self.assertEqual(
                len(list(scan(base, ["a" * 36], 2, date(2026, 12, 22)))), 1
            )
            self.assertFalse(list(scan(base, ["a" * 36], 1, date(2026, 12, 22))))
            with self.assertRaises(ValueError):
                list(scan(base, ["a" * 36], 8))

    def test_reconstruction(self):
        with tempfile.TemporaryDirectory() as name:
            repo = Path(name).resolve()
            subprocess.run(["git", "init", "-q", repo], check=True)
            for content in ("{}", "{"):
                (repo / "example.json").write_text(content)
                git(repo, "add", "example.json")
                git(
                    repo,
                    "-c",
                    "user.name=Example",
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "-m",
                    "test",
                )
            before = git(repo, "worktree", "list")
            report = inspect_revision(
                repo, dict(cwd=name, revisions=[(1, git(repo, "rev-parse", "HEAD"))])
            )
            self.assertEqual(
                [r["syntax"]["example.json"] for r in report["versions"]],
                ["ok", "failed"],
            )
            self.assertEqual(git(repo, "worktree", "list"), before)
            self.assertFalse(git(repo, "status", "--porcelain"))
            with self.assertRaises(ValueError):
                private(repo / "bad")

    def test_clusters(self):
        with patch("local.chat", return_value=dict(groups=[[1, 0]])):
            self.assertEqual(cluster({}, ["甲", "乙"]), [["乙", "甲"]])
        with patch("local.chat", return_value=dict(groups=[[0, 0]])):
            with self.assertRaises(ValueError):
                cluster({}, ["甲", "乙"])

    def test_desktop_only(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            profile = root / ".strata/data/native-instances/live.json"
            profile.parent.mkdir(parents=True)
            profile.write_text(
                json.dumps(
                    dict(
                        model_name="local",
                        host="127.0.0.1",
                        port=12345,
                        api_key="test-key",
                    )
                )
            )
            profile.chmod(0o600)
            with (
                patch("strata.Path.home", return_value=root),
                patch(
                    "strata.subprocess.check_output",
                    return_value=json.dumps(
                        dict(profile=dict(source_config=str(profile)))
                    ),
                ),
            ):
                cfg = desktop("app-1", root)
                self.assertEqual(cfg["port"], 12345)
                from local import chat

                with patch("local.http.client.HTTPConnection") as conn:
                    response = conn.return_value.getresponse.return_value
                    response.status = 200
                    response.read.return_value = (
                        b'{"choices":[{"message":{"content":"{}"}}]}'
                    )
                    chat(cfg, "private prompt")
                    audit = cfg["audit"].read_text()
                    self.assertNotIn("test-key", audit)
                    self.assertNotIn("private prompt", audit)
                profile.unlink()
                with self.assertRaises(SystemExit):
                    desktop("app-1", root)

    def test_linked_commit_only(self):
        from history import turns

        rows = [
            dict(type="message", role="user", content="完成任务"),
            dict(
                type="function_call_output",
                call_id="not-linked",
                output="[main deadbee] test",
            ),
            dict(type="custom_tool_call", call_id="commit", input="git commit"),
            dict(
                type="custom_tool_call_output",
                call_id="commit",
                output="Script running with cell ID b:3",
            ),
            dict(
                type="function_call",
                call_id="wait",
                name="wait",
                arguments='{"cell_id":"b:3"}',
            ),
            dict(
                type="function_call_output",
                call_id="wait",
                output="[main 123abcd] done",
            ),
        ]
        (item,) = turns(
            [json.dumps(dict(type="response_item", payload=r)) for r in rows],
            "src",
            "today",
        )
        self.assertEqual(item["revisions"], [(6, "123abcd")])

    def test_ambiguous_labels_cannot_score(self):
        rows = [sample(0), dict(sample(0), expected="ok", id="another")]
        with tempfile.TemporaryDirectory() as tmp, patch("cycle.experiment") as exp:
            run(Path(tmp), rows, "skill", "model", "asset")
            self.assertIsNone(exp.call_args.args[1]["diagnostic"][0]["expected"])

    def test_routing_payload(self):
        import jev
        from cases import state

        row = dict(
            summary=dict(
                goal="提供建议",
                action="提出措施",
                feedback="附加限制",
                criterion="符合约束",
                pattern="约束缺失",
            ),
            relation="extension",
            private="not-for-export",
        )
        item = dict(request="request", answer="actual", feedback="response")
        body = jev.payload(state(row, item))
        self.assertNotIn("not-for-export", json.dumps(body))
        self.assertNotIn("actual", body["state"])
        with self.assertRaises(ValueError):
            jev.parse(
                dict(
                    model="jev-test",
                    answers=dict(
                        route=dict(
                            type="choice",
                            choice="unknown",
                            probabilities={},
                            confidence=1,
                        )
                    ),
                )
            )

    def test_bad_output_and_no_regression(self):
        from replay import grade, compare

        self.assertEqual(
            grade(sample(0), dict(verdict="miss", evidence="编造")), "bad_evidence"
        )
        self.assertEqual(
            grade(
                sample(0),
                dict(
                    verdict="unknown",
                    evidence="已记录",
                    business="unknown",
                    rule="0",
                    basis="缺记录",
                    gap="检查结果",
                ),
            ),
            "abstain",
        )
        self.assertEqual(
            compare({"a": "miss", "b": "pass"}, {"a": "pass", "b": "miss"}), "reject"
        )
        self.assertEqual(compare({"a": "pass"}, {"a": "pass"}), "keep_baseline")
