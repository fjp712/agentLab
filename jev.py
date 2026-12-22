"""Optional TypeSafe Jev routing. Only reviewed summaries enter this client."""

import http.client
import json
import os
import re
from pathlib import Path

MODEL = "jev-latest"
HOST = "api.typesafe.ai"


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


OPTIONS = {
    "correction": "用户指明先前做错或漏掉的事项，可从记录找到依据",
    "confirmed": "用户明确认可结果且存在可核对的证据",
    "extension": "追加范围或提出独立任务，不能归因为前次失败",
    "uncertain": "证据不足或归因不清",
}


def payload(summary):
    return dict(
        model=MODEL,
        state=summary,
        questions={
            "route": dict(
                type="choice",
                instructions="判断这组匿名任务、动作和后续反馈的关系。未明确确认不能算成功。",
                criteria=OPTIONS,
            )
        },
    )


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


def predict(summary, key):
    conn = http.client.HTTPSConnection(HOST, timeout=30)
    try:
        conn.request(
            "POST",
            "/v1/systemone",
            json.dumps(payload(summary), ensure_ascii=False).encode(),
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
