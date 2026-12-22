import json
import tempfile
import unittest
from pathlib import Path

from events import ingest


class Collection(unittest.TestCase):
    def test_repeat_import_and_sensitive_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = {"example": {"topic": "comparison"}}
            event = dict(trial="a" * 32, role="baseline", sample="example", kind="miss")
            rows = [
                event,
                event,
                dict(event, kind="pass"),
                dict(event, token="PRIVATE"),
                dict(event, sample="PRIVATE"),
                dict(event, kind="PRIVATE"),
            ]
            (root / "events.jsonl").write_text(
                "".join(json.dumps(x) + "\n" for x in rows)
            )
            report = ingest(root, catalog)
            self.assertEqual(report["added"], 1)
            self.assertEqual(report["rejected"], 4)
            self.assertEqual(ingest(root, catalog)["added"], 0)
            self.assertEqual(report["issues"][0]["events"][0]["sample"], "example")
            self.assertNotIn(b"PRIVATE", (root / "issues.sqlite").read_bytes())
