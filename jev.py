"""Optional TypeSafe Jev routing. Only shipped examples and enum labels can leave this process."""

import argparse
import http.client
import json
import os
import re
from pathlib import Path

from daily import SUMMARIES
from history import FORMAT, report

MODEL = "jev-latest"
HOST = "api.typesafe.ai"

LABELS = {
    **SUMMARIES,
    "verification": "验收遗漏或缺少支持结论的证据",
    "scope": "需要重新对齐工作范围",
    "tool": "工具选择或使用需要纠正",
    "repeat_failure": "同一调用多次失败",
    "failure_cluster": "同类工具不同调用失败",
    "repeat_read": "多次读取相同内容",
    "same_observation": "观察结果重复",
}
EXAMPLES = {
    "audit": "你只看了字段是否存在，没有检查受限用户能否看到它。",
    "scope_demo": "我想改的是导出，不是订单列表。",
    "tool_demo": "请复用已经打开的浏览器窗口。",
    "neutral": "谢谢，今天先到这里。",
}
OPTIONS = {
    "verification": "验收核对缺失、与预期不符或缺乏证据，适合改进验收技能。",
    "scope": "理解范围或交付目标偏差，适合改进任务约束。",
    "tool": "工具选择、重试、调用诊断或重复读取问题。",
    "other": "以上都不符合或证据不足。",
}


def token():
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    path = Path(__file__).resolve().with_name(".env")
    if not key and path.exists():
        if (
            path.is_symlink()
            or path.stat().st_mode & 0o077
            or path.stat().st_uid != os.getuid()
        ):
            raise SystemExit("Use an owner-only .env (chmod 600 .env)")
        for line in path.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "TYPESAFE_API_KEY":
                key = value.strip().strip("'\"")
    if not re.fullmatch(r"[!-~]+", key):
        raise SystemExit("Set TYPESAFE_API_KEY in the local .env")
    return key


def categories(index):
    if index["version"] != FORMAT:
        raise ValueError("Unsupported history index")
    result = set()
    for case in report(index)["cases"]:
        label = case["topic"] if case["kind"] == "correction" else case["kind"]
        if label not in LABELS:
            raise ValueError("Unknown topic")
        result.add(label)
    return sorted(result)


def payload(label):
    # Never interpolate values, IDs or user text from disk.
    sentence = {**LABELS, **EXAMPLES}[label]
    return {
        "model": MODEL,
        "state": sentence,
        "questions": {
            "route": {
                "type": "choice",
                "instructions": "这项需求应该路由到哪类工作？核对显示或行为是否符合标准属于验收。"
                if label in SUMMARIES
                else "这条线索最直接涉及哪一种工作改进？信息不足时选 other。",
                "criteria": OPTIONS,
            }
        },
    }


def parse(data):
    result = data["answers"]["route"]
    choice = result["choice"]
    probs = result["probabilities"]
    confidence = result["confidence"]
    if (
        result["type"] != "choice"
        or choice not in OPTIONS
        or set(probs) != set(OPTIONS)
        or any(
            type(v) not in (int, float) or not 0 <= v <= 1
            for v in [*probs.values(), confidence]
        )
        or abs(sum(probs.values()) - 1) > 0.01
        or not re.fullmatch(r"jev-[a-zA-Z0-9.-]+", data["model"])
    ):
        raise ValueError("Invalid Jev result")
    return dict(
        model=data["model"], choice=choice, probabilities=probs, confidence=confidence
    )


def predict(label, key):
    conn = http.client.HTTPSConnection(HOST, timeout=30)
    try:
        conn.request(
            "POST",
            "/v1/systemone",
            json.dumps(payload(label), ensure_ascii=False).encode(),
            {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(f"Jev HTTP {response.status}; no automatic fallback")
        return parse(json.loads(response.read(65536)))
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise SystemExit(
            "Jev unavailable or unexpected response; no classification saved"
        ) from None
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["preview", "demo", "classify"])
    parser.add_argument("--history", type=Path)
    args = parser.parse_args()
    if (
        args.mode == "classify"
        and not args.history
        or args.mode == "demo"
        and args.history
    ):
        parser.error("Use --history with classify, omit it for demo")
    labels = (
        categories(json.loads((args.history / "history.json").read_text()))
        if args.history
        else list(EXAMPLES)
    )
    if args.mode == "preview":
        print(json.dumps([payload(k) for k in labels], ensure_ascii=False, indent=2))
        return
    dest = None
    if args.history:
        dest = args.history.resolve() / "jev.json"
        if (
            any((p / ".git").exists() for p in dest.parents)
            or dest.exists()
            or dest.is_symlink()
        ):
            parser.error(
                "Use a private history directory outside git without an existing jev.json"
            )
    key = token()
    result = {k: predict(k, key) for k in labels}
    body = json.dumps(result, ensure_ascii=False, indent=2)
    if dest:
        with os.fdopen(
            os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as stream:
            stream.write(body)
    print(body)


if __name__ == "__main__":
    main()
