"""On-demand, offline analysis of a bounded Codex session window (Python 3.12)."""

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from history_signals import detect

FORMAT = 2
POLICIES = {
    "scope": (
        "AGENTS.md",
        "用户纠正任务范围，上一轮理解与当前要求有差异。",
        "复述更正后的目标，撤销冲突假设，缺关键定义时先询问。",
        "realign",
    ),
    "verification": (
        "Skill / verify-implementation",
        "用户提醒验收遗漏或结果仍不符合预期。",
        "把遗漏项转成检查点，给出可观察证据，缺证据标记未验证。",
        "check_evidence",
    ),
    "tool": (
        "工具选择规则",
        "用户明确纠正工具选择。",
        "核对可用性和用户指定的工具优先级后再执行。",
        "check_tool",
    ),
    "repeat_failure": (
        "工具重试策略",
        "相同调用连续返回失败。",
        "停止原样重试，检查失败原因和前置条件。",
        "diagnose",
    ),
    "failure_cluster": (
        "工具诊断策略",
        "同类工具在一轮内有多种调用失败，原因可能不同。",
        "分别归因，检查环境与参数，不把整组视为同一故障。",
        "triage",
    ),
    "repeat_read": (
        "工具读取策略",
        "相同读取连续成功多次。",
        "检查是否需要新鲜数据，能复用时复用已有证据。",
        "check_freshness",
    ),
    "same_observation": (
        "工具读取策略",
        "相同读取产生了相同内容，可能是有意复核。",
        "检查是否需要新鲜数据，能复用时复用已有证据。",
        "check_freshness",
    ),
}
ACTIONS = sorted({p[3] for p in POLICIES.values()} | {"repeat", "ignore"})


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def sessions(base, day, excluded):
    folder = base / day.strftime("%Y/%m/%d")
    if folder.resolve() != folder or not folder.is_dir():
        return
    for path in sorted(folder.glob("rollout-*.jsonl")):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        name = path.name
        if not re.fullmatch(
            r"rollout-" + day.isoformat() + r"T\d\d-\d\d-\d\d-[a-f0-9-]{36}\.jsonl",
            name,
        ):
            continue
        if any(x in name for x in excluded):
            continue
        yield fingerprint(name), path


def scenario(source, day, row):
    kind, topic, first, last, count = row
    target, prompt, tip, expected = POLICIES[topic if kind == "correction" else kind]
    return dict(
        id=fingerprint(f"{source}/{first}/{kind}/{topic}"),
        source=source,
        day=day,
        lines=[first, last],
        kind=kind,
        topic=topic,
        observations=count,
        target=target,
        scenario=prompt,
        suggestion=tip,
        expected=expected,
    )


def sync(base, days, excluded, old, today=None):
    today = today or date.today()
    if not 1 <= days <= 7 or not excluded:
        raise ValueError("Require bounded dates and a thread exclusion")
    files = {}
    counts = Counter()
    previous = old.get("files", {}) if old.get("version") == FORMAT else {}
    for offset in range(days):
        day = today - timedelta(days=offset)
        for source, path in sessions(base, day, excluded):
            try:
                st = path.stat()
                stamp = [st.st_size, st.st_mtime_ns, st.st_ctime_ns]
                if previous.get(source, {}).get("stamp") == stamp:
                    files[source] = previous[source]
                    counts["unchanged"] += 1
                    continue
                with os.fdopen(
                    os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb"
                ) as stream:
                    stats, findings = detect(stream)
                files[source] = dict(
                    day=day.isoformat(), stamp=stamp, stats=stats, findings=findings
                )
                counts["scanned"] += 1
            except OSError:
                counts["unavailable"] += 1
    counts["expired_or_excluded"] = len(set(previous) - set(files))
    return {"version": FORMAT, "files": files}, dict(counts)


