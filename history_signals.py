"""Reduce a Codex rollout to bounded behavioral features. No content leaves this module."""

import hashlib
import json
import re
from collections import Counter

CORRECTION = re.compile(
    r"我(?:之前|已经|刚才|早就)?(?:已经)?(?:说过|强调过|提醒过)|怎么又|为什么又|"
    r"(?:还是|仍然)(?:没|不对|有问题|报错)|你(?:又|漏了|漏掉|理解错|弄错|搞错|搞反|没有按)|"
    r"我(?:说的|要的|指的|的意思)(?:是|不是)|^(?:不对|错了|不是这个|别再|不要再|重新检查)|"
    r"\b(?:I already (?:said|asked)|you missed|still (?:wrong|broken)|that's not what)\b",
    re.I,
)
SKILL = re.compile(r"验收|验证|回归|漏检|verify-implementation|\bskill\b|技能", re.I)
TOOL = re.compile(r"浏览器|工具|devtools|\bmcp\b|命令行|chrome|git 命令", re.I)
START = re.compile(
    r"^(?:# AGENTS|# Context from|<|\[?system\b|You are |This session |The following |You have |# Instructions)",
    re.I,
)
READ = re.compile(
    r"^(?:cat|head|tail|ls|rg|grep|wc|pwd|find|git (?:status|log|diff|show))\b"
)
FAILED = re.compile(
    r"^(?:Process exited with code [1-9]\d*\b|Error:|TimeoutError:|command failed:|failed to call tool\b)",
    re.I,
)


def text_parts(content):
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list):
        return []
    return [
        p["text"]
        for p in content
        if isinstance(p, dict)
        and p.get("type") in {"input_text", "output_text", "text"}
        and isinstance(p.get("text"), str)
    ]


def verdict(output):
    """Prefer structured result envelopes and skip explicit stdout sections."""
    states = set()
    for part in text_parts(output):
        for position, line in enumerate(part.strip().splitlines()[:6]):
            value = line.strip()
            if value == "Output:":
                break
            if position == 0 and FAILED.match(value):
                states.add("failed")
            if value.startswith("{"):
                try:
                    data = json.loads(value)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(data, dict):
                    continue
                if type(data.get("exit_code")) is int:
                    states.add("ok" if data["exit_code"] == 0 else "failed")
                if type(data.get("isError")) is bool:
                    states.add("failed" if data["isError"] else "ok")
            if value.startswith("Process exited with code 0"):
                states.add("ok")
    if "failed" in states:
        return "failed"
    return "ok" if "ok" in states else "unknown"


def operation(p):
    raw = p.get("arguments", p.get("input", ""))
    if not isinstance(raw, str):
        raw = json.dumps(raw, sort_keys=True)
    name = str(p.get("name", ""))
    if name == "exec":
        calls = re.findall(r"\btools\.([a-zA-Z0-9_]+)\s*\(", raw)
        if len(calls) == 1:
            name = calls[0]
    kind = "other"
    if name == "exec_command":
        kind = "shell"
        try:
            args = json.loads(raw)
            cmd = args.get("cmd", "") if isinstance(args, dict) else ""
        except (ValueError, RecursionError):
            match = re.search(r"""\bcmd["']?\s*:\s*[`'"]([^`'"\n]+)[`'"]""", raw)
            cmd = match.group(1) if match else ""
        if (
            isinstance(cmd, str)
            and READ.match(cmd.strip())
            and not re.search(r"[;&|><$\n`]|-exec|-delete", cmd)
        ):
            kind = "read"
    elif name.endswith(("list_pages", "take_snapshot", "list_tabs")):
        kind = "snapshot"
    elif name == "js" or "chrome_devtools" in name:
        kind = "browser"
    elif name == "apply_patch":
        kind = "edit"
    elif name.startswith("mcp__"):
        kind = "connector"
    return kind, hashlib.sha256((name + "\0" + raw).encode()).digest()


def user_text(payload):
    if payload.get("role") != "user":
        return ""
    parts = text_parts(payload.get("content"))
    # Ignore long injected context blocks and structured system messages.
    if not 1 <= len(parts) <= 3:
        return ""
    msg = " ".join(parts).strip()
    if not msg or len(msg) > 1200 or START.match(msg) or "```" in msg:
        return ""
    return msg


