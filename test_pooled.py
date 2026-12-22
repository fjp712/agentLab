from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from isolation import compare, variant
from outbound import project
from pooled import pairs, aggregate
from replay import write
from test_weekly import SKILL, ROWS, item
from weekly import contexts


class Pool(TestCase):
    def test_frozen_inputs(self):
        visible = project(SKILL) + "\n"
        _, changed = variant(SKILL, [dict(op="append", text="Check delivery.")])
        training = contexts([item(1), item(2)], "audit")[0]
        requests = [t["prefix"] for t in training]
        paths = []

        def fake(prompt, model):
            if "一组独立历史任务" in prompt:
                return {"answers": {"0": "a", "1": "b"}}, {}
            return {"text": "<edits>\n" + ROWS + "\n</edits>\nNO_ENTRY"}, {}

        with (
            TemporaryDirectory() as tmp,
            patch("optimize.invoke", side_effect=fake) as call,
        ):
            for n in (1, 2, 3):
                root = Path(tmp) / str(n)
                rows = compare(root / "run", visible, changed, "mock", training, n)
                paths.append(root / "result.json")
                write(paths[-1], dict(rows=rows, run="run"))
            data = pairs(paths, "audit", visible, changed, requests)
            call.reset_mock()
            self.assertEqual(
                aggregate(
                    Path(tmp) / "summary", visible, changed, "mock", training, data
                ).strip(),
                ROWS,
            )
            call.assert_called_once()
            prompt = call.call_args.args[0]
            self.assertIn("independent_rollouts", prompt)
            self.assertNotIn("mock-value", prompt)
            with self.assertRaises(ValueError):
                pairs(paths, "audit", visible, changed, requests[::-1])
            with self.assertRaises(ValueError):
                pairs(paths[:-1], "audit", visible, changed)
            write(paths[-1].parent / "run/executions/base1/answer.txt", ["incorrect"])
            with self.assertRaises(ValueError):
                pairs(paths, "audit", visible, changed)
