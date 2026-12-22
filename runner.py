"""One stateless call per batch. No workspace mounted in the prompt."""

import json
import sys
import subprocess
import tempfile
import time
from pathlib import Path


class CallError(RuntimeError):
    pass


def invoke(prompt, model, timeout=600, *, archive=None, trace=None):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out"
        cmd = [
            "codex",
            "exec",
            "--json",
            "--ignore-user-config",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--model",
            model,
            "-c",
            'web_search="disabled"',
            "-c",
            'model_reasoning_effort="low"',
            "--output-last-message",
            str(out),
        ]
        for feature in (
            "apps",
            "memories",
            "multi_agent",
            "shell_tool",
            "unified_exec",
        ):
            cmd.extend(["--disable", feature])
        if archive is not None:
            from archive_reader import manifest

            workspace = Path(tmp) / "files.json"
            workspace.write_text(json.dumps(manifest(archive)))
            args = [
                str(Path(__file__).with_name("archive_reader.py").resolve()),
                str(workspace),
                str(trace.resolve()),
            ]
            cmd.extend(
                [
                    "-c",
                    f"mcp_servers.archive={{command={json.dumps(sys.executable)},args={json.dumps(args)},required=true}}",
                ]
            )
        start = time.monotonic()
        try:
            result = subprocess.run(
                cmd + ["-"],
                input=prompt,
                text=True,
                cwd=tmp,
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise CallError("timeout") from None
        except OSError:
            raise CallError("execution_error") from None
        usage = None
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item", {})
            if item.get("type") == "mcp_tool_call" and (
                archive is None or item.get("server") != "archive"
            ):
                raise CallError("tool_use")
            if item.get("type") in {
                "command_execution",
                "web_search",
                "file_change",
                "collab_tool_call",
            }:
                raise CallError("tool_use")
            if event.get("type") == "turn.completed":
                usage = event.get("usage")
        if result.returncode or not out.is_file():
            raise CallError("execution_error")
        payload = out.read_text().strip().removeprefix("```json").removesuffix("```")
        try:
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise CallError("invalid_output") from None
        return data, {"seconds": round(time.monotonic() - start, 2), "usage": usage}
