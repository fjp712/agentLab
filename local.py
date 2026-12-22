"""Pure field checks for reading earlier diagnostic records."""

import re

FIELDS = ("goal", "action", "feedback", "criterion", "pattern")


def present(value):
    return isinstance(value, str) and bool(value.strip())


def safe(value):
    return (
        isinstance(value, str)
        and bool(value.strip())
        and not re.search(
            r"[/\\@`]|https?:|(?:\d+\.){3}\d+|[A-Za-z0-9_-]{24,}|\b(?:password|token|secret|bearer|api.key)\b|密码|密钥|\d{10,}|[\x00-\x08]",
            value,
            re.I,
        )
    )


class ExportBlocked(ValueError):
    """Report the field and reason without logging its value."""

    def __init__(self, field, reason):
        super().__init__(field, reason)
        self.field = field
        self.reason = reason


def screen(item, answer):
    """External payload only. Never reject or rewrite a local draft here."""
    if not isinstance(answer, dict):
        raise ValueError("invalid object")
    summary = {k: answer.get(k) for k in FIELDS}
    for key, value in summary.items():
        if not safe(value):
            raise ExportBlocked(key, "unsafe format")
    raw = "\n".join(
        [item.get(k, "") for k in ("request", "answer", "feedback", "next_message")]
        + [e["text"] for e in item.get("evidence", [])]
    )
    for key, v in summary.items():
        if v != "未知" and (
            v in raw or any(v[i : i + 10] in raw for i in range(len(v) - 9))
        ):
            raise ExportBlocked(key, "verbatim overlap")
    quote = answer.get("quote")
    anchored = (
        isinstance(quote, str)
        and bool(quote.strip())
        and quote in (item.get("next_message") or item["feedback"])
    )
    relation = answer.get("relation")
    if relation not in ("correction", "confirmed", "extension", "uncertain"):
        raise ValueError("invalid relation")
    return dict(summary=summary, relation=relation, anchored=anchored)
