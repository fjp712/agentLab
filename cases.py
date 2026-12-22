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


def evidence(item):
    # Conservative independent label. Model agreement alone is never a label.
    msg = item["feedback"].strip()
    if re.search(r"[?？]|是否|是不是|能否|有没有|为什么|怎么|如果|假如", msg):
        return None
    if re.fullmatch(
        r"(?:好的?[，, ]*)?(?:确认通过|验收通过|验证通过|符合预期|问题已解决|已验证没问题|完全正确)[。！! ]*",
        msg,
    ):
        return "confirmed"
    if re.search(
        r"^(?:不对[，,。！! ]|你遗漏了|你漏掉了|你理解错了|还是没有解决|这个问题仍然存在|验证未通过|验收不通过)",
        msg,
    ):
        return "correction"
    return None


def build(row, item, route):
    s = {k: row["summary"][k] for k in FIELDS}
    visible = dict(goal=s["goal"], action=s["action"], criterion=s["criterion"])
    label = evidence(item)
    ok = (
        row["anchored"]
        and label
        and label == row["relation"] == route["choice"]
        and all(v != "未知" for v in visible.values())
        and item["answer"]
    )
    return dict(
        id=row["id"],
        source=row["source"],
        topic=fingerprint(s["pattern"]),
        pattern=s["pattern"],
        input=visible,
        expected=("miss" if label == "correction" else "ok") if ok else None,
        evidence_line=row.get("feedback_line"),
        route=route,
        status="eligible" if ok else "review",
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
    return dict(
        case,
        status="eligible",
        expected=decision["expected"],
        evidence_line=decision["line"],
        reviewed=True,
    )
