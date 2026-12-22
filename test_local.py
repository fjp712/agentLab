import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cycle import prepare
from local import collect, local_result, summarize


class LocalOnly(unittest.TestCase):
    def setUp(self):
        self.task = "检查订单列表中的导出功能是否正常 /tmp/example.py"
        self.item = dict(
            id="a",
            source="s",
            day="today",
            line=1,
            skills=[],
            tools={},
            revisions=[],
            request=self.task,
            answer="```print(123)```",
            feedback="",
            evidence=[],
        )
        self.result = dict(
            goal=self.task,
            action=self.item["answer"],
            criterion="token: example",
            pattern="Export / CSV",
            selected=[],
            relation="confirmed",
            feedback="ok",
        )

    def test_local_keeps_exact_content(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch("local.summarize", return_value=self.result),
            patch("local.chat") as model,
        ):
            root = Path(d).resolve()
            collect(
                [self.item], dict(model_name="mock"), root / "local/drafts/discovery", 1
            )
            index, _ = prepare(root, [self.item], "audit")
            summary = index["a"][0]["summary"]
            self.assertEqual(summary["goal"], self.task)
            self.assertEqual(summary["action"], self.item["answer"])
            self.assertEqual(summary["criterion"], "token: example")
            self.assertEqual(summary["feedback"], "未知")
            model.assert_not_called()
            self.assertFalse((root / "preview.json").exists())
            # Missing or unsafe export cannot fall back to the local draft.
            self.assertFalse(prepare(root, [self.item], "audit", external=True)[0])
            with patch("local.chat", side_effect=[{"goal": self.task}, self.result]):
                self.assertFalse(
                    prepare(root, [self.item], "audit", external=True, cfg={})[0]
                )
            self.assertEqual(json.loads((root / "preview.json").read_text()), [])
            self.assertIn(self.task, (root / "local/preview.json").read_text())
            with patch(
                "local.chat",
                side_effect=[
                    {"goal": "传输表格"},
                    dict(action="已处理", criterion="核对结果", pattern="数据交付"),
                ],
            ) as calls:
                out, _ = prepare(root, [self.item], "audit", external=True, cfg={})
                self.assertTrue(out, (root / "export-blocked.json").read_text())
                self.assertNotIn("print", calls.call_args_list[0].args[1])
                self.assertNotIn(self.task, out["a"][2])
            self.assertEqual(
                prepare(root, [self.item], "audit", external=True)[0]["a"][2],
                out["a"][2],
            )
            path = root / "exports/discovery/a.json"
            data = json.loads(path.read_text())
            data["summary"]["goal"] = self.task
            path.write_text(json.dumps(data))
            self.assertFalse(prepare(root, [self.item], "audit", external=True)[0])

    def test_local_prompt_preserves_source(self):
        with patch(
            "local.chat", side_effect=[dict(goal=self.task), dict(need=[])]
        ) as model:
            summarize(self.item, {})
            self.assertIn(self.task, model.call_args_list[0].args[1])
            self.assertIn(self.item["answer"], model.call_args_list[1].args[1])
        result = local_result(self.item, dict(goal=self.task))
        self.assertEqual(result["summary"]["goal"], self.task)
        self.assertEqual(result["summary"]["pattern"], "未知")

    def test_enrichment_error_preserves_existing_summary(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch("local.summarize", side_effect=[self.result, RuntimeError()]),
        ):
            root = Path(d).resolve()
            folder = root / "local/drafts/discovery"
            for evidence in (False, True):
                collect(
                    [self.item], dict(model_name="mock", evidence=evidence), folder, 1
                )
            index, _ = prepare(root, [self.item], "audit")
            self.assertEqual(index["a"][0]["summary"]["goal"], self.task)
            self.assertEqual(index["a"][0]["retry_error"], "RuntimeError")

    def test_cli_defaults_to_local_only(self):
        from cycle import main
        from contextlib import redirect_stdout
        from io import StringIO

        with (
            tempfile.TemporaryDirectory() as d,
            patch(
                "cycle.scan",
                return_value=[
                    dict(self.item, skills=["audit"], gaps=[], interrupted=False)
                ],
            ),
            patch("cycle.desktop", return_value={"model_name": "mock"}),
            patch("local.summarize", return_value=self.result),
            patch("cycle.cluster", side_effect=lambda cfg, p: [p]),
            patch("cycle.route") as route,
            redirect_stdout(StringIO()),
        ):
            root = Path(d).resolve()
            skill = root / "copy.md"
            skill.write_text(
                "---\nname: audit\ndescription: Check records\n---\nCheck /Users/example/private."
            )
            argv = [
                "cycle",
                "--root",
                str(root),
                "--target",
                "audit",
                "--exclude",
                "a",
                "--exclude",
                "b",
                "--skill",
                str(skill),
                "--desktop",
            ]
            with patch("sys.argv", argv):
                main()
            self.assertTrue((root / "local/review-preview.json").exists())
            self.assertFalse((root / "preview.json").exists())
            clean = root / "anonymous.md"
            clean.write_text(
                "---\nname: audit\ndescription: Check records\n---\nCheck result."
            )
            with (
                patch(
                    "sys.argv",
                    argv
                    + [
                        "--prepare-export",
                        "--export-skill",
                        str(clean),
                        "--model",
                        "mock",
                    ],
                ),
                patch(
                    "local.chat",
                    side_effect=[
                        {"goal": "传输表格"},
                        dict(action="已处理", criterion="核对结果", pattern="数据交付"),
                    ],
                ),
            ):
                main()
            preview = (root / "review-preview.json").read_text()
            self.assertIn("传输表格", preview)
            self.assertNotIn("example", preview)
            route.assert_not_called()
