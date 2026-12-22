"""Seven-day active and archived Codex rollout discovery."""

import re
import hashlib


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def sessions(base, day, excluded):
    folders = [base / day.strftime("%Y/%m/%d")]
    if base.name == "sessions":
        folders.append(base.parent / "archived_sessions")
    paths = {}
    for folder in folders:
        if folder.resolve() != folder or not folder.is_dir():
            continue
        for path in folder.glob(f"rollout-{day.isoformat()}T*.jsonl"):
            paths.setdefault(path.name, path)
    for name, path in sorted(paths.items()):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        if not re.fullmatch(
            r"rollout-" + day.isoformat() + r"T\d\d-\d\d-\d\d-[a-f0-9-]{36}\.jsonl",
            name,
        ):
            continue
        if any(x in name for x in excluded):
            continue
        yield fingerprint(name), path
