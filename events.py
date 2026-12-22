"""Local event index. Never retain arbitrary messages, file paths or model output."""

import json
import re
import sqlite3
from pathlib import Path

KINDS = {
    "pass",
    "unverified",
    "abstain",
    "miss",
    "false_alarm",
    "bad_evidence",
    "timeout",
    "unloaded",
    "invalid_output",
    "tool_use",
    "execution_error",
}
ROLES = {"baseline", "candidate", "general", "domain"}


def ingest(root: Path, catalog: dict):
    """Accept only this experiment's structured event file. Drop all invalid payloads."""
    source = root / "events.jsonl"
    if source.is_symlink() or not source.is_file():
        raise ValueError("Expected a local events.jsonl")
    database = root / "issues.sqlite"
    if database.is_symlink():
        raise ValueError("Invalid index")
    db = sqlite3.connect(database)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS event
                   (trial TEXT, role TEXT, sample TEXT, kind TEXT,
                    PRIMARY KEY(trial, role, sample))""")
        rejected = added = 0
        with db, source.open("rb") as stream:
            for line in stream:
                try:
                    if len(line) > 512:
                        raise ValueError
                    row = json.loads(line)
                    if not isinstance(row, dict) or set(row) != {
                        "trial",
                        "role",
                        "sample",
                        "kind",
                    }:
                        raise ValueError
                    values = [row[k] for k in ("trial", "role", "sample", "kind")]
                    trial, role, sample, kind = values
                    if not (
                        re.fullmatch("[0-9a-f]{32}", trial)
                        and role in ROLES
                        and sample in catalog
                        and kind in KINDS
                    ):
                        raise ValueError
                    n = db.execute(
                        "INSERT OR IGNORE INTO event VALUES (?,?,?,?)", values
                    ).rowcount
                    if (
                        not n
                        and db.execute(
                            "SELECT kind FROM event WHERE trial=? AND role=? AND sample=?",
                            values[:3],
                        ).fetchone()[0]
                        != kind
                    ):
                        raise ValueError
                    added += n
                except (TypeError, ValueError):
                    rejected += 1
        groups = {}
        pending = []
        for trial, role, sample, kind in db.execute(
            "SELECT * FROM event WHERE kind!='pass' ORDER BY kind, sample, trial"
        ):
            if kind == "unverified":
                pending.append(dict(trial=trial, role=role, sample=sample))
                continue
            key = f"{kind}/{catalog[sample]['topic']}"
            groups.setdefault(key, []).append(
                dict(trial=trial, role=role, sample=sample)
            )
        issues = [
            {"group": key, "count": len(items), "events": items}
            for key, items in sorted(groups.items(), key=lambda x: -len(x[1]))
        ]
        return {
            "added": added,
            "rejected": rejected,
            "issues": issues,
            "pending": pending,
        }
    finally:
        db.close()
