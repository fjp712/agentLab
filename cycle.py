"""Manual optimization and rollback."""

import argparse
from datetime import date
import os
import re

from pathlib import Path
from conversations import collect, digest
import json


def private(path):
    root = path.expanduser().resolve()
    if any((p / ".git").exists() for p in [root, *root.parents]):
        raise ValueError("Choose a private directory outside Git")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid():
        raise ValueError("Expected owner-only directory")
    return root


def resolve_skill(value):
    path = Path(value).expanduser()
    if len(path.parts) == 1 and not path.is_absolute():
        if not re.fullmatch("[a-zA-Z0-9_-]+", value):
            raise ValueError("Invalid Skill name")
        choices = [
            Path.home() / base / "skills" / value / "SKILL.md"
            for base in (".codex", ".agents")
        ]
        matches = {p.resolve() for p in choices if p.is_file()}
        if len(matches) != 1:
            raise ValueError("Supply an unambiguous SKILL.md path")
        path = matches.pop()
    if path.is_dir():
        path = path / "SKILL.md"
    if path.name != "SKILL.md" or not path.is_file() or path.is_symlink():
        raise ValueError("Expected an installed SKILL.md")
    return path.resolve()


def main():
    from stream import GLOBAL, frozen, run

    parser = argparse.ArgumentParser(
        description="Run a single offline Harness² task without changing installed files."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "Library/Application Support/AgentLab/weekly",
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument(
        "--agents", nargs="?", const=True, type=Path, metavar="AGENTS.md",
        help="Optimize global rules or a project AGENTS.md using project conversations",
    )
    target.add_argument("--skill", help="Skill name or SKILL.md path")
    parser.add_argument("--model", default="gpt-6.3-astra")
    parser.add_argument("--round", default="1")
    parser.add_argument("--exclude", action="append", default=[])
    mode = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Compatibility option. Stream runs never install.",
    )
    mode.add_argument("--baseline-backup", metavar="TRIAL")
    mode.add_argument(
        "--from-stream",
        metavar="STREAM",
        help="Use frozen baseline and conversation files from a previous stream.",
    )
    mode.add_argument("--rollback", metavar="TRIAL")
    parser.add_argument(
        "--days", type=int, help="Local calendar days including today (default: 7)"
    )
    args = parser.parse_args()
    if args.days is not None:
        if args.days < 1 or args.days > date.today().toordinal():
            parser.error("--days must be a positive calendar window")
        if args.from_stream or args.rollback:
            parser.error("--days applies only to live conversation discovery")
    os.umask(0o077)
    root = private(args.root)
    project = None
    if args.agents:
        if args.rollback or args.baseline_backup or args.from_stream:
            parser.error("Backup, stream and rollback options are Skill-only")
        path = Path.home() / ".codex/AGENTS.md"
        if args.agents is not True:
            path = args.agents.expanduser()
            if path.resolve() != Path.home() / ".codex/AGENTS.md":
                project = path.resolve().parent
        if path.name != "AGENTS.md" or not path.is_file() or path.is_symlink():
            parser.error("Expected a regular AGENTS.md")
    else:
        path = resolve_skill(args.skill)
    if args.rollback and args.preview:
        parser.error("Cannot roll back in preview")
    if args.rollback:
        if not re.fullmatch("[a-f0-9]{64}", args.rollback):
            parser.error("Invalid trial identifier")
        from rollback import rollback

        print(rollback(path, root / args.rollback))
        return
    exclusions = root / "excluded-threads.txt"
    saved = exclusions.read_text().split() if exclusions.is_file() else []
    excluded = set(filter(None, saved + args.exclude + [os.getenv("CODEX_THREAD_ID")]))
    if not excluded:
        parser.error(
            "Supply --exclude THREAD or use excluded-threads.txt in the private run directory"
        )
    domain = GLOBAL if args.agents else path.parent.name
    if project:
        domain = f"project-{digest(str(project))[:24]}.AGENTS.md"
    baseline = path.read_bytes().decode()
    if args.baseline_backup:
        if not re.fullmatch("[a-f0-9]{64}", args.baseline_backup):
            parser.error("Invalid backup trial")
        folder = root / args.baseline_backup
        report = json.loads((folder / "report.json").read_text())
        baseline = (folder / "backup.md").read_bytes().decode()
        if report["path"] != str(path) or report["base"] != digest(baseline):
            parser.error("Backup mismatch")
    if args.from_stream:
        baseline, tasks = frozen(root, args.from_stream, domain, excluded)
    else:
        tasks = dict(
            collect(
                Path.home() / ".codex/sessions",
                excluded,
                None if args.agents else domain,
                days=args.days or 7,
                project=project,
            )
        )
    print(run(root, domain, baseline, args.model, tasks, args.round))


if __name__ == "__main__":
    main()
