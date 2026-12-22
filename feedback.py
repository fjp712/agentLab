"""Exercise the P2 feedback loop against Agent Lab's existing local rule engine."""

import argparse
import json
import uuid
from pathlib import Path

from cases import CATALOG, sample_ids
from lab import audit, parse
from pilot import collect, compare
from replay import digest, record, write


def execute(root, checks, ids, role):
    trial = uuid.uuid4().hex
    outcomes = {}
    for key in ids:
        case = CATALOG[key]
        data = case["input"]
        actual = data["detail"].get(data["field"])
        flagged = audit((data["reference"], actual, data["allowed"]), checks)
        expected = case["expected"] != "ok"
        outcomes[key] = (
            "pass" if flagged == expected else "false_alarm" if flagged else "miss"
        )
    result = dict(
        status=outcomes,
        ids=ids,
        role=role,
        checks=sorted(checks),
        catalog=digest(json.dumps(CATALOG)),
        trial=trial,
    )
    write(root / (trial + ".json"), result)
    record(root, trial, role, result)
    return result


def reproduce(root, event):
    trial, sample, role = (event[k] for k in ("trial", "sample", "role"))
    if not any(event in group["events"] for group in collect(root)["issues"]):
        raise ValueError("Unknown event")
    prior = json.loads((root / (trial + ".json")).read_text())
    if prior["catalog"] != digest(json.dumps(CATALOG)) or sample not in prior["ids"]:
        raise ValueError("Fixture drift")
    checks = parse("checks: " + ",".join(prior["checks"]))
    return execute(root, checks, [sample], role)["status"][sample]


def loop(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    base = parse("checks: presence")
    execute(root, base, sample_ids("opt"), "baseline")
    issues = collect(root)["issues"]
    fixes = {"miss/value": "equality", "miss/exposed": "visibility"}
    candidate = base.copy()
    replayed = []
    for issue in issues:
        event = issue["events"][0]
        result = reproduce(root, event)
        replayed.append(dict(source=event, result=result))
        if result == "miss" and issue["group"] in fixes:
            candidate.add(fixes[issue["group"]])
    pair = {
        role: execute(root, checks, sample_ids("holdout"), role)
        for role, checks in [("baseline", base), ("candidate", candidate)]
    }
    report = dict(
        replayed=replayed, proposed=sorted(candidate), comparison=compare([pair])
    )
    write(root / "feedback.json", report)
    collect(root)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parent):
        parser.error("Use a private output directory outside this repository")
    print(json.dumps(loop(root), indent=2))
