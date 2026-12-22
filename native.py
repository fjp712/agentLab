"""Single-task discovery. Independent labels are only read for later evaluation."""

import json
import re
from cases import serial, split
from history import fingerprint
from outbound import task, project, OMIT
from replay import digest, experiment, write


def add_observations(root, skill, item, case):
    path = root / "local" / "drafts" / fingerprint(skill) / (item["id"] + ".json")
    if not path.is_file():
        return
    draft = json.loads(path.read_text())
    if draft.get("id") != item["id"] or draft.get("source") != item["source"]:
        return
    if (
        draft.get("anchored")
        and draft.get("feedback_line")
        and draft["feedback_line"] == item.get("next_line")
        and draft.get("relation") in ("confirmed", "correction")
    ):
        case["history"]["possible_feedback"] = project(draft["summary"]["feedback"])
    proposal = draft.get("proposal") or {}
    if (
        proposal.get("facts")
        and proposal.get("lines")
        and set(proposal["lines"]) <= {e["line"] for e in item["evidence"]}
    ):
        case["history"]["unverified_tool_summary"] = project(proposal["facts"])


def trial(
    root,
    items,
    skill,
    model,
    target,
    iteration="1",
    selected=None,
    evaluate=None,
    reviews=(),
):
    visible = project(skill) + "\n"
    if not re.search(r"(?m)^name: *" + re.escape(target) + r" *$", visible):
        raise ValueError("No usable Skill header after projection")
    registry = root / ("partitions-" + fingerprint(target) + ".json")
    locks = json.loads(registry.read_text()) if registry.exists() else {}
    previous = None
    if evaluate:
        if not re.fullmatch("[0-9a-f]{64}", evaluate):
            raise ValueError("Invalid trial identifier")
        previous = root / evaluate
        report = json.loads((previous / "report.json").read_text())
        if report["outcome"] != "pending_validation" or report["base"] != digest(
            visible
        ):
            raise ValueError("Not a pending candidate for this baseline")
        selected = json.loads((previous / "suite.json").read_text())["opt"][0]["id"]
    for item in items:
        if selected and item["id"] != selected:
            continue
        primary = task(item)
        if primary and split([primary], locks)["opt"]:
            add_observations(root, skill, item, primary)
            break
    else:
        raise ValueError(
            "No eligible task in the current window outside protected splits"
        )
    suite = {"opt": [primary], "validation": [], "holdout": []}
    if previous:
        by_id = {i["id"]: i for i in items}
        labelled = []
        for case in reviews:
            if not case.get("expected") or case["id"] not in by_id:
                continue
            clean = task(by_id[case["id"]])
            if not clean:
                continue
            rule = case["review_rule"]
            expected = {k: project(v) for k, v in case["expected"].items()}
            duty = project(case["rules"][rule])
            if any(not v.replace(OMIT, "").strip() for v in [duty, *expected.values()]):
                continue
            clean.pop("history")
            clean.update(
                expected=expected,
                review_rule=rule,
                rules={rule: duty},
                topic=case["topic"],
                pattern=case["pattern"],
                lines=case["lines"],
            )
            labelled.append(clean)
        # Link the primary's optional cluster to its pre-existing training lock.
        for review in reviews:
            if review["id"] == primary["id"]:
                primary.update(topic=review["topic"], pattern=review["pattern"])
                if not split([primary], locks)["opt"]:
                    raise ValueError("Training task overlaps a protected partition")
        parts = split(labelled, locks, destinations=("validation", "holdout"))
        for verified in parts["opt"]:
            if verified["id"] == primary["id"]:
                primary.update(
                    expected=verified["expected"],
                    rules=verified["rules"],
                    review_rule=verified["review_rule"],
                )
        for name in ("validation", "holdout"):
            if not parts[name]:
                raise ValueError("Independent evidence still needed for " + name)
            suite[name] = parts[name]
    write(registry, locks)
    identity = digest(
        serial(["native-v1", suite, digest(visible), model, iteration, evaluate])
    )
    folder = root / identity
    print("Trial", identity, flush=True)
    if (folder / "report.json").is_file():
        result = json.loads((folder / "report.json").read_text())
    elif folder.exists():
        raise RuntimeError("Incomplete trial. Use another --round after inspection.")
    else:
        result = experiment(folder, suite, visible, model, previous=previous)
    if result.get("candidate") and result["candidate"] != result["base"]:
        # Replay only the selected patch against the private source after inference.
        # Keep this file outside every context tree and never install it.
        from optimize import edit

        try:
            body = edit(skill, result["edits"])
            if digest(project(body) + "\n") != result["candidate"]:
                raise ValueError("projection mismatch")
        except ValueError:
            print(
                "Patch could not be restored exactly. Retained filtered candidate only."
            )
        else:
            local_copy = folder / "candidate.local.md"
            if not local_copy.exists():
                with local_copy.open("x") as stream:
                    stream.write(body)
    return result
