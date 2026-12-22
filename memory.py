"""Keep native library entries outside run_domain's per-stream retention scope."""

import json
import os
import tempfile
import fcntl

from harness2.core.library import Library
from harness2.substrate.codex import CodexSubstrate
from conversations import digest, serial


def library(root, target):
    return Library(root, target, CodexSubstrate().surface())


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        f.write(serial(data))
    os.replace(f.name, path)


def snapshot(root, target, folder, current):
    path = folder / "prior.json"
    if not path.exists():
        memory = root / "memory" / digest(target) / "entries.json"
        entries = json.loads(memory.read_text()) if memory.exists() else {}
        atomic_json(path, {key: v for key, v in entries.items() if key not in current})
    return json.loads(path.read_text())


def remember(root, target, folder, keys):
    source = library(folder / "library/seq", target)
    updates = {}
    for key in keys:
        if not source.entry_dir(key).is_dir():
            continue
        record = json.loads(
            (folder / "runs/sessions-cx-agg1" / key / "summary.json").read_text()
        )
        sel = record["selections"]["seq"]
        if record["status"] != "ok" or not sel["experience"]:
            continue
        updates[key] = dict(
            harness=source.tree_of(key),
            experience=sel["experience"],
            why=sel["why"],
            label=sel["chosen_label"],
            run_id=sel["chosen_run_id"],
            origin=folder.name,
        )
    if not updates:
        return
    directory = root / "memory" / digest(target)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / "entries.json"
        entries = json.loads(path.read_text()) if path.exists() else {}
        for key, value in updates.items():
            entries.setdefault(key, value)
        atomic_json(path, entries)


def seeded_stream(root, folder, adapter, prop):
    from harness2.core.schedule import run_task

    keys = adapter.tasks()
    target = adapter.target
    prior = snapshot(root, target, folder, keys)
    lib = library(folder / "library/seq", target)
    lib.retain(list(prior))
    for key, value in prior.items():
        lib.add(key, **{k: v for k, v in value.items() if k != "origin"})
    rows = []
    for key in keys:
        before = len(lib.entries())
        result = run_task(
            key,
            1,
            adapter=adapter,
            prop=prop,
            runs_root=adapter.spec.runs_root,
            library=lib,
            modes=("seq",),
        )
        rows.append(
            dict(task=key, status=result.status, library_entries_before={"seq": before})
        )
        print(target, len(rows), "/", len(keys), result.status, flush=True)
        if result.status not in ("ok", "skipped"):
            break
    done = sum(row["status"] in ("ok", "skipped") for row in rows)
    return dict(
        domain=target,
        n_tasks=len(keys),
        tasks=rows,
        done=done,
        failed=len(keys) - done,
        prior=list(prior),
    )
