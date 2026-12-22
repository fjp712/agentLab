"""Harness² single-step adapter for the conversation-derived tasks."""

import json
import re
import threading
from pathlib import Path
from harness2.core import tree
from harness2.core.proposer import Proposer, Reply
from harness2.core.schedule import run_domain
from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
from harness2.demo import DemoAdapter
from harness2.substrate.codex import CodexSubstrate
from cases import serial
from ledger import experience
from local import safe
from replay import run_batch
from runner import invoke


def edit(skill, ops):
    header, sep, body = skill.partition("\n---\n")
    if not sep or not isinstance(ops, list):
        raise ValueError("invalid patch")
    for op in ops:
        kind = op["op"]
        old = op["match"]
        new = op.get("text", "")
        if (
            not old
            or body.count(old) != 1
            or kind not in ("before", "after", "replace", "delete")
        ):
            raise ValueError("ambiguous edit")
        if kind != "delete" and not safe(new):
            raise ValueError("unsafe instruction")
        body = body.replace(
            old,
            {
                "before": new + "\n" + old,
                "after": old + "\n" + new,
                "replace": new,
                "delete": "",
            }[kind],
            1,
        )
    if not body.strip():
        raise ValueError("empty skill")
    return header + sep + body


class Conversation(DemoAdapter):
    def __init__(self, root, skill, model, training):
        name = re.search(r"(?m)^name: *([a-zA-Z0-9_-]+) *$", skill)
        if not name:
            raise ValueError("Expected a skill name in frontmatter")
        self.asset = f".agents/skills/{name[1]}/SKILL.md"
        self.training = training
        self.proposals = {}
        self.history = experience(root.parent, skill, training)
        self.root, self.skill, self.model = root, skill, model
        self.substrate = CodexSubstrate()
        channel = ChannelSpec("opencode", "local/custom-editor")
        self.spec = BenchSpec(
            name="verify",
            runs_root=root / "runs",
            install_mode="codex_root",
            prompts=BenchPrompts(work="evaluate delivery against recorded criteria"),
            channels={"proposer": channel, "selector": channel},
        )
        tree.write_tree(
            self.substrate.surface(),
            {
                "AGENTS.md": f"When auditing, read {self.asset} and follow it.\n",
                self.asset: skill,
            },
            self.base_harness(),
            stubs=False,
        )
        source = self.task_files("tasks")
        source.mkdir(parents=True)
        (source / "cases.json").write_text(serial([c["prefix"] for c in self.training]))

    def tasks(self, split="all"):
        return ["tasks"]

    def domain_of(self, task_id):
        return "conversation"

    def task_prompt(self, task_id):
        return "Evaluate the recorded actions against the task goals and criteria."

    def validate_tree(self, harness):
        if harness[self.asset] not in (self.skill, *self.proposals):
            raise ValueError("Skill replacement forbidden")

    def execute(self, task_id, harness_dir, run_id, *, timeout=None):
        folder = self.root / "executions" / run_id
        folder.mkdir(parents=True)
        skill = ((harness_dir or self.base_harness()) / self.asset).read_text()
        role = {
            "base1": "baseline",
            "inv1": "general",
            "dom1": "domain",
            "c1": "candidate",
        }[folder.name]
        result = run_batch(self.root, skill, self.training, self.model, role)
        (self.root / (role + ".json")).write_text(serial(result))
        statuses = result
        print(role, statuses, flush=True)
        if set(statuses.values()) - {
            "pass",
            "miss",
            "false_alarm",
            "bad_evidence",
            "abstain",
        }:
            raise RuntimeError("Unusable execution")
        for name in ("answer.txt", "trajectory.md"):
            (folder / name).write_text(json.dumps(statuses))
        return folder


class NaturalEditor(Proposer):
    def __init__(self, adapter):
        super().__init__(adapter.spec.channels["proposer"])
        self.adapter = adapter
        self.suggestions = None
        self.lock = threading.Lock()

    def call(self, mission, context_dir, label, **kwargs):
        context = Path(context_dir)
        workspace = None
        if label.startswith("experience."):
            text = "NO_ENTRY"
        else:
            workspace = context / "harness"
            path = workspace / self.adapter.asset
            if label.startswith("c1."):
                for probe in sorted((context / "pool").iterdir()):
                    status = json.loads((probe / "produced.md").read_text())
                    if status and all(v == "pass" for v in status.values()):
                        path.write_text(
                            (probe / "harness" / self.adapter.asset).read_text()
                        )
                        break
            else:
                with self.lock:
                    if self.suggestions is None:
                        trace = (context / "rollouts" / "base1.md").read_text()
                        prompt = (
                            """仅依据优化集和已验证经验改进职责内的流程，优先复发错误。禁止复制样例、标识、工具命令或改变目标。返回 JSON 对象 general 和 domain 各为任意长度的结构化编辑数组。每项 op 取 before、after、replace、delete，match 为正文唯一原文，text 为新内容。可重排、删改或补充流程。"""
                            + serial(self.adapter.history)
                        )
                        data, meta = invoke(
                            prompt
                            + path.read_text()
                            + trace
                            + serial(
                                [
                                    dict(
                                        input=c["prefix"],
                                        pattern=c["pattern"],
                                        topic=c["topic"],
                                        expected=c["expected"],
                                        responsibility=c["rules"][c["review_rule"]],
                                    )
                                    for c in self.adapter.training
                                ]
                            ),
                            self.adapter.model,
                        )
                        (self.adapter.root / "editor.json").write_text(json.dumps(meta))
                        self.suggestions = data
                item = self.suggestions[
                    "general" if label.startswith("inv1.") else "domain"
                ]
                updated = edit(self.adapter.skill, item)
                self.adapter.proposals[updated] = item
                path.write_text(updated)
            text = "<notes>Use a successful scoped revision.</notes>"
        reply = Reply(label=label, text=text, ok=True, attempts=1, workspace=workspace)
        self._calls.append(reply)
        return reply


def optimize(root, skill, model, training):
    adapter = Conversation(root, skill, model, training)
    result = run_domain(
        "conversation",
        adapter.tasks(),
        1,
        adapter=adapter,
        prop=NaturalEditor(adapter),
        runs_root=adapter.spec.runs_root,
        library_root=root / "library",
        modes=("seq",),
    )
    if result["failed"]:
        raise RuntimeError("Optimization failed")
    summary = json.loads(next((root / "runs").glob("*/tasks/summary.json")).read_text())
    chosen = summary["selections"]["seq"]
    if chosen["fallback"] or summary["modes"]["seq"]["fell_back"]:
        raise RuntimeError("Probe failed")
    path = (
        root
        / "runs"
        / Path(chosen["chosen_run_id"]).parent
        / "harnesses"
        / chosen["chosen_label"]
        / adapter.asset
    )
    candidate = path.read_text()
    if candidate != skill and candidate not in adapter.proposals:
        raise ValueError("No valid change")
    (root / "edits.json").write_text(serial(adapter.proposals.get(candidate, [])))
    return candidate
