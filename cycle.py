"""One entry point for private discovery, routing and offline/online experiments."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from history import scan, fingerprint
from cases import contract, reviewed, build, split, state, serial
from strata import desktop
from local import collect, cluster
from reconstruct import inspect_revision
from replay import digest, experiment, write
import jev


def private(path):
    root = path.expanduser().resolve()
    if any((p / ".git").exists() for p in [root, *root.parents]):
        raise ValueError("Choose a private directory outside Git")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid():
        raise ValueError("Expected owner-only directory")
    return root


def prepare(root, items, target, repo=None):
    index = {}
    for item in items:
        path = root / "drafts" / (item["id"] + ".json")
        if not path.exists():
            continue
        row = json.loads(path.read_text())
        if row["id"] != item["id"] or row["source"] != item["source"]:
            raise ValueError("source mismatch")
        if not row.get("summary"):
            continue
        if repo:
            evidence = root / (
                item["id"] + "-" + fingerprint(str(repo)) + ".environment.json"
            )
            if not evidence.exists():
                try:
                    detail = inspect_revision(repo, item)
                except (OSError, subprocess.SubprocessError, ValueError):
                    detail = {"unverified": "checkout or check failed"}
                write(evidence, detail)
        summary = state(row, item)
        index[item["id"]] = (row, item, summary)
    outgoing = sorted(set(s for _, _, s in index.values()))
    write(root / "preview.json", [json.loads(s) for s in outgoing])
    return index, digest(serial([target, outgoing]))


def cluster_index(root, index, cfg):
    patterns = sorted({row["summary"]["pattern"] for row, _, _ in index.values()})
    path = root / "clusters.json"
    groups = json.loads(path.read_text()) if path.exists() else []
    if sorted(p for group in groups for p in group) != patterns:
        if not cfg:
            raise ValueError("Build local clusters first")
        groups = cluster(cfg, patterns)
        write(path, groups)
    return {p: fingerprint(serial(sorted(group))) for group in groups for p in group}


def route(root, index, topics, role):
    folder = private(root / "routes")
    cases = []
    for row, item, summary in index.values():
        path = folder / (fingerprint(summary) + ".json")
        if not path.exists():
            write(path, jev.predict(summary, jev.token()))
        raw = json.loads(path.read_text())
        decision = jev.parse(
            dict(model=raw["model"], answers=dict(route=dict(raw, type="choice")))
        )
        if role is None:
            cases.append(dict(id=row["id"], route=decision))
            continue
        case = build(row, item, decision, role)
        case["topic"] = topics[case["pattern"]]
        case["binding"] = fingerprint(serial(case["input"]))
        review = root / "reviews" / role["version"] / (case["id"] + ".json")
        if review.exists():
            case = reviewed(case, item, json.loads(review.read_text()))
        cases.append(case)
    if role:
        write(root / ("cases-" + role["version"] + ".json"), cases)
    else:
        write(root / "classifications.json", cases)
    return cases


def run(root, cases, skill, model, target):
    registry = root / ("partitions-" + fingerprint(target) + ".json")
    locks = json.loads(registry.read_text()) if registry.exists() else {}
    suite = split(cases, locks)
    write(registry, locks)
    if not any(suite.values()):
        # Diagnostic only. Never train or claim improvement on unknown outcomes.
        suite = {
            "diagnostic": list(
                {
                    serial(c["input"]): dict(c, expected=None, status="review")
                    for c in cases
                }.values()
            )
        }
    # Cluster descriptions and model probabilities are not part of a replay task.
    identity = digest(
        serial(
            [
                target,
                {
                    k: [
                        (c["id"], c["input"], c["expected"], c.get("review_rule"))
                        for c in v
                    ]
                    for k, v in suite.items()
                },
                digest(skill),
                model,
            ]
        )
    )
    folder = root / identity
    if (folder / "report.json").is_file():
        return json.loads((folder / "report.json").read_text())
    if folder.exists():
        raise RuntimeError("Incomplete run; inspect before retrying")
    return experiment(folder, suite, skill, model)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument(
        "--session",
        action="append",
        default=[],
        help="Exact rollout file within the authorized window, regardless of skill reference",
    )
    parser.add_argument("--target", required=True, help="Skill folder name")
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--desktop", nargs="?", const="app-1", metavar="PROFILE")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--approve")
    parser.add_argument("--skill", type=Path, help="Reviewed anonymous snapshot only")
    parser.add_argument("--model")
    args = parser.parse_args()
    os.umask(0o077)
    root = private(args.root)
    if bool(args.model) != bool(args.skill):
        parser.error("Use --model and --skill together")
    if args.approve and args.desktop:
        parser.error("Finish local extraction before approval")
    rows = list(
        scan(
            Path.home() / ".codex/sessions",
            args.exclude + [os.getenv("CODEX_THREAD_ID")],
            args.days,
        )
    )
    selected = {fingerprint(Path(s).name) for s in args.session}
    if selected - {r["source"] for r in rows}:
        parser.error("No matching permitted session")
    eligible = [
        r
        for r in rows
        if r["answer"]
        and (r["source"] in selected if selected else args.target in r["skills"])
    ]
    eligible.sort(key=lambda r: not r["feedback"])
    print("Scanned", len(rows), "selected turns with answers", len(eligible))
    cfg = None
    if args.desktop:
        cfg = desktop(args.desktop, root)
        collect(eligible, cfg, root / "drafts", args.limit)
    index, approval = prepare(
        root, eligible, args.target, args.repo.resolve() if args.repo else None
    )
    topics = cluster_index(root, index, cfg)
    skill = args.skill.read_text() if args.skill else ""
    if skill and not re.search(
        r"(?m)^name: *" + re.escape(args.target) + r" *$", skill
    ):
        parser.error("Skill does not match target")
    if skill and re.search(
        r"https?://|/Users/|(?:\d+\.){3}\d+|(?:密码|token|password|secret)\s*[:=]",
        skill,
        re.I,
    ):
        parser.error("Sanitize the skill snapshot")
    role = contract(args.target, skill) if skill else None
    if role:
        write(root / ("role-" + role["version"] + ".json"), role)
    token = digest(serial(["role-v1", approval, digest(skill), args.model]))
    print(
        "Drafts",
        len(index),
        "Review preview.json and skill before using --approve",
        token,
    )
    if not args.approve:
        return
    if token != args.approve or not index:
        parser.error("Preview changed or empty")
    cases = route(root, index, topics, role)
    if not role:
        return
    print("Independent partitions", {k: len(v) for k, v in split(cases).items()})
    if skill:
        print(run(root, cases, skill, args.model, args.target)["outcome"])


if __name__ == "__main__":
    main()
