"""Read the three saved, matched rollouts for a joint Harness² reflection."""

import json
import shutil
from harness2.core.spec import RunView
from cases import serial
from optimize import Conversation
from outbound import project


def pairs(paths, target, visible, changed, requests=None):
    asset = f".agents/skills/{target}/SKILL.md"
    data = []
    for number, path in enumerate(paths, 1):
        record = json.loads(path.read_text())
        run = (path.parent / record["run"]).resolve()
        if run.parent != path.parent.resolve():
            raise ValueError("Invalid round location")
        if (run / "reflection/seq1/edits.md").read_text() != record["rows"]:
            raise ValueError("Changed round evidence")
        pair = {"round": number}
        for label, tree, expected in (
            ("base1", "base", visible),
            ("c1", "harnesses/c1", changed),
        ):
            if (run / tree / asset).read_text() != expected:
                raise ValueError("Round Skill mismatch")
            arm = run / "executions" / label
            trajectory = json.loads((arm / "trajectory.md").read_text())
            tasks = [r["task"] for r in trajectory]
            if requests is None:
                requests = tasks
            answers = json.loads((arm / "answer.txt").read_text())
            if (
                not tasks
                or tasks != requests
                or answers != [r["response"] for r in trajectory]
            ):
                raise ValueError("Unmatched round evidence")
            pair[label] = [project(a) for a in answers]
        data.append(pair)
    if len(data) != 3:
        raise ValueError("Three complete comparisons required")
    return dict(requests=requests, pairs=data)


def aggregate(work, visible, changed, model, training, data):
    from isolation import reflect

    adapter = Conversation(work, visible, model, training)
    tree = work / "harnesses/c1"
    shutil.copytree(adapter.base_harness(), tree)
    (tree / adapter.asset).write_text(changed)
    views = {}
    for label in ("base1", "c1"):
        run = work / "executions" / label
        run.mkdir(parents=True)
        answers = [dict(round=p["round"], answers=p[label]) for p in data["pairs"]]
        (run / "answer.txt").write_text(serial(answers))
        (run / "trajectory.md").write_text(
            serial(dict(requests=data["requests"], independent_rollouts=answers))
        )
        views[label] = RunView(label, label, run, True, True)
    return reflect(
        work,
        adapter,
        views,
        "Each label contains THREE independent rollouts, paired by round and request position. "
        "Compare all three pairs. Repeated copies under pool and deliverables are not extra runs. "
        "Cite round and request numbers for consistent effects, exceptions and regressions. "
        "Distinguish observable improvements from wording changes or unverifiable outcomes.",
    )