def detect(stream):
    stats = Counter()
    findings = []
    pending = {}
    streak = []
    index = None
    previous = None
    prior_action = False
    failures = {}
    reads = {}

    def next_turn():
        failures.clear()
        reads.clear()
        pending.clear()
        reset()

    def reset():
        nonlocal previous
        previous = None
        streak.clear()

    for n, line in enumerate(stream, 1):
        if (
            b'"session_meta"' not in line
            and b'"response_item"' not in line
            and b'"event_msg"' not in line
        ):
            stats["skipped"] += 1
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            stats["invalid"] += 1
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("payload"), dict):
            stats["invalid"] += 1
            continue
        p = obj["payload"]
        t = p.get("type")
        if obj.get("type") == "event_msg":
            if t in ("task_started", "task_complete", "turn_aborted"):
                next_turn()
            continue
        if obj.get("type") != "response_item":
            continue
        if t == "message":
            if p.get("role") == "assistant":
                prior_action = True
            if p.get("role") == "user":
                next_turn()
                msg = user_text(p)
                if msg:
                    stats["user_messages"] += 1
                    if prior_action and CORRECTION.search(msg):
                        topic = (
                            "tool"
                            if TOOL.search(msg)
                            else "verification"
                            if SKILL.search(msg)
                            else "scope"
                        )
                        findings.append(["correction", topic, n, n, 1])
            continue
        cid = p.get("call_id")
        if not isinstance(cid, str) or not cid:
            continue
        if t in ("function_call", "custom_tool_call"):
            pending[cid] = (n, *operation(p))
            stats["calls"] += 1
            prior_action = True
        elif t in ("function_call_output", "custom_tool_call_output"):
            if cid not in pending:
                stats["unpaired"] += 1
                reset()
                continue
            begin, kind, key = pending.pop(cid)
            state = verdict(p.get("output"))
            stats[state] += 1
            if state != "failed" and kind in ("read", "snapshot"):
                # A fresh response to a repeated read may be essential. Compare
                # its body in memory and suppress this hint after mutations.
                lines = [
                    x.strip()
                    for part in text_parts(p.get("output"))
                    for x in part.splitlines()
                    if x.strip()
                    and not x.startswith(
                        (
                            "Script completed",
                            "Wall time:",
                            "Chunk ID:",
                            "Output:",
                            "Original token count:",
                        )
                    )
                ]
                body = "\n".join(lines)
                if len(body) > 20:
                    pair = (key, hashlib.sha256(body.encode()).digest())
                    if pair in reads:
                        if reads[pair] is not None:
                            findings.append(
                                ["same_observation", kind, reads[pair], n, 2]
                            )
                            reads[pair] = None
                    else:
                        reads[pair] = begin
            else:
                reads.clear()
            if state == "failed":
                signal, limit = "repeat_failure", 2
                if kind != "other":
                    seen = failures.setdefault(kind, {})
                    seen.setdefault(key, begin)
                    if len(seen) == 3:
                        findings.append(
                            ["failure_cluster", kind, min(seen.values()), n, 3]
                        )
                        seen.clear()
            elif state == "ok" and kind in ("read", "snapshot"):
                signal, limit = "repeat_read", 3
            else:
                reset()
                continue
            if previous != (signal, key) or (streak and begin <= streak[-1]):
                reset()
            previous = (signal, key)
            streak.append(n)
            if len(streak) == 1:
                first = begin
            if len(streak) == limit:
                index = len(findings)
                findings.append([signal, kind, first, n, limit])
            elif len(streak) > limit:
                findings[index][3:] = [n, len(streak)]
    # Prefer the longer consecutive streak when both rules describe one episode.
    spans = [(a, b) for typ, _, a, b, _ in findings if typ == "repeat_read"]
    return dict(stats), [
        x
        for x in findings
        if x[0] != "same_observation"
        or not any(a <= x[2] and x[3] <= b for a, b in spans)
    ]
