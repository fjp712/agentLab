"""Local-only P1/P2 workflow. Experiment directories must be outside the repository."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import difflib
import json
from pathlib import Path
import uuid

from cases import catalog_for, ALL, CATALOG, sample_ids
from events import ingest
from optimize import optimize
from replay import digest, replay, run_batch, snapshot, write

ROLES = ("baseline", "candidate")


def metrics(rows):
    flat = [(k, v) for r in rows for k, v in r["status"].items()]
    defects = [v for k, v in flat if ALL[k]["expected"] != "ok"]
    normal = [v for k, v in flat if ALL[k]["expected"] == "ok"]
    return dict(
        correct=sum(v == "pass" for k, v in flat),
        total=len(flat),
        confirmed_defects=defects.count("pass"),
        defects=len(defects),
        false_alarms=normal.count("false_alarm"),
        normal=len(normal),
        seconds=[r.get("seconds") for r in rows],
        usage=[r.get("usage") for r in rows],
    )


def compare(pairs):
    changes, errors = [], []
    for pair in pairs:
        a, b = (pair[r]["status"] for r in ROLES)
        if not a or a.keys() != b.keys():
            raise ValueError("Mismatched samples")
        for k in a:
            if {a[k], b[k]} - {"pass", "miss", "false_alarm", "bad_evidence"}:
                errors.append(k)
            if a[k] != b[k]:
                changes.append([k, a[k], b[k]])
    if errors:
        verdict = "inconclusive"
    elif any(old == "pass" for _, old, new in changes):
        verdict = "reject"
    elif changes and all(new == "pass" for _, old, new in changes):
        verdict = "review"
    else:
        verdict = "keep_baseline"
    return dict(
        outcome=verdict,
        changes=changes,
        errors=errors,
        metrics={r: metrics([pair[r] for pair in pairs]) for r in ROLES},
    )


def collect(root):
    result = ingest(root, ALL)
    write(root / "issues.json", result)
    return result


def assess(root, model, suite=None):
    skills = {
        role: (root / name).read_text()
        for role, name in zip(ROLES, ("original.md", "candidate.md"))
    }
    lock = {k: digest(v) for k, v in skills.items()}
    lock.update(
        model=model,
        catalog=digest(json.dumps(catalog_for(suite["opt"]) if suite else CATALOG)),
    )
    with (root / "lock.json").open("x") as stream:
        json.dump(lock, stream)
    (root / "skill.diff").write_text(
        "".join(
            difflib.unified_diff(
                *(s.splitlines(True) for s in skills.values()),
                fromfile="original",
                tofile="candidate",
            )
        )
    )
    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for split, repeats in (("validation", 1), ("holdout", 2)):
            pairs = []
            for _ in range(repeats):
                trial = uuid.uuid4().hex
                jobs = {
                    r: pool.submit(
                        run_batch,
                        root,
                        skills[r],
                        suite[split] if suite else sample_ids(split),
                        model,
                        r,
                        trial,
                    )
                    for r in ROLES
                }
                pair = {r: jobs[r].result() for r in ROLES}
                pairs.append(pair)
                print(split, trial, compare([pair])["outcome"], flush=True)
            results[split] = compare(pairs)
            collect(root)
            if results[split]["outcome"] in {"reject", "inconclusive"}:
                break
    write(root / "report.json", results)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["preview", "run", "issues", "replay", "decide"]
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--approved-sha")
    parser.add_argument("--model")
    parser.add_argument("--event", nargs=3, metavar=("TRIAL", "ROLE", "SAMPLE"))
    parser.add_argument(
        "--decision", choices=["keep_baseline", "reject", "accept_for_review"]
    )
    args = parser.parse_args()
    root = args.root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parent):
        parser.error("Use a private experiment directory outside the repository")
    if args.action in ("preview", "run"):
        if not args.skill:
            parser.error("Provide --skill")
        text = snapshot(args.skill)
        if args.action == "preview":
            print(text, digest(text), sep="\n")
            return
        if args.approved_sha != digest(text) or not args.model:
            parser.error("Review preview, then supply --approved-sha and --model")
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        (root / "original.md").write_text(text)
        try:
            candidate = optimize(root, text, args.model)
            (root / "candidate.md").write_text(candidate)
            print(assess(root, args.model))
        finally:
            if (root / "events.jsonl").exists():
                collect(root)
    elif args.action == "issues":
        print(json.dumps(collect(root), indent=2))
    elif args.action == "replay" and args.event:
        print(replay(root, *args.event))
        collect(root)
    elif args.action == "decide" and args.decision:
        report = (root / "report.json").read_text()
        if (
            args.decision == "accept_for_review"
            and json.loads(report).get("holdout", {}).get("outcome") != "review"
        ):
            parser.error("No verified improvement")
        with (root / "decision.json").open("x") as stream:
            json.dump({"decision": args.decision, "report_sha": digest(report)}, stream)
    else:
        parser.error("Missing --event or --decision")


if __name__ == "__main__":
    main()
