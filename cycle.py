"""Manual seven-day optimization and rollback."""

import argparse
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
    from stream import run
    from integrate import integrate

    parser = argparse.ArgumentParser(
        description="Run a seven-day offline Harness² task stream without changing installed Skills."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "Library/Application Support/AgentLab/weekly",
    )
    parser.add_argument("--skill", required=True, help="Skill name or SKILL.md path")
    parser.add_argument("--model", default="gpt-6.3-astra")
    parser.add_argument("--round", default="1")
    parser.add_argument("--exclude", action="append", default=[])
    mode = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--stream-only", action="store_true", help="Skip the final integration task"
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Compatibility option. Stream runs never install.",
    )
    mode.add_argument("--baseline-backup", metavar="TRIAL")
    mode.add_argument(
        "--integrate",
        metavar="STREAM",
        help="Synthesize one candidate from saved tasks without replay",
    )
    mode.add_argument("--rollback", metavar="TRIAL")
    args = parser.parse_args()
    os.umask(0o077)
    root = private(args.root)
    path = resolve_skill(args.skill)
    if args.stream_only and (args.integrate or args.rollback):
        parser.error("--stream-only requires a conversation stream")
    if args.rollback and args.preview:
        parser.error("Cannot roll back in preview")
    if args.rollback:
        if not re.fullmatch("[a-f0-9]{64}", args.rollback):
            parser.error("Invalid trial identifier")
        from rollback import rollback

        print(rollback(path, root / args.rollback))
        return
    if args.integrate:
        print(integrate(root, path.parent.name, args.integrate, args.model, args.round))
        return
    exclusions = root / "excluded-threads.txt"
    saved = exclusions.read_text().split() if exclusions.is_file() else []
    excluded = set(filter(None, saved + args.exclude + [os.getenv("CODEX_THREAD_ID")]))
    if not excluded:
        parser.error(
            "Supply --exclude THREAD or use excluded-threads.txt in the private run directory"
        )
    skill = path.read_bytes().decode()
    if args.baseline_backup:
        if not re.fullmatch("[a-f0-9]{64}", args.baseline_backup):
            parser.error("Invalid backup trial")
        folder = root / args.baseline_backup
        report = json.loads((folder / "report.json").read_text())
        skill = (folder / "backup.md").read_bytes().decode()
        if report["path"] != str(path) or report["base"] != digest(skill):
            parser.error("Backup mismatch")
    tasks = dict(collect(Path.home() / ".codex/sessions", excluded, path.parent.name))
    folder = run(root, path.parent.name, skill, args.model, tasks, args.round)
    print(folder)
    if not args.stream_only:
        print(integrate(root, path.parent.name, folder.name, args.model, args.round))


if __name__ == "__main__":
    main()
