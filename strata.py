"""Connect to a Strata desktop-owned loopback instance. Never launch a server."""

import json
import os
from pathlib import Path
import re
import subprocess

CLI = "/Applications/Strata.app/Contents/Resources/control/bin/strata"


def desktop(profile, root):
    if not re.fullmatch(r"app-[0-9]+", profile):
        raise ValueError("Expected a Strata desktop profile")
    directory = (Path.home() / ".strata/data/native-instances").resolve()
    try:
        meta = json.loads(
            subprocess.check_output(
                [CLI, "profile", "show", profile], stderr=subprocess.DEVNULL, timeout=10
            )
        )
        path = Path(meta["profile"]["source_config"])
        if (
            path.parent != directory
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077
        ):
            raise ValueError("Invalid desktop instance")
        cfg = json.loads(path.read_text())
        if (
            cfg.get("host") != "127.0.0.1"
            or not cfg.get("api_key")
            or not 1 <= int(cfg["port"]) <= 65535
            or not re.fullmatch("[a-zA-Z0-9_.-]+", cfg["model_name"])
        ):
            raise ValueError("Invalid desktop configuration")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        raise SystemExit(
            "Load a local model in Strata Desktop and select its active app profile."
        ) from None
    return dict(
        port=cfg["port"],
        api_key=cfg["api_key"],
        model_name=cfg["model_name"],
        audit=root / "strata.jsonl",
        profile=profile,
    )
