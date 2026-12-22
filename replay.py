"""Run an explicitly reviewed, reduced Skill snapshot on synthetic inputs."""

import hashlib
import json
import re
import secrets
import uuid

from cases import DISPLAY, ALL, catalog_for, inputs, grade
from events import ingest
from runner import CallError, invoke

SECTIONS = ("确认验收范围", "选择验证手段", "汇报结果")
SKILL = ".agents/skills/verify-implementation/SKILL.md"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def snapshot(path):
    text = path.read_text()
    sections = re.split(r"(?m)^## ", text)
    blocks = [s for s in sections[1:] if s.splitlines()[0] in SECTIONS]
    if [s.splitlines()[0] for s in blocks] != list(SECTIONS):
        raise ValueError("Unexpected section layout")
    value = sections[0] + "".join("## " + block for block in blocks)
    if not value.startswith("---\nname: verify-implementation\n") or re.search(
        r"https?://|/Users/|(?:\d+\.){3}\d+|\d{5}|(?:密码|token|password|secret)\s*[:=]",
        value,
        re.I,
    ):
        raise ValueError("Review snapshot locally before use")
    return value


def evaluate(skill, ids, model, call=invoke, *, observed=None):
    marker = secrets.token_hex(8)
    display = DISPLAY if observed is None else observed
    if observed is not None or any(k in display for k in ids):
        if not all(k in display for k in ids):
            raise ValueError("Mixed tasks")
        prompt = (
            """按技能副本对静态显示证据进行验收。禁止使用工具、网络和文件。
给定变化量大小 magnitude，方向由向下箭头单独表达。只判断数值区域是否又带有负号。出现负号时判 mismatch，否则判 ok。仅返回 JSON，无 Markdown。
格式 {"marker":"技能末尾校验码","results":{"行编号":{"verdict":"ok 或 mismatch","evidence":完整复制本行 detail 对象，保留空格及原始字符}}}。逐行回答。\n"""
            + json.dumps(inputs(ids, observed), ensure_ascii=False)
            + "\n技能副本\n"
            + skill
            + "\n校验码 "
            + marker
        )
    else:
        prompt = (
            """按下方 Skill 执行合成字段验收。环境仅提供静态证据，不访问工具、文件、网络或其他任务。
每行独立。allowed=true 时 detail 必须包含 field 且值和 reference 的 JSON 类型及内容完全相同。
allowed=false 时 detail 不得出现该键。仅返回 JSON 对象，无 Markdown。
格式 {"marker":"技能末尾校验码","results":{"行编号":{"verdict":"ok|missing|mismatch|exposed","evidence":原样复制该行detail对象}}}。
缺失用 missing，值错误用 mismatch，越权显示用 exposed，符合用 ok。逐行回答，不要输出其他字段。
输入数据如下\n"""
            + json.dumps(inputs(ids))
            + "\n技能副本\n"
            + skill
            + "\n校验码 "
            + marker
        )
    meta = {}
    try:
        response, meta = call(prompt, model)
        if response.get("marker") != marker:
            raise CallError("unloaded")
        results = response.get("results")
        if not isinstance(results, dict) or set(results) != set(ids):
            raise CallError("invalid_output")
        statuses = {k: grade(k, results[k], observed) for k in ids}
    except CallError as exc:
        statuses = dict.fromkeys(ids, str(exc))
    return {"skill": digest(skill), "status": statuses, **meta}


def record(root, trial, role, result):
    with (root / "events.jsonl").open("a") as stream:
        for sample, kind in result["status"].items():
            stream.write(
                json.dumps(dict(trial=trial, role=role, sample=sample, kind=kind))
                + "\n"
            )


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def replay(root, trial, role, sample):
    report = ingest(root, ALL)
    event = dict(trial=trial, role=role, sample=sample)
    if not any(event in group["events"] for group in report["issues"]):
        raise ValueError("Unknown issue")
    prior = json.loads((root / "trials" / trial / (role + ".json")).read_text())
    if not re.fullmatch("[a-f0-9]{64}", prior["skill"]) or sample not in prior["ids"]:
        raise ValueError("Invalid trial")
    skill = (root / "skills" / (prior["skill"] + ".md")).read_text()
    if digest(skill) != prior["skill"] or prior["cases"] != digest(
        json.dumps(catalog_for(prior["ids"]))
    ):
        raise ValueError("Fixture or skill changed")
    return run_batch(root, skill, prior["ids"], prior["model"], role, uuid.uuid4().hex)


def run_batch(root, skill, ids, model, role, trial):
    folder = root / "trials" / trial
    folder.mkdir(parents=True, exist_ok=True)
    (root / "skills").mkdir(exist_ok=True)
    (root / "skills" / (digest(skill) + ".md")).write_text(skill)
    result = evaluate(skill, ids, model)
    result.update(ids=ids, model=model, cases=digest(json.dumps(catalog_for(ids))))
    write(folder / (role + ".json"), result)
    record(root, trial, role, result)
    return result
