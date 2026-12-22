"""Run one opt-in local history → Jev → Harness² → P2 cycle."""

import argparse
import json
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import jev
from bridge import execute, FOCUS
from cases import DISPLAY, EXTRA
from daily import discover, plan_for, SUMMARIES, LABEL
from replay import digest, snapshot, write

PROTOCOL = "daily-v1"


def private(root):
    root = root.expanduser().resolve()
    if any((p / ".git").exists() for p in (root, *root.parents)) or root.is_relative_to(
        Path.home() / ".codex"
    ):
        raise ValueError("Choose a dedicated data directory outside Git and Codex")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        root.stat().st_uid != os.getuid()
        or root.stat().st_mode & 0o077
        or (root / "memory.sqlite").is_symlink()
    ):
        raise ValueError("Private owner-only directory required")
    return root


def memory(root):
    db = sqlite3.connect(root / "memory.sqlite")
    db.execute("""CREATE TABLE IF NOT EXISTS experiments(
        fingerprint TEXT PRIMARY KEY, label TEXT, run TEXT, verdict TEXT, evidence TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sources(
        ref TEXT, fingerprint TEXT, PRIMARY KEY(ref,fingerprint))""")
    return db


def signature(label, skill, model):
    return digest(
        json.dumps(
            [
                PROTOCOL,
                label,
                SUMMARIES[label],
                skill,
                model,
                DISPLAY if label == LABEL else EXTRA,
                FOCUS,
                jev.MODEL,
            ],
            sort_keys=True,
        )
    )


def remember(db, identity, label, run, hits):
    result = json.loads((run / "outcome.json").read_text())
    report = json.loads((run / "report.json").read_text())
    decision = result["outcome"]
    if decision != report.get("holdout", report.get("validation", {})).get("outcome"):
        raise ValueError("Summary does not match assessment")
    if decision == "inconclusive":
        return decision
    if (
        decision not in {"reject", "keep_baseline", "review"}
        or "validation" not in report
    ):
        raise ValueError("Incomplete result")
    if decision in {"review", "keep_baseline"} and "holdout" not in report:
        raise ValueError("Missing holdout")
    with db:
        db.execute(
            "INSERT INTO experiments VALUES(?,?,?,?,?)",
            (
                identity,
                label,
                run.name,
                decision,
                digest(json.dumps(report, sort_keys=True)),
            ),
        )
        db.executemany(
            "INSERT OR IGNORE INTO sources VALUES(?,?)", [(k, identity) for k in hits]
        )
    return decision


def prior_focus(db, root, label, plan):
    """Only carry over verified *training* failures. Never read holdout as training input."""
    old = db.execute(
        "SELECT run FROM experiments WHERE label=? ORDER BY rowid DESC LIMIT 1",
        (label,),
    ).fetchone()
    if not old:
        return
    if Path(old[0]).name != old[0] or old[0] in (".", ".."):
        raise ValueError("Invalid prior run")
    issues = root / old[0] / "issues.json"
    if not issues.is_file():
        return
    focus = set()
    for group in json.loads(issues.read_text())["issues"]:
        kind = group["group"].partition("/")[0]
        if kind not in {"bad_evidence", "false_alarm", "miss"}:
            continue
        if any(
            e["sample"] in plan["suite"]["opt"] and e["role"] == "baseline"
            for e in group["events"]
        ):
            focus.add("evidence" if kind == "bad_evidence" else plan["focus"][0])
    if focus:
        plan["prior_training_focus"] = sorted(focus)
        plan["focus"] = sorted(focus.union(plan["focus"]))


def cycle(root, hits, skill, model, execute_online=False):
    root = private(root)
    with closing(memory(root)) as db:
        for label, summary in SUMMARIES.items():
            selected = {k: v for k, v in hits.items() if v["topic"] == label}
            if not selected:
                continue
            identity = signature(label, skill, model)
            previous = db.execute(
                "SELECT run,verdict,evidence FROM experiments WHERE fingerprint=?",
                (identity,),
            ).fetchone()
            if previous:
                if Path(previous[0]).name != previous[0] or previous[0] in (".", ".."):
                    raise ValueError("Invalid run")
                path = root / previous[0] / "report.json"
                if (
                    not path.is_file()
                    or digest(json.dumps(json.loads(path.read_text()), sort_keys=True))
                    != previous[2]
                ):
                    raise ValueError("Prior report missing or changed")
                with db:
                    db.executemany(
                        "INSERT OR IGNORE INTO sources VALUES(?,?)",
                        [(k, identity) for k in selected],
                    )
                print(label, "reuse", previous[:2])
                continue
            print(label, len(selected), summary, flush=True)
            if not execute_online:
                continue

            source = dict(hits=selected, classification=jev.predict(label, jev.token()))
            if source["classification"]["choice"] != "verification":
                write(root / (identity + ".skipped.json"), source)
                print(label, "not verified; skipped")
                continue
            plan = plan_for(source)
            prior_focus(db, root, label, plan)
            run = root / uuid.uuid4().hex
            write(root / (run.name + ".source.json"), source)
            execute(plan, run, skill, model)
            print(label, run.name, remember(db, identity, label, run, selected))


def status(root):
    with closing(memory(private(root))) as db:
        for label, run, verdict, count in db.execute("""
            SELECT e.label,e.run,e.verdict,count(s.ref)
            FROM experiments e LEFT JOIN sources s ON e.fingerprint=s.fingerprint
            GROUP BY e.fingerprint ORDER BY e.rowid"""):
            print(label, run, verdict, "sources", count)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["preview", "run", "status"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--days", type=int, choices=range(1, 8))
    parser.add_argument("--exclude", action="append", type=uuid.UUID, default=[])
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--approve")
    args = parser.parse_args()
    if args.action == "status":
        status(args.root)
        return
    if not (args.days and args.skill and args.model):
        parser.error("Specify --days, --skill and --model")
    excluded = {str(x) for x in args.exclude}
    if os.getenv("CODEX_THREAD_ID"):
        excluded.add(str(uuid.UUID(os.environ["CODEX_THREAD_ID"])))
    if not excluded:
        parser.error("Provide --exclude with your thread UUID")
    hits = discover(Path.home() / ".codex/sessions", args.days, excluded)
    if not hits:
        print("No supported tasks; no provider calls")
        return
    skill = snapshot(args.skill)
    token = digest(
        json.dumps(
            [hits, [signature(label, skill, args.model) for label in SUMMARIES]],
            sort_keys=True,
        )
    )
    if args.action == "preview":
        print(skill)
        for label in {v["topic"] for v in hits.values()}:
            print(
                label, SUMMARIES[label], sum(h["topic"] == label for h in hits.values())
            )
        print(token)
        return
    if token != args.approve:
        parser.error("Review current preview and supply --approve")
    cycle(args.root, hits, skill, args.model, True)


if __name__ == "__main__":
    main()
