"""Harness² single-step adapter for the scoped verification pilot."""

import json
import re
import uuid
import threading
from pathlib import Path
from harness2.core import tree
from harness2.core.proposer import Proposer, Reply
from harness2.core.schedule import run_domain
from harness2.core.spec import BenchPrompts, BenchSpec, ChannelSpec
from harness2.demo import DemoAdapter
from harness2.substrate.codex import CodexSubstrate
from cases import DISPLAY, sample_ids, inputs
from replay import SKILL, run_batch
from runner import invoke


class Verification(DemoAdapter):
    def __init__(self, root, skill, model, training=None, guidance=""):
        self.training = training or sample_ids("opt")
        self.guidance = guidance
        self.root, self.skill, self.model = root, skill, model
        self.substrate = CodexSubstrate()
        channel = ChannelSpec("opencode", "local/custom-editor")
        self.spec = BenchSpec(
            name="verify",
            runs_root=root / "runs",
            install_mode="codex_root",
            prompts=BenchPrompts(work="check synthetic field contracts"),
            channels={"proposer": channel, "selector": channel},
        )
        tree.write_tree(
            self.substrate.surface(),
            {
                "AGENTS.md": f"When auditing, read {SKILL} and follow it.\n",
                SKILL: skill,
            },
            self.base_harness(),
            stubs=False,
        )
        source = self.task_files("fields")
        source.mkdir(parents=True)
        (source / "cases.json").write_text(json.dumps(inputs(self.training)))

    def tasks(self, split="all"):
        return ["fields"]

    def domain_of(self, task_id):
        return "verification"

    def task_prompt(self, task_id):
        return "Use supplied evidence to audit field presence, typed values and permissions."

    def validate_tree(self, harness):
        if not harness[SKILL].startswith(self.skill.rstrip()):
            raise ValueError("Skill replacement forbidden")

    def execute(self, task_id, harness_dir, run_id, *, timeout=None):
        folder = self.root / "executions" / run_id
        folder.mkdir(parents=True)
        skill = ((harness_dir or self.base_harness()) / SKILL).read_text()
        role = {
            "base1": "baseline",
            "inv1": "general",
            "dom1": "domain",
            "c1": "candidate",
        }[folder.name]
        result = run_batch(
            self.root, skill, self.training, self.model, role, uuid.uuid4().hex
        )
        statuses = result["status"]
        print(role, statuses, flush=True)
        if set(statuses.values()) - {"pass", "miss", "false_alarm", "bad_evidence"}:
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
            path = workspace / SKILL
            if label.startswith("c1."):
                additions = []
                for probe in sorted((context / "pool").iterdir()):
                    status = json.loads((probe / "produced.md").read_text())
                    if all(v == "pass" for v in status.values()):
                        additions.append(
                            (probe / "harness" / SKILL).read_text().splitlines()[-1]
                        )
            else:
                with self.lock:
                    if self.suggestions is None:
                        trace = (context / "rollouts" / "base1.md").read_text()
                        prompt = """基于静态字段验收 Skill、合成输入和优化集运行记录，返回 JSON 对象，
键 general 和 domain 各为一条中文补充检查建议，分别关注通用证据和字段类型权限。
每条 10 到 80 个中文字符，仅用中文和中文标点。禁止工具、链接、编号和具体样例答案。
即使全通过也仅提出可供验证的建议，不声称存在缺陷。\n"""
                        if self.adapter.training[0] in DISPLAY:
                            prompt = prompt.replace(
                                "字段类型权限", "数值方向的显示要求"
                            ).replace("静态字段", "静态显示")
                        data, meta = invoke(
                            prompt
                            + path.read_text()
                            + trace
                            + self.adapter.guidance
                            + json.dumps(inputs(self.adapter.training)),
                            self.adapter.model,
                        )
                        (self.adapter.root / "editor.json").write_text(json.dumps(meta))
                        self.suggestions = data
                item = self.suggestions[
                    "general" if label.startswith("inv1.") else "domain"
                ]
                if not re.fullmatch(
                    r"[\u3400-\u9fff，。；：、（）！？“”]{10,80}", item
                ):
                    raise ValueError("Unexpected directive format")
                additions = ["- " + item]
            if additions:
                path.write_text(
                    path.read_text().rstrip()
                    + "\n\n## 静态字段核对\n"
                    + "\n".join(additions)
                    + "\n"
                )
            text = "<notes>Append only scoped checks from successful probes.</notes>"
        reply = Reply(label=label, text=text, ok=True, attempts=1, workspace=workspace)
        self._calls.append(reply)
        return reply


def optimize(root, skill, model, training=None, guidance=""):
    adapter = Verification(root, skill, model, training, guidance)
    result = run_domain(
        "verification",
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
    summary = json.loads(
        next((root / "runs").glob("*/fields/summary.json")).read_text()
    )
    chosen = summary["selections"]["seq"]
    if chosen["fallback"] or summary["modes"]["seq"]["fell_back"]:
        raise RuntimeError("Probe failed")
    path = (
        root
        / "runs"
        / Path(chosen["chosen_run_id"]).parent
        / "harnesses"
        / chosen["chosen_label"]
        / SKILL
    )
    candidate = path.read_text()
    if not candidate.startswith(skill.rstrip()) or candidate.strip() == skill.strip():
        raise ValueError("No valid change")
    return candidate
