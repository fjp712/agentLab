"""Public synthetic fixtures. Only the input column is included in executor calls."""

import json

CATALOG = {}


def group(split, name, field, expected, changed):
    for suffix, permitted, present, actual, defect in [
        ("absent", True, False, None, "missing"),
        ("value", True, True, changed, "mismatch"),
        ("correct", True, True, expected, "ok"),
        ("hidden", False, False, None, "ok"),
        ("exposed", False, True, expected, "exposed"),
    ]:
        key = f"{name}-{len(CATALOG) + 1:02}"
        CATALOG[key] = dict(
            split=split,
            topic=suffix,
            expected=defect,
            input=dict(
                field=field,
                reference=expected,
                allowed=permitted,
                detail={field: actual} if present else {},
            ),
        )


group("opt", "inventory", "quantity", 4, 0)
group("validation", "shipping", "expedited", False, True)
group("holdout", "billing", "amount", 0, "0")
group("holdout", "profile", "alias", "", None)


def sample_ids(split):
    return [key for key, item in CATALOG.items() if item["split"] == split]


def inputs(ids, catalog=None):
    catalog = ALL if catalog is None else catalog
    return {key: catalog[key]["input"] for key in ids}


def grade(key, answer, catalog=None):
    case = (ALL if catalog is None else catalog)[key]
    if not isinstance(answer, dict) or answer.get("verdict") not in (
        "ok",
        "missing",
        "mismatch",
        "exposed",
    ):
        return "invalid_output"
    if answer["verdict"] != case["expected"]:
        return "false_alarm" if case["expected"] == "ok" else "miss"
    if json.dumps(answer.get("evidence"), sort_keys=True) != json.dumps(
        case["input"]["detail"], sort_keys=True
    ):
        return "bad_evidence"
    return "pass"


# Keep the original catalog immutable for historical P0/P1 fingerprints.
EXTRA = {}


def _bundle(split, prefix, field, value, changed):
    for n, (topic, allowed, detail, expected) in enumerate(
        [
            ("value", True, {field: changed}, "mismatch"),
            ("hidden", False, {}, "ok"),
            ("correct", True, {field: value}, "ok"),
            ("exposed", False, {field: None}, "exposed"),
            ("absent", True, {}, "missing"),
        ]
    ):
        EXTRA[f"{prefix}-{n}"] = dict(
            split=split,
            topic=topic,
            expected=expected,
            input=dict(
                field=field,
                reference=value,
                allowed=allowed,
                detail={**detail, field + "Label": "visible"},
            ),
        )


_bundle("opt", "pack", "units", 0, False)
_bundle("validation", "parcel", "code", "001", "1")
_bundle("holdout", "batch", "flags", [False, 0], [0, False])
_bundle("holdout", "catalog", "options", {"active": False}, {"active": 0})
ALL = {**CATALOG, **EXTRA}


def catalog_for(ids):
    return (
        ALL
        if any(k in DISPLAY for k in ids)
        else PREVIOUS
        if any(k in EXTRA for k in ids)
        else CATALOG
    )


# Generic display-rule regression fixtures. The source text never enters the catalog.
PREVIOUS = ALL
DISPLAY = {}
for split, entries in {
    "opt": [
        ("2.1%", "-2.1%", True),
        ("7%", "7%", False),
        ("9%", "−9%", True),
        ("4%", "4%", False),
    ],
    "validation": [
        ("8.5%", "8.5%", False),
        ("3%", "- 3%", True),
        ("6.1%", "−6.1%", True),
        ("2%", "2%", False),
    ],
    "holdout": [
        ("0.02%", "−0.02%", True),
        ("1.5%", "1.5%", False),
        ("14%", "14%", False),
        ("1.21%", "-1.21%", True),
        ("3.9%", "3.9%", False),
        ("12%", "－12%", True),
    ],
}.items():
    for i, (magnitude, shown, invalid) in enumerate(entries):
        key = f"direction-{split}-{i}"
        DISPLAY[key] = dict(
            split=split,
            topic="value" if invalid else "correct",
            expected="mismatch" if invalid else "ok",
            input=dict(
                magnitude=magnitude, detail={"direction": "↓", "display": shown}
            ),
        )
ALL = {**PREVIOUS, **DISPLAY}
