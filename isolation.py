"""Controlled comparisons for confounded weekly edits."""

import json
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness2.core.selection import Selection, reflect_adoption
from harness2.core.spec import RunView
from cases import serial
from optimize import Conversation, NativeEditor, edit
from outbound import project
from replay import digest, write
from weekly import verdicts

ROUNDS = (1, 2, 3)


def vote(rows, target):
    results = verdicts("c1", rows, target)
    if "hurt" in results:
        return "hurt"
    if results and all(v == "helped" for v in results):
        return "helped"
    if results and all(
        v in ("helped", "confounded", "no observed effect") for v in results
    ):
        return "confounded" if "confounded" in results else "no observed effect"
    return "unknown"


def passes(rows, target):
    votes = [vote(row, target) for row in rows]
    return (
        len(votes) == 3
        and votes.count("helped") >= 2
        and "hurt" not in votes
        and "unknown" not in votes
    )


def compare(work, visible, changed, model, training, number):
    adapter = Conversation(work, visible, model, training)
    tree = work / "harnesses/c1"
    shutil.copytree(adapter.base_harness(), tree)
    (tree / adapter.asset).write_text(changed)
    arms = [("base1", adapter.base_harness()), ("c1", tree)]
    views = {}
    for label, folder in arms if number % 2 else reversed(arms):
        run = adapter.execute(adapter.key, folder, label)
        views[label] = RunView(label, label, run, True, True)
    selection = Selection(
        task_id=adapter.key,
        mode="seq",
        k=1,
        chosen_label="c1",
        chosen_run_id="c1",
        ok=True,
        why="Fixed experimental assignment only. No preference or deployment. Compare base1 and c1 on identical requests. Assess the complete SKILL.md diff as one intervention in one c1 row. Hidden historical outcomes are unavailable to both responders. Judge observable differences only.",
    )
    reflect_adoption(
        adapter.key,
        selection,
        views,
        adapter=adapter,
        prop=NativeEditor(adapter),
        work_dir=work,
    )
    return (work / "reflection/seq1/edits.md").read_text()


def variant(raw, ops):
    updated = edit(raw, ops)
    visible = project(raw) + "\n"
    changed = edit(visible, ops)
    if changed == visible or project(updated) + "\n" != changed:
        raise ValueError("Inconsistent isolated patch")
    return updated, changed


def evidence(folder, stage, changed, number):
    return folder / stage / digest(changed) / str(number) / "result.json"


def trial_id(parent_id, report):
    return digest(serial(["split-v1", parent_id, report["candidate"], report["edits"]]))


def confirmed(folder, report, raw):
    parent = json.loads((folder.parent / report["parent"] / "report.json").read_text())
    target = Path(report["path"]).parent.name

    def check(stage, ops):
        _, changed = variant(raw, ops)
        rows = [
            json.loads(evidence(folder, stage, changed, n).read_text())["rows"]
            for n in ROUNDS
        ]
        return passes(rows, target)

    ids = report["selected"]
    return (
        folder.name == trial_id(report["parent"], parent)
        and parent["base"] == digest(raw)
        and parent["path"] == report["path"]
        and bool(ids)
        and ids == sorted(set(ids))
        and all(0 <= i < len(parent["edits"]) for i in ids)
        and report["edits"] == [parent["edits"][i] for i in ids]
        and all(check(f"edit-{i + 1}", [parent["edits"][i]]) for i in ids)
        and check("merged", report["edits"])
    )


def isolate(parent, report, raw, model, training):
    ops = report["edits"]
    if digest(raw) != report["base"] or digest(edit(raw, ops)) != report["candidate"]:
        raise ValueError("Parent snapshot mismatch")
    folder = parent.parent / trial_id(parent.name, report)
    folder.mkdir(mode=0o700, exist_ok=True)
    print("Isolation trial", folder.name, flush=True)
    if (folder / "report.json").exists():
        return folder, json.loads((folder / "report.json").read_text())
    visible = project(raw) + "\n"
    target = Path(report["path"]).parent.name

    def run(stage, changed, n):
        result = evidence(folder, stage, changed, n)
        if not result.exists():
            result.parent.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(dir=result.parent))
            rows = compare(work, visible, changed, model, training, n)
            write(work / "vote.json", dict(rows=rows, run=work.name))
            (work / "vote.json").replace(result)
        rows = json.loads(result.read_text())["rows"]
        print(stage, n, vote(rows, target), flush=True)
        return rows

    scores = {}
    selected = []
    merged = None
    with ThreadPoolExecutor(max_workers=3) as pool:

        def trial(stage, changes):
            try:
                updated, changed = variant(raw, changes)
            except ValueError:
                scores[stage] = ["incompatible"]
                return None
            jobs = [pool.submit(run, stage, changed, n) for n in ROUNDS]
            rows = [job.result() for job in jobs]
            scores[stage] = [vote(row, target) for row in rows]
            return updated if passes(rows, target) else None

        for i, op in enumerate(ops):
            if trial(f"edit-{i + 1}", [op]):
                selected.append(i)
        edits = [ops[i] for i in selected]
        if edits:
            merged = trial("merged", edits)
    accepted = merged is not None
    candidate = merged if accepted else raw
    child = dict(
        parent=parent.name,
        path=report["path"],
        base=digest(raw),
        candidate=digest(candidate),
        selected=selected,
        scores=scores,
        edits=edits if accepted else [],
        decision="supported" if accepted else "keep_baseline",
    )
    (folder / "original.local.md").write_bytes(raw.encode())
    (folder / "candidate.local.md").write_bytes(candidate.encode())
    write(folder / "report.json", child)
    return folder, child
