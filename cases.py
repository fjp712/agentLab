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


def related_to_previous(case, other):
    return any(
        SequenceMatcher(None, a, b).ratio() >= 0.78
        for a, b in (
            (case["pattern"], other["pattern"]),
            (case["input"]["goal"], other["goal"]),
        )
    )


def split(cases, locks=None, *, destinations=("opt", "validation", "holdout")):
    """Connected components prevent same-session and near-duplicate leakage."""
    locks = {} if locks is None else locks
    # Match anonymous near-duplicates even if their original session has aged out.
    prior_examples = locks.get("_examples", {})
    groups = []
    for case in sorted(cases, key=lambda c: c["id"]):

        def related(other):
            return (
                other["source"] == case["source"]
                or other["topic"] == case["topic"]
                or related_to_previous(
                    case, dict(goal=other["input"]["goal"], pattern=other["pattern"])
                )
            )

        matches = [g for g in groups if any(related(o) for o in g)]
        for g in matches:
            groups.remove(g)
        groups.append([case] + [o for g in matches for o in g])
    suite = dict(opt=[], validation=[], holdout=[])
    seen = {}
    for c in cases:
        seen.setdefault(serial(c.get("prefix", c["input"])), set()).add(
            serial(c["expected"])
        )
    groups.sort(key=lambda g: min(c["id"] for c in g))
    for group in groups:
        unique = {
            serial(c.get("prefix", c["input"])): c
            for c in group
            if c["status"] == "eligible"
            and len(seen[serial(c.get("prefix", c["input"]))]) == 1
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
                fingerprint(serial(c.get("prefix", c["input"]))),
            )
        }
        prior = {locks[k] for k in keys if k in locks}
        for sample in prior_examples.values():
            if any(related_to_previous(c, sample) for c in group):
                prior.add(sample["partition"])
        if len(prior) > 1:
            continue
        dest = (
            next(iter(prior))
            if prior
            else min(destinations, key=lambda k: len(suite[k]))
        )
        locks.update(dict.fromkeys(keys, dest))
        for c in group:
            locks.setdefault("_examples", {})[c["id"]] = dict(
                partition=dest, goal=c["input"]["goal"], pattern=c["pattern"]
            )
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


def freeze(row, item, role):
    """Keep the independently extracted prefix separate from all later observations."""
    case = build(row, item, None, role)
    case["prefix"] = {"goal": case["input"]["goal"]}
    case["binding"] = fingerprint(
        serial(
            [
                case["id"],
                case["input"],
                row["summary"],
                row.get("selected"),
                row.get("proposal"),
                row.get("feedback_line"),
            ]
        )
    )
    case["gap"] = row.get("gap", "model_unknown")
    case["suggested_rule"] = row.get("duty")
    return case


def certify(case, item, decision, *, external=True):
    """A local reviewer attests applicability and the factual rubric, never model votes."""
    from local import safe, present

    if (
        decision.get("case") != case["binding"]
        or decision.get("rule") not in case["rules"]
    ):
        raise ValueError("stale role, observation or rule")
    if decision.get("independent") is not True or decision.get("same_task") is not True:
        raise ValueError("independent same-task review required")
    if (
        case["prefix"]["goal"].strip().lower() in ("未知", "unknown")
        or case["gap"] == "not_applicable"
    ):
        raise ValueError("missing task or inapplicable role")
    lines = decision["lines"]
    if not isinstance(lines, list) or not all(type(n) is int for n in lines):
        raise ValueError("invalid line references")
    allowed = {e["line"] for e in item["evidence"] if e["text"] or e["images"]}
    if case.get("evidence_line") and case["evidence_line"] == item.get("next_line"):
        allowed.add(case["evidence_line"])
    if not lines or not set(lines) <= allowed or item["interrupted"] or item["gaps"]:
        raise ValueError("missing independent historical evidence")
    if not all(
        (safe if external else present)(decision[k])
        and decision[k] not in ("未知", "unknown")
        for k in ("facts", "criterion")
    ):
        raise ValueError("review anonymous facts and criterion")
    rubric = {k: decision[k] for k in ("facts", "criterion", "rule")}
    return dict(
        case,
        review_rule=decision["rule"],
        expected=rubric,
        status="eligible",
        lines=lines,
        gap=None,
    )
