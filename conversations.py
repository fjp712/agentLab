"""One Harness² task per Codex conversation tree, with a line-addressable archive."""

from pathlib import Path
from datetime import date, timedelta
import hashlib
import json
import re
from collections import defaultdict
from archive_reader import materialize
from history import sessions


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def serial(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def mentions(payload, target):
    kind = payload.get("type")
    if kind in ("function_call", "custom_tool_call"):
        return f"/skills/{target}/SKILL.md" in str(payload)
    if kind not in ("message", "agent_message") or payload.get("role") in (
        "developer",
        "system",
    ):
        return False
    content = payload.get("content", [])
    for part in content if isinstance(content, list) else [content]:
        text = part.get("text", "") if isinstance(part, dict) else str(part)
        if text.lstrip().startswith(
            ("# AGENTS.md", "<environment_context>", "<permissions instructions>")
        ):
            continue
        if re.search(r"(?<![\w-])" + re.escape(target) + r"(?![\w-])", text, re.ASCII):
            return True
    return False


def collect(base, excluded, target, today=None, *, days=7, project=None):
    if not excluded:
        raise ValueError("Missing excluded threads")
    if days < 1:
        raise ValueError("Expected a positive number of days")
    today = today or date.today()
    records = {}
    for n in reversed(range(days)):
        for _, p in sessions(
            base, today - timedelta(days=n), excluded
        ):
            with p.open() as stream:
                meta = json.loads(next(stream))["payload"]
                src = meta.get("source")
                sub = src.get("subagent", {}) if isinstance(src, dict) else {}
                if isinstance(sub, dict) and sub.get("other") == "guardian":
                    continue
                tid = meta["id"]
                parent = meta.get("parent_thread_id") or meta.get("forked_from_id")
                # Keep excluded ancestors in the tree so descendants cannot re-enter.
                cwd = Path(meta.get("cwd") or "")
                outside = project is not None and (
                    not cwd.is_absolute() or not cwd.resolve().is_relative_to(project)
                )
                if outside or tid in excluded or parent in excluded:
                    records[tid] = (parent, None, False)
                    continue
                lines = []
                hit = False
                for line, text in enumerate(stream, 2):
                    row = json.loads(text)
                    data = row.get("payload", {})
                    if row["type"] == "response_item":
                        if data.get("type") == "reasoning":
                            continue
                        hit |= target is None or mentions(data, target)
                    elif row["type"] == "event_msg":
                        if data.get("type") == "token_count":
                            continue
                    elif row["type"] not in ("compacted", "turn_context"):
                        continue
                    lines.append(
                        (
                            row.get("timestamp", ""),
                            tid,
                            line,
                            serial([tid, parent, line, row]),
                        )
                    )
                records[tid] = (parent, lines, hit)
    groups = defaultdict(list)
    for tid in records:
        root = tid
        seen = set()
        while root in records:
            if root in seen:
                raise ValueError("Cyclic thread")
            seen.add(root)
            parent, lines, _ = records[root]
            if lines is None or root in excluded:
                break
            if parent not in records:
                if parent not in excluded:
                    groups[root].append(tid)
                break
            root = parent
    for root, threads in groups.items():
        if not any(records[t][2] for t in threads):
            continue
        events = sorted(e for t in threads for e in records[t][1])
        content = "\n".join(e[-1] for e in events) + "\n"
        yield (
            digest(content)[:24],
            dict(root=root, threads=threads, events=len(events), content=content),
        )


def index(task, target):
    lines, images = materialize(task["content"].rstrip("\n").split("\n"))
    entries = []
    for i, line in enumerate(lines, 1):
        tid, parent, no, row = json.loads(line)
        p = row["payload"]
        if row["type"] != "response_item":
            continue
        if target is not None and mentions(p, target):
            entries.append(f"Skill reference at event {i} in {tid}")
        if p.get("role") == "user" or p.get("type") == "agent_message":
            content = p.get("content", [])
            for part in content if isinstance(content, list) else [content]:
                text = part.get("text", "") if isinstance(part, dict) else str(part)
                if text and not text.startswith(
                    (
                        "# AGENTS.md",
                        "<environment_context>",
                        "<permissions instructions>",
                    )
                ):
                    entries.append(
                        f"{i} {tid} {text}"
                        if len(text) < 3000
                        else f"{i} {tid} read full message via archive"
                    )
    return (
        f"Root {task['root']}. {len(lines)} events, {len(images)} images. Event format [thread,parent,original line,record]. User/delegation index (see archive for full events):\n"
        + "\n".join(entries)
    )
