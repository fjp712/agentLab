"""Codex CLI provider for synthetic experiments. Only the final answer is retained."""
import subprocess
import tempfile
from pathlib import Path


def generate(prompt: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "answer"
        result = subprocess.run(
            ["codex", "exec", "--ephemeral", "--ignore-user-config",
             "--skip-git-repo-check", "--sandbox", "read-only",
             "--output-last-message", str(out), "-"],
            cwd=folder, input=prompt, text=True, timeout=180,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if result.returncode or not out.is_file() or not out.read_text().strip():
            raise RuntimeError("Codex CLI failed. Check codex login status and connectivity.")
        return out.read_text().strip()


def propose():
    return generate(
        "Do not use tools. A synthetic UI audit skill has a single line: "
        "checks: presence. The trace missed a changed field value and a private field "
        "displayed to a guest. Return only one corrected line: checks: followed by "
        "a comma-separated subset of presence, equality, visibility. Keep working checks."
    )
