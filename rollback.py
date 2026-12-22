"""Restore a verified pre-stream backup on explicit request only."""

import json
import os
import stat
import tempfile
from pathlib import Path
from conversations import digest


def rollback(path, folder):
    report = json.loads((folder / "report.json").read_text())
    original = (folder / "backup.md").read_bytes()
    current = path.read_bytes()
    if (
        report["path"] != str(path)
        or report["decision"] != "supported"
        or digest(original.decode()) != report["base"]
        or digest(current.decode()) != report["candidate"]
        or (folder / "original.local.md").read_bytes() != original
        or (folder / "candidate.local.md").read_bytes() != current
        or path.is_symlink()
        or path.stat().st_nlink != 1
    ):
        raise ValueError("Skill or backup does not match installed trial")
    before = folder / "before-rollback.md"
    if not before.exists():
        with before.open("xb") as stream:
            stream.write(current)
            stream.flush()
            os.fsync(stream.fileno())
    if before.read_bytes() != current:
        raise ValueError("Conflicting snapshot")
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(original)
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), stat.S_IMODE(path.stat().st_mode))
        if path.read_bytes() != current:
            raise ValueError("Skill changed")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    if path.read_bytes() != original:
        raise RuntimeError("Failed restoration")
    (folder / "rolled_back.json").write_text(
        json.dumps(dict(action="rolled_back", version=report["base"]))
    )
    return "rolled_back"
