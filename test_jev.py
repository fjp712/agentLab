import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bridge import route
from history import FORMAT
from jev import predict, token, parse, OPTIONS, payload, categories


def answer(choice):
    return {
        "model": "jev-1.14.0",
        "answers": {
            "route": {
                "type": "choice",
                "choice": choice,
                "probabilities": {k: int(k == choice) for k in OPTIONS},
                "confidence": 1.0,
            }
        },
    }


class JevTests(unittest.TestCase):
    def test_request(self):
        with patch("jev.http.client.HTTPSConnection") as https:
            conn = https.return_value
            res = conn.getresponse.return_value
            res.status = 200
            res.read.return_value = json.dumps(answer("verification")).encode()
            self.assertEqual(predict("audit", "dummy")["choice"], "verification")
            https.assert_called_once_with("api.typesafe.ai", timeout=30)
            method, url, body, headers = conn.request.call_args.args
            self.assertEqual((method, url), ("POST", "/v1/systemone"))
            data = json.loads(body)
            self.assertEqual(data["model"], "jev-latest")
            self.assertEqual(data["questions"]["route"]["type"], "choice")
            self.assertEqual(headers["Authorization"], "Bearer dummy")
            res.status = 401
            with self.assertRaises(SystemExit) as error:
                predict("audit", "PRIVATE")
            self.assertNotIn("PRIVATE", str(error.exception))

    def test_no_credential(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("jev.__file__", str(Path(tmp) / "jev.py")),
            patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}),
        ):
            with self.assertRaises(SystemExit):
                token()
            env = Path(tmp) / ".env"
            env.write_text("TYPESAFE_API_KEY=dummy\n")
            env.chmod(0o600)
            self.assertEqual(token(), "dummy")

    def test_no_free_text(self):
        with self.assertRaises(KeyError):
            payload("PRIVATE")
        with self.assertRaises(ValueError):
            parse(answer("PRIVATE"))
        broken = answer("tool")
        broken["answers"]["route"]["confidence"] = float("nan")
        with self.assertRaises(ValueError):
            parse(broken)

    def test_routing(self):
        index = {
            "version": FORMAT,
            "files": {
                "PRIVATE": {
                    "stats": {},
                    "day": "PRIVATE",
                    "findings": [
                        ["correction", "verification", 1, 1, 1],
                        ["correction", "scope", 2, 2, 1],
                    ],
                }
            },
        }
        self.assertNotIn(
            "PRIVATE", json.dumps([payload(label) for label in categories(index)])
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "history.json").write_text(json.dumps(index))
            for choice, expected in [("verification", 1), ("other", 0)]:
                (folder / "jev.json").write_text(
                    json.dumps({k: parse(answer(choice)) for k in categories(index)})
                )
                plan = route([], folder, True)
                self.assertEqual(len(plan["links"]), expected)
                self.assertNotIn("PRIVATE", json.dumps(plan))
