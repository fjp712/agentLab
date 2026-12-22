"""Ephemeral, bounded conversation windows. Do not persist raw turns."""

from datetime import date, timedelta
import hashlib
import json
import os
import re
from collections import Counter

START = re.compile(
    r"^(?:# AGENTS|# Context from|<|\[?system\b|You are |This session |The following |You have |# Instructions)",
    re.I,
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


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def sessions(base, day, excluded):
    folder = base / day.strftime("%Y/%m/%d")
    if folder.resolve() != folder or not folder.is_dir():
        return
    for path in sorted(folder.glob("rollout-*.jsonl")):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        name = path.name
        if not re.fullmatch(
            r"rollout-" + day.isoformat() + r"T\d\d-\d\d-\d\d-[a-f0-9-]{36}\.jsonl",
            name,
        ):
            continue
        if any(x in name for x in excluded):
            continue
        yield fingerprint(name), path


def turns(stream, source, day):
    current = None
    cwd = None
    for n, line in enumerate(stream, 1):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or not isinstance(p := row.get("payload"), dict):
            continue
        if row.get("type") in ("session_meta", "turn_context") and p.get("cwd"):
            cwd = p["cwd"]
        if row.get("type") != "response_item":
            continue
        kind = p.get("type", "")
        if kind == "message" and p.get("role") == "user":
            text = user_text(p)
            if not text:
                # Never connect two unrelated tasks across an omitted long request.
                if current and not START.match(
                    " ".join(text_parts(p.get("content"))).strip()
                ):
                    yield current
                    current = None
                continue
            if current:
                if current["cwd"] == cwd:
                    current.update(feedback=text, feedback_line=n)
                yield current
            commits, cells = set(), set()
            current = dict(
                source=source,
                day=str(day),
                line=n,
                cwd=cwd,
                request=text,
                answer="",
                feedback="",
                skills=[],
                tools=Counter(),
                revisions=[],
                actions=[],
            )
        if not current:
            continue
        if kind == "message" and p.get("role") == "assistant":
            answer = " ".join(text_parts(p.get("content"))).strip()
            if answer:
                current["answer"] = answer[:1800]
        elif kind in ("custom_tool_call", "function_call"):
            raw = p.get("input") or p.get("arguments") or ""
            for name in re.findall(r"/skills/([a-zA-Z0-9_-]+)/SKILL\.md", str(raw)):
                if name not in current["skills"]:
                    current["skills"].append(name)
            call = p.get("call_id")
            if call and re.search(r"\bgit\s+commit\b", str(raw)):
                commits.add(call)
            elif call and p.get("name") == "wait":
                try:
                    args = json.loads(raw)
                except (ValueError, TypeError):
                    args = {}
                if isinstance(args, dict) and str(args.get("cell_id")) in cells:
                    commits.add(call)
            current["actions"].append(str(p.get("name", ""))[:80])
        elif kind in ("custom_tool_call_output", "function_call_output"):
            current["tools"][verdict(p.get("output"))] += 1
            if p.get("call_id") not in commits:
                continue
            for part in text_parts(p.get("output")):
                cells.update(re.findall(r"cell ID ([a-zA-Z0-9:-]+)", part))
                for sha in re.findall(r"\[[^\]\n]{1,100} ([a-f0-9]{7,40})\]", part):
                    current["revisions"].append((n, sha))
    if current:
        yield current


def scan(base, excluded, days=7, today=None):
    excluded = set(filter(None, excluded))
    if not excluded or not 1 <= days <= 7:
        raise ValueError("Exclude current thread and use 1–7 days")
    for i in range(days):
        day = (today or date.today()) - timedelta(days=i)
        for source, path in sessions(base, day, excluded):
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
                for item in turns(stream, source, day):
                    item["id"] = fingerprint(json.dumps(item, sort_keys=True))
                    yield item