def report(index):
    totals = Counter()
    cases = []
    for source, entry in index["files"].items():
        totals.update(entry["stats"])
        cases.extend(scenario(source, entry["day"], row) for row in entry["findings"])
    groups = Counter((c["kind"], c["topic"], c["target"]) for c in cases)
    return dict(
        files=len(index["files"]),
        stats=dict(totals),
        opportunities=[
            dict(kind=k, topic=t, target=a, episodes=n)
            for (k, t, a), n in groups.most_common()
        ],
        cases=cases,
    )


def locate(index, case, base, excluded, today=None):
    day = date.fromisoformat(case["day"])
    if not 0 <= ((today or date.today()) - day).days < 7:
        raise ValueError("Outside current window")
    for source, path in sessions(base, day, excluded):
        if source == case["source"]:
            st = path.stat()
            if index["files"][source]["stamp"] != [
                st.st_size,
                st.st_mtime_ns,
                st.st_ctime_ns,
            ]:
                raise ValueError("Source changed; sync again")
            return {"filename": path.name, "lines": case["lines"]}
    raise ValueError("Source excluded or unavailable")


def verify(index, case, base, excluded, today=None):
    """Reproduce a finding from the local file, never execute recorded actions."""
    source = locate(index, case, base, excluded, today)
    day = date.fromisoformat(case["day"])
    path = base / day.strftime("%Y/%m/%d") / source["filename"]
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        _, rows = detect(stream)
    locate(index, case, base, excluded, today)
    return dict(
        id=case["id"],
        reproduced=any(
            scenario(case["source"], case["day"], row) == case for row in rows
        ),
    )


def challenge(case, action=None):
    task = {k: case[k] for k in ("id", "scenario", "topic", "observations")}
    task["actions"] = ACTIONS
    if action is not None:
        if action not in ACTIONS:
            raise ValueError("Unknown action")
        task.update(
            action=action,
            matched=action == case["expected"],
            suggestion=case["suggestion"],
            target=case["target"],
        )
    return task


def save(folder, index):
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as f:
        json.dump(index, f, separators=(",", ":"))
    os.replace(f.name, folder / "history.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["sync", "report", "replay", "locate", "verify"]
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("--days", type=int, choices=range(1, 8))
    parser.add_argument("--exclude", type=uuid.UUID, action="append", default=[])
    parser.add_argument("--case")
    parser.add_argument("--action", choices=ACTIONS)
    args = parser.parse_args()
    base = Path.home() / ".codex/sessions"
    folder = args.folder.expanduser().resolve()
    if (
        folder.is_relative_to(Path(__file__).resolve().parent)
        or folder.is_relative_to(base)
        or any((p / ".git").exists() for p in (folder, *folder.parents))
    ):
        parser.error("Choose a private folder outside Git and Codex sessions")
    excluded = {str(v) for v in args.exclude}
    if os.getenv("CODEX_THREAD_ID"):
        excluded.add(str(uuid.UUID(os.environ["CODEX_THREAD_ID"])))
    if args.command in ("sync", "locate", "verify") and not excluded:
        parser.error("Pass --exclude with the current thread UUID")
    if args.command == "sync":
        if not args.days:
            parser.error("Choose --days explicitly")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        not folder.is_dir()
        or folder.stat().st_uid != os.getuid()
        or folder.stat().st_mode & 0o077
    ):
        parser.error("A private directory owned by you (0700) is required")
    path = folder / "history.json"
    if path.is_symlink():
        parser.error("Symlink not supported")
    index = json.loads(path.read_text()) if path.exists() else {}
    if args.command == "sync":
        index, counts = sync(base, args.days, excluded, index)
        save(folder, index)
        data = report(index)
        data.pop("cases")
        data["sync"] = counts
    else:
        if index.get("version") != FORMAT:
            parser.error("Run sync first")
        data = report(index)
        if args.command != "report":
            case = next((c for c in data["cases"] if c["id"] == args.case), None)
            if not case:
                parser.error("Use --case with an ID from report")
            if args.command == "locate":
                data = locate(index, case, base, excluded)
            elif args.command == "verify":
                data = verify(index, case, base, excluded)
            else:
                data = challenge(case, args.action)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
