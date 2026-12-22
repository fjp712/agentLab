import datetime
import io
import json
import tempfile
import unittest
from pathlib import Path

from history import sync, report, locate, challenge, save, verify
from history_signals import detect, verdict

DAY = datetime.date(2026, 5, 10)
ACTIVE = "a" * 36
TOKEN = "DO_NOT_STORE_THIS_VALUE"


def row(kind, **kwargs):
    return (
        json.dumps(dict(type="response_item", payload=dict(type=kind, **kwargs))) + "\n"
    ).encode()


def message(text, role="user"):
    return row("message", role=role, content=[dict(type="input_text", text=text)])


def call(i, cmd="cat " + TOKEN, exit_code=0, custom=False):
    kind = "custom_tool_call" if custom else "function_call"
    meta = (
        dict(name="exec", input="tools.exec_command({cmd:`" + cmd + "`})")
        if custom
        else dict(name="exec_command", arguments=json.dumps({"cmd": cmd}))
    )
    output = json.dumps(dict(exit_code=exit_code, output=TOKEN))
    return row(kind, call_id=str(i), **meta) + row(
        kind + "_output",
        call_id=str(i),
        output=[dict(type="input_text", text=output)] if custom else output,
    )


def signals(blob):
    return detect(io.BytesIO(blob))[1]


class Signals(unittest.TestCase):
    def test_role_and_scope(self):
        self.assertFalse(signals(message("不对")))
        first = message("开始", "assistant")
        for msg, topic in [
            ("还是没验证", "verification"),
            ("我说过用浏览器", "tool"),
            ("我指的是别的", "scope"),
        ]:
            finding = signals(first + message(msg))
            self.assertEqual(finding[0][:2], ["correction", topic])
        for txt in ["# AGENTS.md 我说过", "<system>怎么又", "正常请求"]:
            self.assertFalse(signals(first + message(txt)))

    def test_failure_vs_diagnosis(self):
        self.assertEqual(
            signals(call(1, exit_code=1) + call(2, exit_code=1))[0][0], "repeat_failure"
        )
        self.assertFalse(
            signals(call(1, exit_code=1) + message("更多") + call(2, exit_code=1))
        )
        self.assertEqual(
            signals(b"".join(call(i, "build " + str(i), 1) for i in range(3)))[0][0],
            "failure_cluster",
        )
        self.assertEqual(verdict('{"exit_code":0,"output":"Error: bad"}'), "ok")
        self.assertEqual(verdict("Script completed"), "unknown")
        self.assertEqual(
            verdict("Process exited with code 0\nOutput:\nError: example"), "ok"
        )

    def test_reads(self):
        self.assertEqual(signals(call(1) + call(2))[0][0], "same_observation")
        self.assertEqual(
            signals(call(1, custom=True) * 4), [["repeat_read", "read", 1, 8, 4]]
        )
        self.assertFalse(signals(call(1) + call(2, "make") + call(3)))
        self.assertFalse(
            signals(
                call(1)
                + call(2).replace(
                    b'output\\": \\"DO_NOT_STORE_THIS_VALUE',
                    b'output\\": \\"updated data',
                )
            )
        )

    def test_invalid(self):
        self.assertFalse(
            signals(
                b'{"type":"response_item"}\n'
                + b'{"type":"response_item"\n'
                + row(
                    "function_call_output", call_id="orphan", output="Error: " + TOKEN
                )
            )
        )


class Window(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.source = self.make(DAY, "b" * 36)

    def make(self, day, id):
        p = self.base / day.strftime("%Y/%m/%d") / f"rollout-{day}T01-01-01-{id}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(call(1, exit_code=1) + call(2, exit_code=1))
        return p

    def scan(self, old=None):
        return sync(self.base, 7, {ACTIVE}, old or {}, DAY)

    def test_boundaries(self):
        self.make(DAY, ACTIVE)
        self.make(DAY - datetime.timedelta(days=7), "c" * 36)
        self.make(DAY - datetime.timedelta(days=6), "d" * 36)
        self.source.with_name(self.source.name.replace("b" * 36, "e" * 36)).symlink_to(
            self.source
        )
        index, stats = self.scan()
        self.assertEqual(stats["scanned"], 2)
        self.assertEqual(report(index)["opportunities"][0]["episodes"], 2)
        self.assertRaises(ValueError, sync, self.base, 7, set(), {}, DAY)

    def test_trace_incremental_privacy(self):
        index, _ = self.scan()
        save(self.base, index)
        content = (self.base / "history.json").read_text()
        for private in [TOKEN, str(self.base), self.source.name, "cat ", "b" * 36]:
            self.assertNotIn(private, content)
        self.assertEqual(self.scan(index)[1]["unchanged"], 1)
        case = report(index)["cases"][0]
        self.assertEqual(locate(index, case, self.base, {ACTIVE}, DAY)["lines"], [1, 4])
        self.assertTrue(verify(index, case, self.base, {ACTIVE}, DAY)["reproduced"])
        self.assertFalse(challenge(case, "repeat")["matched"])
        self.assertTrue(challenge(case, "diagnose")["matched"])
        self.assertNotIn("expected", challenge(case))
        with self.source.open("ab") as f:
            f.write(message("你又漏了验收 " + TOKEN))
        self.assertRaises(ValueError, locate, index, case, self.base, {ACTIVE}, DAY)
        newer, stats = self.scan(index)
        self.assertEqual(stats["scanned"], 1)
        self.assertEqual(len(report(newer)["cases"]), 2)
        self.assertEqual(report(newer)["cases"][0]["id"], case["id"])
        self.source.unlink()
        self.assertEqual(self.scan(newer)[0]["files"], {})
