"""Local, bounded rollout discovery. Never pass a rollout or arbitrary text to a provider."""

import os
import json
import re
from datetime import date, timedelta
from history import sessions, fingerprint
from history_signals import user_text

SUMMARY = "指标变动的方向由下行图标表达，验收时需发现数值区又附加减号的重复方向标识。"
LABEL = "direction_format"

SUMMARIES = {
    LABEL: SUMMARY,
    "restricted_field": "验收界面中的受控字段，无查看权限时详情对象中不得出现该键。",
}


def match(text):
    return bool(
        re.search(
            r"(下降|下跌|降幅|下行).{0,22}箭头.{0,15}(不需要|不用|不应|不要|无需|去掉|去除|移除).{0,7}(负号|减号)",
            text,
        )
    ) and not re.search(
        r"是否|需不需要|不要去掉|不用去掉|[?？]|改为保留|仍需|需要保留|取消.{0,10}规则",
        text,
    )


def topic_of(text):
    if match(text):
        return LABEL
    if re.search(
        r"(无权限|没有查看权限|没有权限).{0,12}(不返回|不能返回|不得返回|不应返回).{0,10}字段",
        text,
    ) and not re.search(r"是否|[?？]|取消|不用", text):
        return "restricted_field"
    return None


def discover(base, days, excluded, today=None):
    if not excluded or not 1 <= days <= 7:
        raise ValueError("Specify an excluded thread and 1–7 days")
    hits = {}
    for i in range(days):
        day = (today or date.today()) - timedelta(days=i)
        for source, path in sessions(base, day, excluded):
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
                for n, line in enumerate(stream, 1):
                    if b'"response_item"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(obj, dict) or obj.get("type") != "response_item":
                        continue
                    p = obj.get("payload")
                    if (
                        isinstance(p, dict)
                        and p.get("type") == "message"
                        and (label := topic_of(user_text(p)))
                    ):
                        ref = fingerprint(f"{source}/{n}/{label}")
                        hits[ref] = dict(
                            source=source, line=n, day=day.isoformat(), topic=label
                        )
    return hits


def plan_for(source):
    from cases import DISPLAY, EXTRA
    from jev import parse

    result = source["classification"]
    verified = parse(
        dict(model=result["model"], answers={"route": dict(result, type="choice")})
    )
    if verified["choice"] != "verification" or not source["hits"]:
        raise ValueError("No matching verification task")
    labels = {v["topic"] for v in source["hits"].values()}
    if len(labels) != 1 or not labels.issubset(SUMMARIES):
        raise ValueError("Unsupported task mix")
    label = next(iter(labels))
    focus = "direction" if label == LABEL else "visibility"
    catalog = DISPLAY if label == LABEL else EXTRA
    links = {}
    for ref, entry in source["hits"].items():
        if not re.fullmatch("[0-9a-f]{24}", ref):
            raise ValueError("Unknown source")
        links[ref] = dict(origin="history", focus=focus)
    return dict(
        target="verify-implementation",
        links=links,
        focus=[focus],
        jev=verified,
        suite={
            split: [
                k
                for k, c in catalog.items()
                if c["split"] == split
                and (label == LABEL or c["topic"] in {"hidden", "exposed"})
            ]
            for split in ("opt", "validation", "holdout")
        },
    )
