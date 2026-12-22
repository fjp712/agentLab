"""Optional repository evidence, independent of the inferred business task."""

from contextlib import contextmanager
from pathlib import Path
import tempfile
import os
import subprocess
import re
import json
import ast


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
        tree = Path(tmp).resolve() / "tree"
        git(repo, "worktree", "add", "--detach", tree, sha)
        try:
            yield tree
        finally:
            git(repo, "worktree", "remove", "--force", tree)


def inspect_revision(repo, item):
    if (
        not item.get("cwd")
        or Path(item["cwd"]).resolve() != repo
        or Path(git(repo, "rev-parse", "--show-toplevel")) != repo
    ):
        return {"unverified": "project mismatch"}
    revisions = item["revisions"]
    if len(revisions) != 1 or not re.fullmatch("[a-f0-9]{7,40}", revisions[0][1]):
        return {"unverified": "missing or ambiguous commit"}
    sha = git(repo, "rev-parse", "--verify", revisions[0][1] + "^{commit}")
    parents = git(repo, "rev-list", "--parents", "-1", sha).split()
    if len(parents) != 2:
        return {"unverified": "ambiguous parent"}
    _, parent = parents
    names = git(
        repo, "diff", "--name-only", "--diff-filter=AM", parent, sha
    ).splitlines()
    result = {
        "unverified": ["dependencies", "services", "business behavior"],
        "versions": [],
    }
    for rev in [parent, sha]:
        with checkout(repo, rev) as tree:
            row = dict(commit=rev, syntax={}, manifests={})
            for f in (
                "package.json",
                "pnpm-lock.yaml",
                "pyproject.toml",
                "requirements.txt",
                ".nvmrc",
            ):
                if (tree / f).is_file():
                    row["manifests"][f] = git(tree, "rev-parse", "HEAD:" + f)
            for name in names:
                path = tree / name
                if (
                    not path.is_file()
                    or path.resolve() != path
                    or path.stat().st_size > 1000000
                ):
                    continue
                check = {".py": ast.parse, ".json": json.loads}.get(path.suffix)
                if check:
                    try:
                        check(path.read_bytes())
                    except (SyntaxError, ValueError, RecursionError):
                        row["syntax"][name] = "failed"
                    else:
                        row["syntax"][name] = "ok"
            result["versions"].append(row)
    try:
        git(repo, "diff", "--check", parent, sha)
    except subprocess.CalledProcessError:
        result["diff_check"] = "failed"
    else:
        result["diff_check"] = "ok"
    return result
