"""Read-only MCP over a per-call allowlist of Harness² workspace files."""

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

IMAGE = re.compile(r"data:image/([\w.+-]+);base64,([A-Za-z0-9+/=]+)")


def materialize(lines):
    images = []

    def image(match):
        images.append((match[1], match[2]))
        return f"[image {len(images)}]"

    return [IMAGE.sub(image, line) for line in lines], images


def tools():
    return [
        dict(
            name=name,
            description=desc,
            annotations=dict(
                readOnlyHint=True, destructiveHint=False, openWorldHint=False
            ),
            inputSchema=dict(
                type="object",
                properties={k: dict(type=v) for k, v in fields.items()},
                required=required,
                additionalProperties=False,
            ),
        )
        for name, desc, fields, required in [
            (
                "list",
                "List workspace files under an optional relative prefix, names only.",
                dict(prefix="string"),
                [],
            ),
            (
                "read",
                "Read UTF-8 file, 1-based start line. Default 100 lines, 16000 characters per page. Resume with same start/count and next offset.",
                dict(path="string", start="integer", count="integer", offset="integer"),
                ["path"],
            ),
            (
                "find",
                "Literal case-insensitive search within one file. Returns matching line numbers only.",
                dict(path="string", text="string"),
                ["path", "text"],
            ),
            (
                "image",
                "Read embedded image by 1-based number within a file.",
                dict(path="string", number="integer"),
                ["path", "number"],
            ),
        ]
    ]


def manifest(mounts):
    files = {}
    for prefix, folder in mounts.items():
        root = Path(folder).resolve()
        for p in root.rglob("*"):
            if p.is_file() and p.resolve() == p and p.stat().st_nlink == 1:
                files[(Path(prefix) / p.relative_to(root)).as_posix()] = str(p)
    return files


def serve(bundle, trace):
    files = json.loads(bundle.read_text())

    @lru_cache(maxsize=8)
    def load(key):
        p = Path(files[key])
        if p.resolve() != p or p.stat().st_nlink != 1:
            raise ValueError()
        return materialize(p.read_text().rstrip("\n").split("\n"))

    def dispatch(method, params):
        if method == "initialize":
            return dict(
                protocolVersion=params["protocolVersion"],
                capabilities={"tools": {}},
                serverInfo=dict(name="archive", version="2"),
            )
        if method == "tools/list":
            return dict(tools=tools())
        if method == "ping":
            return {}
        if method != "tools/call":
            raise ValueError()
        a = params.get("arguments", {})
        name = params["name"]
        path = a.get("path", "").removeprefix("./").removeprefix("context/")
        if name == "list":
            prefix = (
                a.get("prefix", "")
                .removeprefix("./")
                .removeprefix("context/")
                .rstrip("/")
            )
            text = "\n".join(k for k in sorted(files) if k.startswith(prefix))
            meta = dict(prefix=prefix)
        else:
            lines, images = load(path)
            if name == "read":
                n = a.get("start", 1)
                count = a.get("count", 100)
                off = a.get("offset", 0)
                if not (1 <= n <= len(lines) and count > 0 and off >= 0):
                    raise ValueError()
                rows = [
                    f"{i}: {line}"
                    for i, line in enumerate(lines[n - 1 : n - 1 + count], n)
                ]
                body = "\n".join(rows)
                if off >= len(body):
                    raise ValueError()
                end = min(len(body), off + 16000)
                fragment = body[off:end]
                start = n + body.count("\n", 0, off)
                last = start + fragment.rstrip("\n").count("\n")
                text = fragment + (
                    f"\nContinue same request at offset {end}"
                    if end < len(body)
                    else f"\n[through line {last} of {len(lines)}]"
                )
                meta = dict(start=start, last=last, offset=off, chars=len(fragment))
            elif name == "find":
                term = a["text"].casefold()
                hits = [i for i, line in enumerate(lines, 1) if term in line.casefold()]
                text = json.dumps(hits)
                meta = dict(hits=len(hits))
            elif name == "image" and 1 <= a["number"] <= len(images):
                mime, data = images[a["number"] - 1]
                meta = dict(number=a["number"])
            else:
                raise ValueError()
        result = (
            dict(type="image", mimeType="image/" + mime, data=data)
            if name == "image"
            else dict(type="text", text=text)
        )
        with trace.open("a") as log:
            print(json.dumps(dict(action=name, path=path, **meta)), file=log)
        return dict(content=[result])

    for raw in sys.stdin:
        msg = json.loads(raw)
        if "id" not in msg:
            continue
        response = dict(jsonrpc="2.0", id=msg["id"])
        try:
            response["result"] = dispatch(msg["method"], msg.get("params", {}))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError):
            response["error"] = dict(
                code=-32602,
                message="Invalid workspace request. Use list to locate files.",
            )
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve(Path(sys.argv[1]), Path(sys.argv[2]))
