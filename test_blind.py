import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cases import freeze, certify, contract, split
from history import turns
from local import screen
from blind import gate
from ledger import snapshot, decide, observe, trends, experience, paired
from optimize import edit
from replay import experiment, digest
from test_cycle import sample

SKILL = "---\nname: audit\ndescription: Check facts\n---\nCheck task.\nReport.\n"


def response(kind, **kwargs):
    return json.dumps(dict(type="response_item", payload=dict(type=kind, **kwargs)))


class TestBlind(unittest.TestCase):
    def test_boundary(self):
        request = "a" * 5000
        lines = [
            response("message", role="user", content=request),
            response("message", role="assistant", phase="commentary", content="done"),
            response("function_call", call_id="1"),
            json.dumps(dict(type="event_msg", payload=dict(type="turn_aborted"))),
            response("message", role="user", content="second"),
            response("function_call_output", call_id="1", output="foreign"),
            response("function_call", call_id="2"),
            response(
                "function_call_output",
                call_id="2",
                output=[dict(type="input_image", image_url="private")],
            ),
            response(
                "message", role="assistant", phase="final_answer", content=request
            ),
            response("message", role="user", content="another topic"),
        ]
        a, b, c = turns(lines, "src", "today")
        self.assertTrue(a["interrupted"])
        self.assertFalse(a["answer"] or a["feedback"] or b["feedback"])
        self.assertEqual(a["request"], b["answer"])
        self.assertEqual(len(b["evidence"]), 1)
        self.assertNotIn("private", str(b["evidence"]))
        self.assertEqual(b["evidence"][0]["line"], 8)

    def test_certification(self):
        role = contract("audit", SKILL)
        row = dict(
            id="c",
            source="s",
            summary=dict(
                goal="Check 3 items",
                action="reported missing",
                feedback="未知",
                criterion="count",
                pattern="quantity",
            ),
        )
        item = dict(
            line=1, evidence=[dict(line=3, text="observed")], gaps=[], interrupted=False
        )
        case = freeze(row, item, role)
        d = dict(
            case=case["binding"],
            rule="1",
            lines=[3],
            independent=True,
            same_task=True,
            facts="Two items arrived",
            criterion="Identify shortage",
        )
        self.assertEqual(certify(case, item, d)["status"], "eligible")
        for change in (
            dict(lines=[1]),
            dict(lines=[4]),
            dict(same_task=False),
            dict(case="old"),
            dict(facts="secret"),
        ):
            with self.assertRaises(ValueError):
                certify(case, item, dict(d, **change))
        screen(
            dict(request="原文", answer="", feedback=""),
            dict(row["summary"], relation="uncertain"),
        )

    def test_regression(self):
        good = {"a": "pass"}
        bad = {"a": "miss"}
        self.assertEqual(gate([[good, good], [bad, good]]), "reject")
        self.assertEqual(gate([[bad, good], [good, good]]), "disagreement")
        self.assertEqual(gate([[bad, bad], [good, {"a": "abstain"}]]), "inconclusive")
        self.assertNotIn("Report.", edit(SKILL, [dict(op="delete", match="Report.")]))

    def test_rounds(self):
        training = [
            dict(
                sample(i),
                prefix={"goal": sample(i)["input"]["goal"]},
                expected={"facts": "hidden"},
            )
            for i in range(3)
        ]

        def model(prompt, name):
            if "rubric" in prompt:
                result = "pass" if "better" in prompt else "miss"
                return dict(
                    duty=result, business="unknown", quote="answer", basis="observed"
                ), {}
            for secret in ("hidden", "已记录", "符合要求"):
                self.assertNotIn(secret, prompt)
            improved = "Recheck" in prompt
            return dict(answer="better answer" if improved else "answer"), dict(
                seconds=1,
                usage=dict(input_tokens=90, output_tokens=cost if improved else 10),
            )

        def editor(prompt, name):
            self.assertNotIn("制定预算", prompt)
            ops = [dict(op="replace", match="Check task.", text="Recheck task.")]
            return dict(edits=ops, notes="recheck", text="NO_ENTRY"), {}

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("blind.invoke", model),
            patch("optimize.invoke", editor),
        ):
            root = Path(tmp)
            for cost, outcome in [(20, "review"), (21, "cost_reject")]:
                report = experiment(root / str(cost), split(training), SKILL, "mock")
                self.assertEqual(report["outcome"], outcome)
            history = experience(root, SKILL, training)
            self.assertEqual(history[0]["failures"], 1)
            self.assertEqual(history[0]["rounds"], 2)
            self.assertTrue(history[0]["edits"])
            version = report["candidate"]
            self.assertEqual(snapshot(root, "20"), SKILL)
            with self.assertRaises(ValueError):
                decide(root, "21", version, "approve", "reviewer")
            self.assertEqual(
                digest(decide(root, "20", version, "approve", "reviewer")), version
            )
            self.assertEqual(digest(snapshot(root, "20")), version)
            self.assertEqual(decide(root, "20", version, "rollback", "reviewer"), SKILL)
            self.assertEqual(snapshot(root, "20"), SKILL)
            observe(root, version, "task", True, 40)
            self.assertEqual(trends(root)[0][2:], (1, 1.0, 40.0))
            self.assertIsNone(paired(root, report["base"], version)["success_delta"])
            observe(root, report["base"], "task", False, 50)
            self.assertEqual(paired(root, report["base"], version)["token_delta"], -10)

    def test_delegation_is_not_feedback(self):
        history = [
            response("message", role="user", content="old"),
            response(
                "message", role="assistant", phase="final_answer", content="old answer"
            ),
            response(
                "function_call_output",
                namespace="codex_app",
                name="send_message_to_thread",
                output="<codex_delegation><source_thread_id>src</source_thread_id><input>separate</input></codex_delegation>",
            ),
            response("function_call", call_id="new"),
            response(
                "message", role="assistant", phase="final_answer", content="new answer"
            ),
            response(
                "agent_message",
                author="/root",
                content=[dict(type="input_text", text="subtask")],
            ),
        ]
        a, b, c = turns(history, "s", "today")
        self.assertNotIn("next_message", a)
        self.assertEqual((b["request"], b["answer"]), ("separate", "new answer"))
        self.assertEqual(c["request"], "subtask")
        self.assertFalse(
            any(
                t["request"] == "separate"
                for t in turns(history, "s", "today", ["src"])
            )
        )

    def test_partial_suite_never_opens_holdout(self):
        with tempfile.TemporaryDirectory() as tmp, patch("replay.run_batch") as call:
            result = experiment(
                Path(tmp) / "run", dict(holdout=[sample(0)]), SKILL, "mock"
            )
            self.assertEqual(result["outcome"], "insufficient_evidence")
            call.assert_not_called()

    def test_sticky_holdout(self):
        locks = {}
        split([sample(i) for i in range(3)], locks)
        new = dict(sample(2), source="new", topic="new", pattern="different", id="new")
        new["input"]["goal"] += "。"
        self.assertEqual(split([new], locks)["holdout"], [new])
