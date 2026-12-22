"""Read-only model access to one in-memory transcript, by event number only."""

import json
import re
import sys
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
            description=description,
            annotations={
                "readOnlyHint": True,
                "destructiveHint": False,
                "openWorldHint": False,
            },
            inputSchema=dict(
                type="object",
                properties={k: {"type": v} for k, v in fields.items()},
                required=[next(iter(fields))],
                additionalProperties=False,
            ),
        )
        for name, description, fields in [
            (
                "read",
                "Read consecutive complete transcript events starting at 1-based event number. For long events continue with character offset.",
                dict(start="integer", count="integer", offset="integer"),
            ),
            (
                "find",
                "Search literal text in all events. Returns matching event numbers.",
                dict(text="string"),
            ),
            (
                "image",
                "View one embedded screenshot by 1-based image number.",
                dict(number="integer"),
            ),
        ]
    ]


def serve(bundle, trace):
    lines, images = materialize(bundle.read_text().rstrip("\n").split("\n"))

    def dispatch(method, params):
        if method == "initialize":
            return dict(
                protocolVersion=params["protocolVersion"],
                capabilities={"tools": {}},
                serverInfo=dict(name="archive", version="1"),
            )
        if method == "tools/list":
            return dict(tools=tools())
        if method == "ping":
            return {}
        if method != "tools/call":
            raise ValueError()
        a = params["arguments"]
        name = params["name"]
        if name == "read":
            n = a["start"]
            count = a.get("count", 1)
            offset = a.get("offset", 0)
            if not (1 <= n <= len(lines) and count > 0 and offset >= 0):
                raise ValueError()
            text = "\n".join(
                f"{i}: {line}" for i, line in enumerate(lines[n - 1 : n - 1 + count], n)
            )
            end = min(len(text), offset + 16000)
            result = [
                dict(
                    type="text",
                    text=text[offset:end]
                    + (
                        f"\nContinue same request at offset {end}"
                        if end < len(text)
                        else ""
                    ),
                )
            ]
            meta = dict(start=n, count=count, offset=offset, end=end)
        elif name == "find":
            hits = [
                i
                for i, line in enumerate(lines, 1)
                if a["text"].casefold() in line.casefold()
            ]
            result = [dict(type="text", text=json.dumps(hits))]
            meta = dict(hits=len(hits))
        elif name == "image" and 1 <= a["number"] <= len(images):
            mime, data = images[a["number"] - 1]
            result = [dict(type="image", mimeType="image/" + mime, data=data)]
            meta = dict(number=a["number"])
        else:
            raise ValueError()
        with trace.open("a") as log:
            print(json.dumps(dict(action=name, **meta)), file=log)
        return dict(content=result)

    for raw in sys.stdin:
        msg = json.loads(raw)
        if "id" not in msg:
            continue
        response = dict(jsonrpc="2.0", id=msg["id"])
        try:
            response["result"] = dispatch(msg["method"], msg.get("params", {}))
        except (KeyError, TypeError, ValueError, IndexError):
            response["error"] = dict(code=-32602, message="Invalid archive request")
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve(Path(sys.argv[1]), Path(sys.argv[2]))
