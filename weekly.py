"""One manual, seven-day Harness² round per installed Skill."""

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from history import fingerprint
from outbound import project, history_view, OMIT
from replay import digest, write
from cases import serial


def contexts(items, target):
    """Keep every source pointer, but do not multiply copied transcripts."""
    mention = re.compile(r"(?<![\w-])" + re.escape(target) + r"(?![\w-])", re.ASCII)
    observations = {}
    sources = []
    prompts = {}
    for item in items:
        if target not in item["skills"] and not any(
            mention.search(text)
            for text in (
                item["request"],
                item["answer"],
                *(msg for _, msg in item["progress"]),
            )
        ):
            continue
        goal = project(item["request"])
        state = (
            "interrupted"
            if item["interrupted"]
            else "complete"
            if item["answer"] and goal.replace(OMIT, "").strip()
            else "incomplete"
        )
        view = history_view(item)
        # Only explicit references can associate an adjacent message without local labels.
        adjacent = item.get("next_message", "")
        if adjacent and mention.search(adjacent):
            view["adjacent_unconfirmed"] = project(adjacent)
        view.update(request=goal, state=state, gaps=item["gaps"])
        key = fingerprint(serial(view))
        observations.setdefault(key, view)
        sources.append(
            dict(
                id=item["id"],
                day=item["day"],
                source=item["source"],
                line=item["line"],
                state=state,
                observation=key,
            )
        )
        if state == "complete":
            prompts.setdefault(goal, dict(id=item["id"], prefix={"goal": goal}))
    if not prompts:
        raise ValueError("No completed, readable requests in the seven-day window")
    training = list(prompts.values())
    training[0]["history"] = dict(
        observations=list(observations.values()),
        guidance="All records concern one Skill. Incomplete, interrupted and adjacent messages are context only. Never count them as outcomes. Compare the complete requests together.",
    )
    return training, sources


def verdicts(label, rows, asset):
    """Require affirmative attribution to the selected Skill edit, not a probe."""
    found = []
    for block in re.split(r"(?im)(?=^\s*component\s*:)", rows):
        fields = dict(
            (k.lower(), v.strip())
            for k, v in re.findall(
                r"(?im)^\s*(component|candidates|change|observed|verdict)\s*:[ \t]*(.*)$",
                block,
            )
        )
        if label not in re.findall(r"[\w-]+", fields.get("candidates", "")):
            continue
        component = fields.get("component", "")
        if "SKILL.md" not in component:
            continue
        if "/skills/" in component and f"/skills/{asset}/SKILL.md" not in component:
            continue
        if not fields.get("change") or not fields.get("observed"):
            return ["missing evidence"]
        found.append(fields.get("verdict", "").strip("` .").lower())
    return found


def supported(label, rows, asset):
    found = verdicts(label, rows, asset)
    return bool(found) and all(v == "helped" for v in found)


def atomic(path, content, mode):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), mode)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install(path, folder, *, rollback=False):
    from optimize import edit

    report = json.loads((folder / "report.json").read_text())
    if report["decision"] != "supported" or report["path"] != str(path):
        raise ValueError("No supported edit for this Skill")
    if not rollback and "parent" in report:
        from isolation import confirmed

        if not confirmed(
            folder, report, (folder / "original.local.md").read_bytes().decode()
        ):
            raise ValueError("Missing isolated or merged evidence")
    elif not rollback:
        reflection = report["reflection"]
        if not supported(reflection["chosen"], reflection["rows"], path.parent.name):
            raise ValueError("No positive evidence for this candidate")
    original = (folder / "original.local.md").read_bytes()
    if rollback and (folder / "backup.md").read_bytes() != original:
        raise ValueError("Backup changed")
    replacement = (folder / "candidate.local.md").read_bytes()
    if (
        digest(original.decode()) != report["base"]
        or digest(replacement.decode()) != report["candidate"]
    ):
        raise ValueError("Modified snapshot")
    if edit(original.decode(), report["edits"]).encode() != replacement:
        raise ValueError("Candidate patch changed")
    before, after = (replacement, original) if rollback else (original, replacement)
    if path.is_symlink() or path.stat().st_nlink != 1 or path.read_bytes() != before:
        raise ValueError("Skill changed since the trial; refusing overwrite")
    backup = folder / ("before-rollback.md" if rollback else "backup.md")
    if not backup.exists():
        with backup.open("xb") as stream:
            stream.write(before)
            stream.flush()
            os.fsync(stream.fileno())
    if backup.read_bytes() != before or path.read_bytes() != before:
        raise ValueError("Backup or source mismatch")
    atomic(path, after, stat.S_IMODE(path.stat().st_mode))
    if path.read_bytes() != after:
        raise RuntimeError("Replacement could not be verified")
    action = "rolled_back" if rollback else "installed"
    write(
        folder / (action + ".json"),
        dict(action=action, version=hashlib.sha256(after).hexdigest()),
    )
    return action


def weekly(root, path, model, items, *, apply=True, iteration="1"):
    from optimize import optimize, edit

    raw = path.read_bytes().decode()
    target = path.parent.name
    if not re.search(r"(?m)^name: *" + re.escape(target) + r" *$", raw):
        raise ValueError("Skill directory and name must match")
    visible = project(raw) + "\n"
    training, sources = contexts(items, target)
    identity = digest(
        serial(["week-v1", str(path), digest(raw), model, iteration, sources, training])
    )
    folder = root / identity
    print(
        "Trial",
        identity,
        "contexts",
        len(sources),
        "requests",
        len(training),
        flush=True,
    )
    if (folder / "report.json").is_file():
        report = json.loads((folder / "report.json").read_text())
    else:
        if folder.exists():
            raise RuntimeError(
                "Incomplete round. Check the run and specify a new --round."
            )
        folder.mkdir(mode=0o700)
        write(folder / "sources.json", sources)
        (folder / "original.local.md").write_bytes(raw.encode())
        candidate = optimize(folder, visible, model, training)
        reflection = json.loads((folder / "reflection.json").read_text())
        ops = json.loads((folder / "edits.json").read_text())
        restored = edit(raw, ops)
        if digest(project(restored) + "\n") != digest(candidate):
            raise ValueError("Candidate does not match restored local copy")
        (folder / "candidate.local.md").write_bytes(restored.encode())
        accept = candidate != visible and supported(
            reflection["chosen"], reflection["rows"], target
        )
        report = dict(
            path=str(path),
            base=digest(raw),
            candidate=digest(restored),
            edits=ops,
            decision="supported" if accept else "keep_baseline",
            reflection=reflection,
        )
        write(folder / "report.json", report)
    reflection = report["reflection"]
    print(
        "Harness²",
        reflection["chosen"],
        ", ".join(verdicts(reflection["chosen"], reflection["rows"], target))
        or "no attribution",
    )
    print("Report", folder / "report.json")
    if report["edits"] and "confounded" in verdicts(
        reflection["chosen"], reflection["rows"], target
    ):
        from isolation import isolate

        folder, report = isolate(folder, report, raw, model, training)
        print("Comparisons", report["scores"])
        print("Summaries", report["summaries"])
        print("Report", folder / "report.json")
    if apply and report["decision"] == "supported":
        if (folder / "rolled_back.json").exists():
            raise ValueError("Already rolled back, use a fresh round")
        return install(path, folder)
    return report["decision"]
