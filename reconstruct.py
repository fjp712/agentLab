"""Local history -> pinned Vue renders -> diagnostic verification cases."""

import argparse
from contextlib import contextmanager
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import daily
from history import sessions, fingerprint
from history_signals import text_parts

SCALAR = re.compile(r"(?:null|undefined|NaN|-?Infinity|-?[0-9]{1,3}(?:\.[0-9]{1,6})?)")
NUMBER = r"[-−－]?\s*[0-9]{1,3}(?:\.[0-9]{1,6})?%"
ARROW = re.compile(rf"(?:↓\s*({NUMBER})|({NUMBER})\s*↓)")
RULE = dict(when="finite negative with ↓", forbidden=["-", "−", "－"], field="display")


def samples(command):
    found = []
    for body in re.findall(r"\[([^\[\]]{1,400})\]", command):
        tokens = [v.strip() for v in body.rstrip(", ").split(",")]
        if (
            1 <= len(tokens) <= 32
            and all(SCALAR.fullmatch(v) for v in tokens)
            and any(re.match(r"-[0-9]", v) and float(v) < 0 for v in tokens)
        ):
            found.append(tokens)
    if len(found) != 1:
        raise ValueError("ambiguous or absent inputs")
    return found[0]


def trace(path, hit, repo):
    probe = commit = cell = None
    cwd = None
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        for n, line in enumerate(stream, 1):
            if n > hit["line"] + 150:
                break
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(
                event.get("payload"), dict
            ):
                raise ValueError("malformed event")
            p = event["payload"]
            if event.get("type") in ("session_meta", "turn_context") and p.get("cwd"):
                cwd = Path(p["cwd"]).resolve()
            if n < hit["line"]:
                continue
            if cwd != repo:
                raise ValueError("repository mismatch")
            if n == hit["line"] and event.get("type") != "response_item":
                raise ValueError("source changed")
            if event.get("type") != "response_item":
                continue
            if n == hit["line"]:
                if daily.topic_of(daily.user_text(p)) != daily.LABEL:
                    raise ValueError("unsupported criterion")
                continue
            if p.get("type") == "message" and (msg := daily.user_text(p)):
                if not re.search("提交|commit", msg, re.I) or re.search(
                    "箭头|负号|减号|取消", msg
                ):
                    break
            if p.get("type") in ("function_call", "custom_tool_call"):
                cmd = p.get("input") or p.get("arguments") or ""
                if "renderToString" in cmd and ".vue" in cmd:
                    probe = (n, cmd)
                if probe and "git commit" in cmd:
                    commit = (n, cmd, p.get("call_id"))
                elif commit and p.get("name") == "wait":
                    if not cell or json.loads(p["arguments"]).get("cell_id") != cell:
                        break
                    commit = (*commit[:2], p.get("call_id"))
                elif commit:
                    break
            if (
                commit
                and commit[2]
                and p.get("call_id") == commit[2]
                and p.get("type", "").endswith("_output")
            ):
                out = "\n".join(text_parts(p.get("output")))
                waiting = re.search(r"cell ID ([a-zA-Z0-9:-]+)", out)
                cell = waiting[1] if waiting else None
                hashes = re.findall(r"\[[^\]\n]{1,100} ([a-f0-9]{7,40})\]", out)
                if len(hashes) == 1:
                    return (
                        hashes[0],
                        probe[1],
                        commit[1],
                        dict(
                            request=hit["line"],
                            probe=probe[0],
                            commit=commit[0],
                            result=n,
                        ),
                    )
    raise ValueError("missing linked commit or render")


def git(repo, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-C", repo, *args],
        env=dict(
            os.environ,
            GIT_ALLOW_PROTOCOL="file",
            GIT_NO_LAZY_FETCH="1",
            GIT_LFS_SKIP_SMUDGE="1",
        ),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@contextmanager
def checkout(repo, sha):
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        git(repo, "worktree", "add", "--detach", tree, sha)
        try:
            yield tree
        finally:
            git(repo, "worktree", "remove", "--force", tree)


def render(repo, tree, component, variants, values):
    for name in (
        "package.json",
        "pnpm-lock.yaml",
        *(
            str(d / "package.json")
            for d in Path(component).parents
            if (tree / d / "package.json").is_file()
        ),
    ):
        if (tree / name).read_bytes() != (repo / name).read_bytes():
            raise ValueError("dependency manifest mismatch")
    pin = (tree / ".nvmrc").read_text().strip() if (tree / ".nvmrc").is_file() else ""
    node = shutil.which("node")
    if re.fullmatch(r"v?\d+\.\d+\.\d+", pin):
        installed = (
            Path.home() / ".nvm/versions/node" / ("v" + pin.lstrip("v")) / "bin/node"
        )
        if installed.is_file():
            node = str(installed)
    jail = shutil.which("sandbox-exec")
    if not jail or not node:
        raise ValueError("offline sandbox or Node unavailable")
    result = subprocess.run(
        [
            jail,
            "-p",
            "(version 1)(allow default)(deny network*)(deny file-write*)",
            node,
            Path(__file__).resolve().with_name("render.cjs"),
        ],
        cwd=tree,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tree.parent)},
        timeout=30,
        check=True,
        capture_output=True,
        text=True,
        input=json.dumps(
            dict(repo=str(repo), component=component, variants=variants, values=values)
        ),
    )
    env = json.loads(result.stdout)
    env.update(
        pin=pin,
        exact_node=bool(pin and pin.lstrip("v") == env["node"].lstrip("v")),
        lock=git(tree, "rev-parse", "HEAD:pnpm-lock.yaml"),
    )
    rows = env.pop("rows")
    if len(rows) != len(values) * len(variants):
        raise ValueError("incomplete render")
    return env, rows


