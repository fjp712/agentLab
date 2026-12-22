"""One entry point for private discovery, routing and offline/online experiments."""

import argparse
import json
import os
import re

from pathlib import Path
from history import scan, fingerprint
from cases import contract, certify, freeze, split, state, serial
from strata import desktop
from ledger import experience
from local import collect, cluster, export_summary, ExportBlocked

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


def prepare(root, items, target, role=None, *, external=False, cfg=None):
    version = role["version"] if role else "discovery"
    index = {}
    rejected = {}
    for item in items:
        name = item["id"] + ".json"
        path = root / "local" / "drafts" / version / name
        if not path.exists():
            continue
        row = json.loads(path.read_text())
        if row["id"] != item["id"] or row["source"] != item["source"]:
            raise ValueError("source mismatch")
        if not row.get("summary"):
            continue
        if external:
            copy = private(root / "exports" / version) / name
            binding = digest(serial(row))
            try:
                saved = json.loads(copy.read_text()) if copy.exists() else {}
                if saved.get("binding") != binding:
                    if cfg is None:
                        rejected[item["id"]] = "needs export preparation"
                        continue
                    saved = dict(
                        binding=binding, summary=export_summary(cfg, item, row)
                    )
                    write(copy, saved)
                row = dict(row, summary=saved["summary"])
                summary = state(row, item)
            except ExportBlocked as exc:
                rejected[item["id"]] = dict(field=exc.field, reason=exc.reason)
                continue
            except (
                ValueError,
                KeyError,
                TypeError,
                RuntimeError,
                OSError,
                AttributeError,
                IndexError,
            ) as exc:
                rejected[item["id"]] = type(exc).__name__
                continue
        else:
            summary = serial(row["summary"])
        index[item["id"]] = (row, item, summary)
    outgoing = sorted(set(s for _, _, s in index.values()))
    folder = root if external else root / "local"
    if external:
        write(folder / "export-blocked.json", rejected)
    write(folder / "preview.json", [json.loads(s) for s in outgoing])
    return index, digest(serial([target, outgoing]))


def cluster_index(root, index, cfg):
    patterns = sorted({row["summary"]["pattern"] for row, _, _ in index.values()})
    path = root / "clusters.json"
    groups = json.loads(path.read_text()) if path.exists() else []
    if sorted(p for group in groups for p in group) != patterns:
        if cfg is None:
            raise ValueError("Build local clusters first")
        groups = cluster(cfg, patterns)
        write(path, groups)
    return {p: fingerprint(serial(sorted(group))) for group in groups for p in group}


def route(root, index, topics, role, classify=False):
    folder = private(root / "routes")
    cases = []
    for row, item, summary in index.values():
        decision = None
        if classify:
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
        case = dict(row["_case"], route=decision)
        case["topic"] = topics[case["pattern"]]
        cases.append(case)
    if role:
        write(root / ("cases-" + role["version"] + ".json"), cases)
    else:
        write(root / "classifications.json", cases)
    return cases


def run(root, cases, skill, model, target, iteration="1"):
    registry = root / ("partitions-" + fingerprint(target) + ".json")
    locks = json.loads(registry.read_text()) if registry.exists() else {}
    suite = split(cases, locks)
    write(registry, locks)
    print("Independent partitions", {k: len(v) for k, v in suite.items()})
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
                "blind-v2",
                iteration,
                target,
                {
                    k: [
                        (
                            c["id"],
                            c["input"],
                            c["expected"],
                            c.get("review_rule"),
                            c.get("lines"),
                            c["topic"],
                        )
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
    parser.add_argument("--round", default="1")
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument("--jev", action="store_true")
    parser.add_argument("--prepare-export", action="store_true")
    parser.add_argument(
        "--export-skill", type=Path, help="Anonymous copy for external evaluation"
    )
    parser.add_argument("--approve")
    parser.add_argument("--skill", type=Path, help="Local Skill copy")
    parser.add_argument("--model")
    args = parser.parse_args()
    os.umask(0o077)
    root = private(args.root)
    external = bool(args.prepare_export or args.approve)
    if args.prepare_export and not args.desktop:
        parser.error("Use desktop Strata to prepare export")
    if external and args.skill and not args.export_skill:
        parser.error("Provide --export-skill with a reviewed anonymous copy")
    if external and bool(args.model) != bool(args.skill):
        parser.error("Use --model and --skill together")
    if args.approve and args.desktop:
        parser.error("Finish local extraction before approval")
    if len(set(filter(None, args.exclude + [os.getenv("CODEX_THREAD_ID")]))) < 2:
        parser.error("Explicitly exclude the source session")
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
        and r["request"]
        and (r["source"] in selected if selected else args.target in r["skills"])
    ]
    eligible.sort(key=lambda r: not r.get("next_line"))
    write(
        root / "boundaries.json",
        [
            dict(
                source=r["source"],
                line=r["line"],
                state="interrupted"
                if r["interrupted"]
                else "final"
                if r["answer"] and r["request"]
                else "history_missing",
                gaps=r["gaps"],
            )
            for r in rows
            if r["source"] in selected or (not selected and args.target in r["skills"])
        ],
    )
    print("Scanned", len(rows), "selected turns with answers", len(eligible))
    skill = args.skill.read_text() if args.skill else ""
    if skill and not re.search(
        r"(?m)^name: *" + re.escape(args.target) + r" *$", skill
    ):
        parser.error("Skill does not match target")
    local_role = contract(args.target, skill) if skill else None
    if external and local_role:
        skill = args.export_skill.read_text()
    if (
        skill
        and external
        and re.search(
            r"https?://|/Users/|(?:\d+\.){3}\d+|(?:密码|token|password|secret)\s*[:=]",
            skill,
            re.I,
        )
    ):
        parser.error("Sanitize the skill snapshot")
    role = contract(args.target, skill) if skill else None
    local = private(root / "local")
    folder = root if external else local
    if role:
        write(folder / ("role-" + role["version"] + ".json"), role)
    cfg = desktop(args.desktop, local) if args.desktop else None
    if cfg and not external:
        cfg["evidence"] = not args.summary_only
        collect(
            eligible,
            cfg,
            local / "drafts" / (role["version"] if role else "discovery"),
            args.limit,
            role,
        )
    index, approval = prepare(
        root, eligible, args.target, local_role, external=external, cfg=cfg
    )
    topics = cluster_index(folder, index, cfg)
    previews = []
    if role:
        for row, item, _ in index.values():
            case = freeze(row, item, role)
            review = folder / "reviews" / role["version"] / (case["id"] + ".json")
            if review.exists():
                case = certify(
                    case, item, json.loads(review.read_text()), external=external
                )
            case["topic"] = topics[case["pattern"]]
            row["_case"] = case
            previews.append(case)
        write(folder / "review-preview.json", previews)
    if not external:
        print("Local drafts", len(index), "groups", len(set(topics.values())))
        return
    registry = root / ("partitions-" + fingerprint(args.target) + ".json")
    locks = json.loads(registry.read_text()) if registry.exists() else {}
    planned = split(previews, locks)
    memory = experience(root, skill, planned["opt"]) if planned["opt"] else []
    write(root / "experience-preview.json", memory)
    token = digest(
        serial(
            [
                "separate-export-v1",
                approval,
                memory,
                locks,
                previews,
                topics,
                digest(skill),
                args.model,
                args.round,
                args.jev,
            ]
        )
    )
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
    cases = route(root, index, topics, role, args.jev)
    if not role:
        return

    if skill:
        print(run(root, cases, skill, args.model, args.target, args.round)["outcome"])


if __name__ == "__main__":
    main()
