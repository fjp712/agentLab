"""Local-only experiment history. No path to an installed Skill."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from replay import digest
from cases import serial


def connect(root):
    db = sqlite3.connect(root / "ledger.sqlite")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS trials(run TEXT PRIMARY KEY, base TEXT, candidate TEXT, outcome TEXT, report TEXT, stamp TEXT);
    CREATE TABLE IF NOT EXISTS errors(base TEXT, topic TEXT, sample TEXT, run TEXT, PRIMARY KEY(base,topic,sample,run));
    CREATE TABLE IF NOT EXISTS lessons(base TEXT, topic TEXT, sample TEXT, edit TEXT, PRIMARY KEY(base,topic,sample,edit));
    CREATE TABLE IF NOT EXISTS versions(id TEXT PRIMARY KEY, body TEXT);
    CREATE TABLE IF NOT EXISTS decisions(run TEXT, action TEXT, actor TEXT, stamp TEXT);
    CREATE TABLE IF NOT EXISTS observations(version TEXT, task TEXT, success INTEGER, tokens INTEGER, stamp TEXT, PRIMARY KEY(version,task));
    """)
    return db


def now():
    return datetime.now(timezone.utc).isoformat()


def experience(root, skill, training):
    with closing(connect(root)) as db:
        rows = []
        for c in training:
            key = (digest(skill), c["topic"])
            count, repeat = db.execute(
                "SELECT count(distinct sample),count(distinct run) FROM errors WHERE base=? AND topic=?",
                key,
            ).fetchone()
            edits = [
                json.loads(x[0])
                for x in db.execute(
                    "SELECT distinct edit FROM lessons WHERE base=? AND topic=? ORDER BY edit",
                    key,
                )
            ]
            rows.append(
                dict(topic=c["topic"], failures=count, rounds=repeat, edits=edits)
            )
        rows = list({r["topic"]: r for r in rows}.values())
        return sorted(rows, key=lambda r: (-r["failures"], -r["rounds"]))


def record(folder, skill, candidate, report, training):
    with closing(connect(folder.parent)) as db, db:
        for body in (skill, candidate):
            db.execute(
                "INSERT OR IGNORE INTO versions VALUES(?,?)", (digest(body), body)
            )
        db.execute(
            "INSERT INTO trials VALUES(?,?,?,?,?,?)",
            (
                folder.name,
                digest(skill),
                digest(candidate),
                report["outcome"],
                serial(report),
                now(),
            ),
        )
        for case in training:
            key = (digest(skill), case["topic"], digest(serial(case["prefix"])))
            if report.get("training", {}).get("baseline", {}).get(case["id"]) == "miss":
                db.execute(
                    "INSERT OR IGNORE INTO errors VALUES (?,?,?,?)", (*key, folder.name)
                )
                if report["training"].get("candidate", {}).get(case["id"]) == "pass":
                    db.execute(
                        "INSERT OR IGNORE INTO lessons VALUES(?,?,?,?)",
                        (*key, serial(report["edits"])),
                    )


def decide(root, run, version, action, actor):
    """Approve/revert only the private experiment copy."""
    with closing(connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        trial = db.execute(
            "SELECT base,candidate,outcome FROM trials WHERE run=?", (run,)
        ).fetchone()
        if not trial:
            raise ValueError("unknown trial")
        base, candidate, outcome = trial
        previous = db.execute(
            "SELECT action FROM decisions WHERE run=? ORDER BY rowid DESC LIMIT 1",
            (run,),
        ).fetchone()
        if (
            outcome != "review"
            or candidate != version
            or not actor.strip()
            or (action, previous)
            not in (("approve", None), ("reject", None), ("rollback", ("approve",)))
        ):
            raise ValueError("invalid decision")
        target = candidate if action == "approve" else base
        body = db.execute("SELECT body FROM versions WHERE id=?", (target,)).fetchone()[
            0
        ]
        if digest(body) != target:
            raise ValueError("snapshot changed")
        db.execute("INSERT INTO decisions VALUES(?,?,?,?)", (run, action, actor, now()))
        return body


def observe(root, version, task, success, tokens):
    if type(success) is not bool or type(tokens) is not int or tokens < 0 or not task:
        raise ValueError("need verified outcome and usage")
    with closing(connect(root)) as db, db:
        if not db.execute("SELECT 1 FROM versions WHERE id=?", (version,)).fetchone():
            raise ValueError("unknown version")
        db.execute(
            "INSERT INTO observations VALUES(?,?,?,?,?)",
            (version, digest(task), success, tokens, now()),
        )


def trends(root):
    with closing(connect(root)) as db:
        return db.execute(
            "SELECT version,substr(stamp,1,10),count(*),avg(success),avg(tokens) FROM observations GROUP BY 1,2 ORDER BY 2"
        ).fetchall()


def paired(root, base, candidate):
    """Compare only independently observed tasks present for both versions."""
    with closing(connect(root)) as db:
        n, quality, cost = db.execute(
            """SELECT count(*),avg(b.success-a.success),avg(b.tokens-a.tokens)
          FROM observations a JOIN observations b USING(task)
          WHERE a.version=? AND b.version=?""",
            (base, candidate),
        ).fetchone()
        return dict(pairs=n, success_delta=quality, token_delta=cost)


def snapshot(root, run):
    """Resolve the private snapshot using the last decision for this run."""
    with closing(connect(root)) as db:
        row = db.execute(
            """SELECT id,body FROM trials JOIN versions ON
            id=CASE WHEN (SELECT action FROM decisions WHERE run=trials.run
                ORDER BY rowid DESC LIMIT 1)='approve' THEN candidate ELSE base END
            WHERE trials.run=?""",
            (run,),
        ).fetchone()
        if not row or digest(row[1]) != row[0]:
            raise ValueError("missing or modified snapshot")
        return row[1]
