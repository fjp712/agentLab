"""A bounded synthetic skill experiment using Harness²'s sequential scheduler."""
import argparse
import json
import tempfile
from pathlib import Path

from harness2.core import tree
from harness2.core.proposer import Proposer, Reply
from harness2.core.schedule import run_domain
from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
from harness2.demo import DemoAdapter
from harness2.substrate.codex import CodexSubstrate
from provider import propose

SKILL = ".agents/skills/audit/SKILL.md"
HEADER = "---\nname: audit\ndescription: Audit a synthetic detail field.\n---\n"
ALLOWED = {"presence", "equality", "visibility"}
TRAIN = [("red", "blue", True), ("A", "A", False), ("x", None, True)]


def parse(line):
    if not line.startswith("checks: "):
        raise ValueError("Expected checks directive")
    checks = {item.strip() for item in line[8:].split(",")}
    if not checks <= ALLOWED or "presence" not in checks:
        raise ValueError("Invalid checks or missing baseline")
    return checks


def audit(row, checks):
    expected, actual, permitted = row
    if not permitted:
        return actual is not None and "visibility" in checks
    if actual is None:
        return "presence" in checks
    return expected != actual and "equality" in checks


def read_checks(folder):
    return parse((folder / SKILL).read_text().removeprefix(HEADER).strip())


class AuditAdapter(DemoAdapter):
    def __init__(self, root):
        self.root = root
        self.substrate = CodexSubstrate()
        self.execution_count = 0
        channel = ChannelSpec("opencode", "local/constrained")
        self.spec = BenchSpec(
            name="audit", runs_root=root / "runs", install_mode="codex_root",
            prompts=BenchPrompts(work="audit synthetic fields"),
            channels={"proposer": channel, "selector": channel},
        )
        tree.write_tree(self.substrate.surface(), {
            "AGENTS.md": f"When auditing, read {SKILL} and follow it.\n",
            SKILL: HEADER + "checks: presence\n",
        }, self.base_harness(), stubs=False)
        source = self.task_files("fields")
        source.mkdir(parents=True)
        (source / "rows.json").write_text(json.dumps(TRAIN))

    def tasks(self, split="all"):
        return ["fields"]

    def domain_of(self, task_id):
        return "audit"

    def task_prompt(self, task_id):
        return "Flag missing, unequal and unauthorized fields in rows.json."

    def validate_tree(self, harness):
        parse(harness[SKILL].removeprefix(HEADER).strip())

    def execute(self, task_id, harness_dir, run_id, *, timeout=None):
        self.execution_count += 1
        folder = self.root / "executions" / run_id
        folder.mkdir(parents=True)
        checks = read_checks(harness_dir or self.base_harness())
        result = json.dumps([audit(row, checks) for row in TRAIN])
        (folder / "answer.txt").write_text(result)
        (folder / "trajectory.md").write_text("Flagged fields: " + result)
        return folder


class Editor(Proposer):
    def __init__(self, channel, candidate):
        super().__init__(channel)
        self.candidate = candidate

    def call(self, mission, context_dir, label, **kwargs):
        context = Path(context_dir)
        workspace = None
        if label.startswith("experience."):
            text = "NO_ENTRY"
        else:
            workspace = context / "harness"
            if label.startswith("inv1."):
                checks = {"presence", "equality"}
            elif label.startswith("dom1."):
                checks = self.candidate
            elif label.startswith("c1."):
                checks = {"presence"}
                for path in (context / "pool").iterdir():
                    flags = json.loads((path / "produced.md").read_text())
                    if flags[2] and any(flags[:2]):
                        checks.update(read_checks(path / "harness"))
            else:
                raise ValueError(label)
            directive = "checks: " + ", ".join(sorted(checks))
            (workspace / SKILL).write_text(HEADER + directive + "\n")
            text = f"<notes>{directive}</notes>"
        reply = Reply(label=label, text=text, ok=True, attempts=1, workspace=workspace)
        self._calls.append(reply)
        return reply


def experiment(root, candidate):
    adapter = AuditAdapter(root)
    editor = Editor(adapter.spec.channels["proposer"], parse(candidate))
    result = run_domain("audit", adapter.tasks(), 1, adapter=adapter, prop=editor,
                        runs_root=adapter.spec.runs_root, library_root=root / "library",
                        modes=("seq",))
    if result["failed"]:
        raise RuntimeError(f"Experiment failed. Inspect {root}")
    task = next((root / "runs").glob("*/fields/summary.json"))
    summary = json.loads(task.read_text())
    selection = summary["selections"]["seq"]
    if selection["fallback"] or summary["modes"]["seq"]["fell_back"]:
        raise RuntimeError("Candidate fallback. Inspect " + str(task))
    chosen = root / "runs" / Path(selection["chosen_run_id"]).parent / "harnesses" / selection["chosen_label"]
    cases = [(("42", None, True), True), (("42", "24", True), True),
             (("42", "42", True), False), (("42", None, False), False),
             (("42", "42", False), True)]
    report = {"cases": len(cases), "executions": adapter.execution_count}
    for name, path in [("baseline", adapter.base_harness()), ("candidate", chosen)]:
        checks = read_checks(path)
        report[name] = [audit(row, checks) == expected for row, expected in cases]
    (root / "candidate.md").write_text((chosen / SKILL).read_text())
    (root / "report.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", action="store_true", help="Use one Codex CLI proposal")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="agentlab-"))
    print(root, flush=True)
    print(experiment(root, propose() if args.codex else "checks: presence, visibility"))
