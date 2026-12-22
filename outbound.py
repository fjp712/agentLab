"""One-way text projection. No tool bodies, attachments or filesystem access."""

import re

OMIT = "[已省略]"
BLOCK = re.compile(
    r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[ \t]*$|\Z)|-----BEGIN [^\n]*KEY-----.*?(?:-----END [^\n]*KEY-----|\Z)"
)
UNSAFE = re.compile(
    r"密码|口令|密钥|凭据|令牌|账号|帳號|登录名|用户名|验证码|认证信息|"
    r"password|passwd|passphrase|secret|token|api[_ -]?key|authorization|bearer|cookie|credential|user_?name|"
    r"data:image|image_url|base64|!\[|<img|\.(?:jpg|jpeg|png|gif|webp)\b|"
    r"\b(?:const|let|var|function|class|import|export|def|return|async|await|curl|sudo|npm|pnpm|python3?|git)\s+|"
    r"\b(?:SELECT|INSERT|DELETE|UPDATE)\b.*\b(?:FROM|INTO|SET)\b|"
    r"[{};]|=>|\w+\s*\([^)]*\)|[\w.-]+\s*=(?!=)|</?\w+[^>]*>|"
    r"\b(?:\d+\.){3}\d+|[A-Za-z0-9_+/-]{22,}|\b\d{6,}\b|\bsk-[\w-]+",
    re.I,
)
INLINE = re.compile(r"`+[^`\n]*`+|https?://\S+|[\w.+-]+@[\w.-]+|(?:/Users/|/home/)\S+")


def project(text):
    cleaned = BLOCK.sub(OMIT, text)
    lines = []
    pending_value = False
    for line in cleaned.splitlines():
        if pending_value:
            if line.strip():
                pending_value = False
            lines.append(OMIT)
            continue
        if re.search(
            r"(?:账号|密码|密钥|口令|token|api[_ -]?key|password|authorization|secret|username)\s*[:：=]\s*$",
            line,
            re.I,
        ):
            pending_value = True
        if UNSAFE.search(line):
            line = OMIT
        else:
            line = INLINE.sub(OMIT, line)
        lines.append(line)
    return "\n".join(lines)


def history_view(item):
    # The editor may see outcomes; fresh executions never receive this record.
    return dict(
        progress=[project(msg) for _, msg in item.get("progress", [])],
        final=project(item["answer"]),
        tools=dict(item["tools"]),
        observations=[
            dict(line=e["line"], status=e["status"]) for e in item["evidence"]
        ],
    )


def task(item):
    goal = project(item["request"])
    if not goal.replace(OMIT, "").strip():
        return None
    from history import fingerprint

    return dict(
        id=item["id"],
        source=item["source"],
        prefix=dict(goal=goal),
        input=dict(goal=goal),
        pattern=goal,
        topic=fingerprint(goal),
        expected=None,
        status="eligible",
        history=history_view(item),
    )
