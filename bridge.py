"""Connect locally indexed observations to the narrow field-verification experiment."""

import argparse
import sqlite3
from contextlib import closing
import json
from collections import Counter
from pathlib import Path

from cases import PREVIOUS, EXTRA
from history import FORMAT, report
from jev import categories, parse
from optimize import optimize
from pilot import assess, collect
from replay import digest, snapshot, write

FOCUS = {
    "direction": "检查方向图标和数值区是否重复表达下降，核对原始显示字符。",
    "value": "检查字段类型差异以及零值和布尔值。",
    "visibility": "区分无权限时字段缺失与字段存在但值为空。",
    "presence": "区分字段缺失、同名前缀和空值。",
    "evidence": "逐项核对预期并保留完整实际证据。",
}
TOPICS = {
    "value": "value",
    "exposed": "visibility",
    "hidden": "visibility",
    "absent": "presence",
    "correct": "evidence",
}


def route(paths, history, use_jev=False):
    reasons = Counter()
    links = {}
    for folder in paths:
        source = folder / "issues.json"
        payload = json.loads(source.read_text())
        origin = "rule" if (folder / "feedback.json").is_file() else "experiment"
        for issue in payload["issues"]:
            kind, _, topic = issue["group"].partition("/")
            for event in issue["events"]:
                sample = event["sample"]
                case = PREVIOUS.get(sample)
                if (
                    not case
                    or event["role"] != "baseline"
                    or case["topic"] != topic
                    or kind not in {"miss", "false_alarm", "bad_evidence"}
                ):
                    reasons["unsupported"] += 1
                elif case["split"] != "opt":
                    reasons["reserved_split"] += 1
                else:
                    focus = "evidence" if kind == "bad_evidence" else TOPICS[topic]
                    ref = digest(json.dumps([origin, event["trial"], sample, kind]))[
                        :24
                    ]
                    links[ref] = dict(origin=origin, focus=focus, sample=sample)
    index = json.loads((history / "history.json").read_text())
    if index.get("version") != FORMAT:
        raise ValueError("Unsupported history index")
    judgments = {}
    if use_jev:
        raw = json.loads((history / "jev.json").read_text())
        for label in categories(index):
            record = raw[label]
            judgments[label] = parse(
                {
                    "model": record["model"],
                    "answers": {"route": {**record, "type": "choice"}},
                }
            )
    for case in report(index)["cases"]:
        if (case["kind"], case["topic"]) == ("correction", "verification"):
            if use_jev and judgments["verification"]["choice"] != "verification":
                reasons["jev_disagrees"] += 1
                continue
            links[case["id"]] = dict(origin="history", focus="evidence")
        else:
            reasons["other_target"] += 1
    focus = sorted({v["focus"] for v in links.values()})
    suite = {
        split: [k for k, v in EXTRA.items() if v["split"] == split]
        for split in ("opt", "validation", "holdout")
    }
    suite["opt"] += sorted(
        {
            x["sample"]
            for x in links.values()
            if x.get("sample") and x["sample"] not in EXTRA
        }
    )
    return dict(
        target="verify-implementation",
        links=links,
        jev=judgments,
        skipped=dict(reasons),
        focus=focus,
        suite=suite,
    )


def guidance(plan):
    return (
        "\n以下仅为待验证假设，不代表当前技能有缺陷。请针对这些风险提出建议。\n"
        + "".join(FOCUS[k] for k in plan["focus"])
    )


def record_result(root):
    """Join source IDs to an experiment in its own local P2 index."""
    plan = json.loads((root / "routing.json").read_text())
    results = json.loads((root / "report.json").read_text())
    decision = results.get("holdout", results["validation"])["outcome"]
    if "holdout" not in results and decision not in {"reject", "inconclusive"}:
        raise ValueError("Missing holdout")
    feedback = dict(
        target=plan["target"],
        outcome=decision,
        source_outcomes={key: decision for key in plan["links"]},
        note="Combined experiment only; no individual causal attribution.",
    )
    with closing(sqlite3.connect(root / "issues.sqlite")) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS experiment_feedback (
        source_id TEXT PRIMARY KEY, origin TEXT, focus TEXT, outcome TEXT, report_sha TEXT)""")
        sha = digest(json.dumps(results, sort_keys=True))
        db.executemany(
            "INSERT OR REPLACE INTO experiment_feedback VALUES (?,?,?,?,?)",
            [
                (ref, item["origin"], item["focus"], decision, sha)
                for ref, item in plan["links"].items()
            ],
        )
    write(root / "outcome.json", feedback)
    return decision


def execute(plan, root, text, model):
    if not plan["focus"]:
        raise ValueError("No relevant evidence")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    write(root / "routing.json", plan)
    (root / "original.md").write_text(text)
    try:
        candidate = optimize(root, text, model, plan["suite"]["opt"], guidance(plan))
        (root / "candidate.md").write_text(candidate)
        assess(root, model, plan["suite"])
        return record_result(root)
    finally:
        if (root / "events.jsonl").exists():
            collect(root)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["preview", "run"])
    p.add_argument("--p2", type=Path, action="append", required=True)
    p.add_argument("--history", type=Path, required=True)
    p.add_argument("--skill", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--output", type=Path)
    p.add_argument("--approve")
    p.add_argument("--jev", action="store_true")
    args = p.parse_args()
    text = snapshot(args.skill)
    plan = route(args.p2, args.history, args.jev)
    token = digest(
        json.dumps([plan, text, args.model, PREVIOUS, FOCUS], sort_keys=True)
    )
    if args.action == "preview":
        print(
            json.dumps(plan, ensure_ascii=False, indent=2),
            text,
            guidance(plan),
            token,
            sep="\n",
        )
        return
    if not args.output or token != args.approve:
        p.error("Review preview and supply --output and --approve")
    root = args.output.resolve()
    if any(
        (parent / ".git").exists() for parent in (root, *root.parents)
    ) or root.is_relative_to(Path(__file__).resolve().parent):
        p.error("Use a new, private directory outside Git")
    print(execute(plan, root, text, args.model))


if __name__ == "__main__":
    main()
