"""Build diagnostic tasks from evidence. No domain or fixture registry."""

import json
import re
from difflib import SequenceMatcher
from history import fingerprint
from local import FIELDS, screen


def serial(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def state(row, item):
    # Recheck the allowlist even if a cached extraction was modified.
    summary = screen(item, dict(**row["summary"], relation=row["relation"]))["summary"]
    return serial({k: summary[k] for k in FIELDS})


def contract(target, skill):
    """Freeze the baseline's remit. A proposed edit cannot change its own rubric."""
    header, sep, body = skill.removeprefix("---\n").partition("\n---\n")
    name = re.search(r"(?m)^name: *([a-zA-Z0-9_-]+) *$", header)
    description = re.search(r"(?m)^description: *(.+)$", header)
    if not sep or not name or name[1] != target or not description or not body.strip():
        raise ValueError(
            "Provide a matching Skill with a description and responsibilities"
        )
    remit = description[1].strip()
    rules = [remit] + [
        line.strip()
        for line in body.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return dict(
        target=target,
        remit=remit,
        version=fingerprint(skill),
        rules={str(i): rule for i, rule in enumerate(rules)},
    )


def build(row, item, route, role):
    s = {k: row["summary"][k] for k in FIELDS}
    visible = dict(
        goal=s["goal"],
        action=s["action"],
        business_criterion=s["criterion"],
        role={k: role[k] for k in ("target", "remit", "version")},
    )
    return dict(
        id=row["id"],
        source=row["source"],
        topic=fingerprint(s["pattern"]),
        pattern=s["pattern"],
        input=visible,
        rules=role["rules"],
        expected=None,
        evidence_line=row.get("feedback_line"),
        request_line=item["line"],
        route=route,
        status="review",
    )


def split(cases, locks=None):
    """Connected components prevent same-session and near-duplicate leakage."""
    locks = {} if locks is None else locks
    groups = []
    for case in sorted(cases, key=lambda c: c["id"]):

        def related(other):
            return (
                other["source"] == case["source"]
                or other["topic"] == case["topic"]
                or any(
                    SequenceMatcher(None, a, b).ratio() >= 0.78
                    for a, b in (
                        (case["pattern"], other["pattern"]),
                        (case["input"]["goal"], other["input"]["goal"]),
                    )
                )
            )

        matches = [g for g in groups if any(related(o) for o in g)]
        for g in matches:
            groups.remove(g)
        groups.append([case] + [o for g in matches for o in g])
    suite = dict(opt=[], validation=[], holdout=[])
    seen = {}
    for c in cases:
        seen.setdefault(serial(c["input"]), set()).add(c["expected"])
    groups.sort(key=lambda g: min(c["id"] for c in g))
    for group in groups:
        unique = {
            serial(c["input"]): c
            for c in group
            if c["status"] == "eligible" and len(seen[serial(c["input"])]) == 1
        }
        if not unique:
            continue
        keys = {
            key
            for c in group
            for key in (
                c["source"],
                c["topic"],
                fingerprint(c["pattern"]),
                fingerprint(serial(c["input"])),
            )
        }
        prior = {locks[k] for k in keys if k in locks}
        if len(prior) > 1:
            continue
        dest = next(iter(prior)) if prior else min(suite, key=lambda k: len(suite[k]))
        locks.update(dict.fromkeys(keys, dest))
        suite[dest].extend(unique.values())
    return suite


def reviewed(case, item, decision):
    """An explicit independent review binds a decision to this exact observation."""
    if decision["case"] != fingerprint(serial(case["input"])) or decision[
        "expected"
    ] not in ("ok", "miss"):
        raise ValueError("Review changed or stale")
    if (
        decision["line"] not in [item["line"], item.get("feedback_line")]
        or not decision["line"]
    ):
        raise ValueError("Review needs the original request or feedback line")
    rule = decision.get("rule")
    if not isinstance(rule, str) or rule not in case["rules"]:
        raise ValueError("Review must cite an applicable baseline responsibility")
    return dict(
        case,
        review_rule=rule,
        status="eligible",
        expected=decision["expected"],
        evidence_line=decision["line"],
        reviewed=True,
    )
