import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cases import build, split, state, contract
from history import turns, scan
from local import screen
from replay import evaluate, compare, experiment
from reconstruct import checkout


def sample(n):
    return dict(
        id=str(n),
        source=str(n),
        input=dict(
            goal=["按期供水", "清点货品", "制定预算"][n],
            action="已记录",
            business_criterion="符合要求",
            role={"target": "audit"},
        ),
        pattern=["时效", "数量", "费用"][n],
        rules={"0": "核查证据"},
        review_rule="0",
        expected="miss",
        topic="test" + str(n),
        status="eligible",
    )


class Cycle(unittest.TestCase):
    def test_stream(self):
        lines = [
            dict(type="message", role="user", content="调整排班"),
            dict(type="custom_tool_call", input="cat /skills/new-skill/SKILL.md"),
            dict(
                type="message", role="assistant", phase="final_answer", content="完成"
            ),
            dict(type="message", role="user", content="不对，漏了周末"),
        ]
        stream = io.StringIO(
            "\n".join(
                json.dumps(dict(type="response_item", payload=row)) for row in lines
            )
        )
        first, second = turns(stream, "abc", "today")
        self.assertEqual(first["skills"], ["new-skill"])
        self.assertFalse(first["feedback"])
        self.assertEqual(first["next_message"], second["request"])
        self.assertEqual(first["next_line"], 4)
        with self.assertRaises(ValueError):
            list(scan(Path("."), []))

    def test_guard(self):
        item = dict(request="送一批货", answer="已发", feedback="不对，少了一箱")
        ans = dict(
            goal="运送货物",
            action="已发出",
            pattern="数量短缺",
            criterion="逐件核查",
            feedback="缺一件",
            relation="correction",
            quote="少了一箱",
        )
        row = dict(screen(item, ans), source="s", id="a")
        self.assertNotIn("少了一箱", state(row, item))
        role = contract(
            "audit", "---\nname: audit\ndescription: 核查证据\n---\n核实结果"
        )
        for label in ("correction", "confirmed", "extension", "uncertain"):
            self.assertIsNone(
                build(row, dict(item, line=1), dict(choice=label), role)["expected"]
            )
        self.assertFalse(screen(item, dict(ans, quote="虚假"))["anchored"])
        for text in ("secret", "/home/demo", "送一批货"):
            with self.assertRaises(ValueError):
                screen(item, dict(ans, goal=text))

    def test_partition(self):
        rows = [sample(i) for i in range(3)]
        self.assertTrue(all(split(rows).values()))
        self.assertEqual(sum(map(len, split(rows + rows).values())), 3)
        rows[1]["source"] = "0"
        rows[2]["pattern"] = rows[1]["pattern"]
        self.assertFalse(split(rows)["validation"])
        self.assertFalse(split([rows[0], dict(rows[0], expected="ok")])["opt"])

    def test_blind(self):
        def call(prompt, model):
            self.assertNotIn("expected", prompt)
            self.assertNotIn("时效", prompt)
            return dict(
                marker=prompt.splitlines()[-1],
                results={
                    "0": dict(
                        verdict="miss",
                        evidence="已记录",
                        business="unknown",
                        rule="0",
                        basis="没有执行核对",
                        gap="",
                    )
                },
            ), {}

        self.assertEqual(
            evaluate("skill", [sample(0)], "m", call)["status"]["0"], "pass"
        )
        self.assertEqual(
            evaluate("skill", [dict(sample(0), expected=None)], "m", call)["status"][
                "0"
            ],
            "unverified",
        )
        self.assertEqual(compare({"a": "pass"}, {"a": "miss"}), "reject")
        self.assertEqual(
            compare({"a": "pass"}, {"a": "execution_error"}), "inconclusive"
        )

    def test_cleanup(self):
        with patch("reconstruct.git") as git:
            with self.assertRaises(RuntimeError):
                with checkout(Path("/project"), "a" * 40) as tree:
                    raise RuntimeError()
            git.assert_called_with(
                Path("/project"), "worktree", "remove", "--force", tree
            )

    def test_harness(self):
        def score(skill, cases, model):
            if "经验补充" not in skill:
                status = "miss"
            else:
                status = "pass"
            return dict(
                status={c["id"]: status for c in cases},
                details={
                    c["id"]: dict(
                        generation=dict(
                            seconds=1, usage=dict(input_tokens=2, output_tokens=1)
                        )
                    )
                    for c in cases
                },
            )

        def propose(prompt, model):
            self.assertNotIn("清点货品", prompt)
            self.assertNotIn("制定预算", prompt)
            return dict(
                edits=[
                    dict(
                        op="replace",
                        match="Check task.",
                        text="经验补充 Check each result.",
                    )
                ],
                notes="compare",
                text="NO_ENTRY",
            ), {}

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("blind.batch", score),
            patch("optimize.answer", return_value=("observations", {})),
            patch("optimize.invoke", propose),
        ):
            folder = Path(tmp) / "run"
            report = experiment(
                folder,
                split(
                    [
                        dict(
                            sample(i),
                            prefix={"goal": sample(i)["input"]["goal"]},
                            expected={"facts": "checked"},
                        )
                        for i in range(3)
                    ]
                ),
                "---\nname: arbitrary\ndescription: Check evidence.\n---\nCheck task.\n",
                "mock",
            )
            self.assertEqual(report["outcome"], "review")
            self.assertEqual(
                json.loads((folder / "issues.json").read_text())["rejected"], 0
            )
