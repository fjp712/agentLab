"""Ephemeral, bounded conversation windows. Do not persist raw turns."""

from datetime import date, timedelta
import hashlib
import json
import os
import re
from collections import Counter

START = re.compile(
    r"^(?:# AGENTS|# Context from|<(?:environment_context|permissions|instructions|turn_aborted)|\[?system\b|You are |This session |The following |You have |# Instructions)",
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
    if not parts:
        return ""
    msg = " ".join(parts).strip()
    if not msg or START.match(msg):
        return ""
    return msg


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def sessions(base, day, excluded):
    folders = [base / day.strftime("%Y/%m/%d")]
    if base.name == "sessions":
        folders.append(base.parent / "archived_sessions")
    paths = {}
    for folder in folders:
        if folder.resolve() != folder or not folder.is_dir():
            continue
        for path in folder.glob(f"rollout-{day.isoformat()}T*.jsonl"):
            paths.setdefault(path.name, path)
    for name, path in sorted(paths.items()):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        if not re.fullmatch(
            r"rollout-" + day.isoformat() + r"T\d\d-\d\d-\d\d-[a-f0-9-]{36}\.jsonl",
            name,
        ):
            continue
        if any(x in name for x in excluded):
            continue
        yield fingerprint(name), path


def turns(stream, source, day, excluded=()):
    current = None
    cwd = turn = None
    calls = {}
    for n, line in enumerate(stream, 1):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            if current:
                current["gaps"].append("collection_omission")
                yield current
                current = None
            continue
        if not isinstance(row, dict) or not isinstance(p := row.get("payload"), dict):
            continue
        event = row.get("type")
        kind = p.get("type", "")
        if event in ("session_meta", "turn_context") and p.get("cwd"):
            cwd = p["cwd"]
        if event in ("turn_context", "event_msg") and p.get("turn_id"):
            turn = p["turn_id"]
        if current and (
            current["cwd"] != cwd
            or (
                turn
                and current["turn"]
                and turn != current["turn"]
                and not current["answer"]
            )
        ):
            yield current
            current = None
        delegated = None
        if event == "response_item":
            if kind == "agent_message" and p.get("author") == "/root":
                delegated = " ".join(text_parts(p.get("content")))
            elif (
                kind == "function_call_output"
                and p.get("namespace") == "codex_app"
                and p.get("name") in ("send_message_to_thread", "create_thread")
            ):
                envelope = str(p.get("output"))
                match = re.search(r"<input>(.*?)</input>", envelope, re.S)
                if "<codex_delegation>" in envelope and match:
                    delegated = "" if any(x in envelope for x in excluded) else match[1]
        if delegated is not None:
            if current:
                yield current
                current = None
            kind = "message"
            p = dict(type=kind, role="user", content=delegated)
        # A completed task can wait for an adjacent message, never absorb later tools.
        if (
            current
            and current["answer"]
            and not (kind == "message" and p.get("role") == "user")
        ):
            if event == "response_item" and (
                kind in ("custom_tool_call", "function_call")
                or p.get("role") == "assistant"
            ):
                yield current
                current = None
            else:
                continue
        if event == "event_msg" and current:
            if kind in ("turn_aborted", "task_aborted"):
                current.update(interrupted=True, answer="")
                yield current
                current = None
            elif (
                kind == "task_complete"
                and p.get("last_agent_message")
                and not current["answer"]
            ):
                current.update(answer=p["last_agent_message"], answer_line=n)
        if event != "response_item":
            continue
        if kind == "message" and p.get("role") == "user":
            text = user_text(p)
            if current:
                if text and current["answer"]:
                    current.update(next_message=text, next_line=n)
                yield current
                current = None
            if not text:
                continue
            orphan = False
        elif not current and kind in ("custom_tool_call", "function_call"):
            text = ""
            orphan = True
        else:
            orphan = None
        if orphan is not None:
            calls = {}
            commits, cells = set(), set()
            current = dict(
                source=source,
                day=str(day),
                line=n,
                cwd=cwd,
                request=text,
                turn=turn,
                interrupted=False,
                progress=[],
                evidence=[],
                gaps=["history_missing"] if orphan else [],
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
                if p.get("phase") == "final_answer":
                    current.update(answer=answer, answer_line=n)
                else:
                    current["progress"].append((n, answer))
        elif kind in ("custom_tool_call", "function_call"):
            raw = p.get("input") or p.get("arguments") or ""
            for name in re.findall(r"/skills/([a-zA-Z0-9_-]+)/SKILL\.md", str(raw)):
                if name not in current["skills"]:
                    current["skills"].append(name)
            call = p.get("call_id")
            if call:
                calls[call] = n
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
            origin = calls.pop(p.get("call_id"), None)
            if not origin or current["answer"]:
                continue
            output = p.get("output")
            status = verdict(output)
            current["tools"][status] += 1
            images = (
                [
                    fingerprint(str(part))
                    for part in output
                    if isinstance(part, dict) and "image" in part.get("type", "")
                ]
                if isinstance(output, list)
                else []
            )
            current["evidence"].append(
                dict(
                    line=n,
                    call_line=origin,
                    status=status,
                    images=images,
                    text="\n".join(text_parts(output)),
                )
            )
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
                for item in turns(stream, source, day, excluded):
                    item["id"] = fingerprint(json.dumps(item, sort_keys=True))
                    yield item
