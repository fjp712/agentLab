import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import reconstruct as r
import replay


class ReconstructTests(unittest.TestCase):
    def test_criterion(self):
        for minus in "-−－":
            self.assertEqual(r.assess("-0.001", f"↓ {minus}0.00%")[0], "mismatch")
        self.assertEqual(r.assess("-1", "1% ↓")[0], "ok")
        for text in ("↑ 1%", None, "↓ secret", "1%", "↓ 123456789%"):
            self.assertEqual(r.assess("-1", text), ("unverified", None))
        self.assertEqual(r.assess("null", "-"), ("control", None))

    def test_inputs_are_data(self):
        self.assertEqual(
            r.samples("[-2, null, undefined, NaN, Infinity]"),
            ["-2", "null", "undefined", "NaN", "Infinity"],
        )
        for text in ("[-1, func()]", "[-1] [-2]", "[-12345678]", "[0,null]"):
            with self.assertRaises(ValueError):
                r.samples(text)

    def test_cleanup_after_failure(self):
        with patch.object(r, "git") as git:
            with self.assertRaises(RuntimeError):
                with r.checkout(Path("/example"), "a" * 40) as tree:
                    raise RuntimeError()
            git.assert_called_with(
                Path("/example"), "worktree", "remove", "--force", tree
            )

    def test_linkage(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            path = repo / "session"
            items = [
                dict(type="message", role="user", content="下降有箭头，不需要显示负号"),
                dict(
                    type="custom_tool_call", input="renderToString Widget.vue [-2, 0]"
                ),
                dict(
                    type="custom_tool_call",
                    input="git commit Widget.vue",
                    call_id="run",
                ),
                dict(
                    type="custom_tool_call_output",
                    output="Script running with cell ID x",
                    call_id="run",
                ),
                dict(
                    type="function_call",
                    name="wait",
                    arguments='{"cell_id":"x"}',
                    call_id="wait",
                ),
                dict(
                    type="function_call_output",
                    output="[main abcdef123] fix",
                    call_id="wait",
                ),
            ]

            def save():
                events = [dict(type="session_meta", payload=dict(cwd=str(repo)))] + [
                    dict(type="response_item", payload=p) for p in items
                ]
                path.write_text("\n".join(map(json.dumps, events)))

            save()
            self.assertEqual(r.trace(path, dict(line=2), repo)[0], "abcdef123")
            items[4]["arguments"] = '{"cell_id":"other"}'
            save()
            with self.assertRaises(ValueError):
                r.trace(path, dict(line=2), repo)

    def test_private_grading(self):
        expected, data = r.assess("-2", "↓ -2%")
        catalog = {"row": dict(input=data, expected=expected, private="local-only")}

        def call(prompt, model):
            self.assertNotIn("local-only", prompt)
            self.assertNotIn("expected", prompt)
            return dict(
                marker=prompt.split()[-1],
                results=dict(row=dict(verdict="mismatch", evidence=data["detail"])),
            ), {}

        result = replay.evaluate("skill", ["row"], "test", call, observed=catalog)
        self.assertEqual(result["status"], {"row": "pass"})