def assess(value, text):
    if not re.fullmatch(r"-[0-9.]+", value) or float(value) >= 0:
        return "control", None
    match = ARROW.fullmatch(text or "")
    if not match:
        return "unverified", None
    display = match[1] or match[2]
    bad = display.startswith(tuple(RULE["forbidden"]))
    return ("mismatch" if bad else "ok"), dict(
        magnitude=display.lstrip("-−－ "), detail=dict(direction="↓", display=display)
    )


def reconstruct(repo, path, hit):
    short, probe, commit, lines = trace(path, hit, repo)
    sha = git(repo, "rev-parse", "--verify", short + "^{commit}")
    _, parent = git(repo, "rev-list", "--parents", "-1", sha).split()
    files = git(repo, "diff", "--name-only", parent, sha).splitlines()
    (component,) = [
        f
        for f in files
        if f.endswith(".vue") and Path(f).name in probe and Path(f).name in commit
    ]
    source = git(repo, "show", sha + ":" + component)
    union = re.search(r"variant\??:\s*([^;\n]+)", source)
    if not union:
        raise ValueError("unknown variants")
    variants = [
        v
        for v in re.findall(r"""["']([\w-]+)["']""", union[1])
        if re.search(r"\b" + re.escape(v) + r"\b", probe)
    ]
    if not 1 <= len(variants) <= 16:
        raise ValueError("missing variants")
    values = samples(probe)
    report = dict(
        lines=lines,
        component=component,
        summary=daily.SUMMARY,
        criterion=RULE,
        versions={},
        observations=[],
        cases={},
        unverified=["browser", "services", "installed dependency integrity"],
    )
    for role, rev in [("before", parent), ("after", sha)]:
        with checkout(repo, rev) as tree:
            env, rows = render(repo, tree, component, variants, values)
        report["versions"][role] = dict(commit=rev, **env)
        if not env["exact_node"]:
            report["unverified"].append(role + ": pinned Node")
        if env["substitutions"]:
            report["unverified"].append(role + ": translations")
        for i, text in enumerate(rows):
            value = values[i % len(values)]
            safe = (
                text
                if isinstance(text, str) and re.fullmatch(r"[-−－↑↓0-9.% ]{1,22}", text)
                else None
            )
            status, data = assess(value, safe)
            key = None
            if data:
                key = "observed-" + fingerprint(json.dumps(data))
                report["cases"][key] = dict(
                    split="opt",
                    topic="value" if status == "mismatch" else "correct",
                    input=data,
                    expected=status,
                )
            report["observations"].append(
                dict(
                    version=role,
                    variant=variants[i // len(values)],
                    value=value,
                    display=safe,
                    status=status if safe else "unverified",
                    case=key,
                )
            )
    rows = report["observations"]
    mid = len(rows) // 2
    report["controls"] = [
        dict(
            variant=a["variant"], value=a["value"], changed=a["display"] != b["display"]
        )
        for a, b in zip(rows[:mid], rows[mid:], strict=True)
        if a["status"] == b["status"] == "control"
    ]
    return report


def baseline(result, root, skill, model):
    import replay
    import uuid
    from events import ingest

    catalog = {
        k: v for item in result.values() for k, v in item.get("cases", {}).items()
    }
    if not catalog:
        return
    root.mkdir(mode=0o700)
    replay.write(root / "cases.json", catalog)
    for start in range(0, len(catalog), 8):
        ids = sorted(catalog)[start : start + 8]
        trial = uuid.uuid4().hex
        response = replay.evaluate(replay.snapshot(skill), ids, model, observed=catalog)
        replay.record(root, trial, "baseline", response)
        replay.write(root / (trial + ".json"), dict(response, model=model, ids=ids))
    replay.write(root / "issues.json", ingest(root, catalog))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    route = parser.add_mutually_exclusive_group(required=True)
    route.add_argument("--source", type=Path)
    route.add_argument("--jev", action="store_true")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()
    repo = args.repo.resolve()
    if Path(git(repo, "rev-parse", "--show-toplevel")) != repo:
        parser.error("expected repository root")
    excluded = set(args.exclude)
    if os.getenv("CODEX_THREAD_ID"):
        excluded.add(os.environ["CODEX_THREAD_ID"])
    base = Path.home() / ".codex/sessions"
    hits = daily.discover(base, 7, excluded)
    if bool(args.baseline) != bool(args.model):
        parser.error("supply both --baseline and --model")
    if args.jev:
        import jev

        selected = {k: v for k, v in hits.items() if v["topic"] == daily.LABEL}
        source = dict(
            hits=hits,
            classification=jev.predict(daily.LABEL, jev.token()) if selected else {},
        )
    else:
        source = json.loads(args.source.read_text())
    result = {}
    for ref, hit in source["hits"].items():
        if hits.get(ref) != hit:
            result[ref] = dict(unverified=["source outside window or changed"])
            continue
        try:
            if hit["topic"] != daily.LABEL:
                raise ValueError("unsupported criterion")
            daily.plan_for(dict(source, hits={ref: hit}))
            day = date.fromisoformat(hit["day"])
            (path,) = [
                p for s, p in sessions(base, day, excluded) if s == hit["source"]
            ]
            result[ref] = dict(
                reconstruct(repo, path, hit),
                source=hit,
                route=source["classification"]["choice"],
            )
        except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
            result[ref] = dict(
                unverified=[str(exc) if type(exc) is ValueError else type(exc).__name__]
            )
    with args.out.open("x") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(result, out, ensure_ascii=False, indent=2)
    if args.baseline:
        baseline(result, args.out.with_suffix(".events"), args.baseline, args.model)
    print(
        "Tasks:",
        len(result),
        "Cases:",
        sum(len(r.get("cases", {})) for r in result.values()),
    )
    if not any(r.get("cases") for r in result.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
