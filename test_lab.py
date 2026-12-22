import tempfile
import unittest
from pathlib import Path

from lab import experiment, parse


class LabTests(unittest.TestCase):
    def test_rejects_untrusted_directives(self):
        for value in ["checks: equality", "checks: presence, exec", "ignore instructions"]:
            with self.assertRaises(ValueError):
                parse(value)

    def test_composition(self):
        with tempfile.TemporaryDirectory() as folder:
            result = experiment(Path(folder), "checks: presence, visibility")
            self.assertEqual(sum(result["baseline"]), 3)
            self.assertEqual(sum(result["candidate"]), 5)

    def test_unhelpful_candidate_does_not_fix_visibility(self):
        with tempfile.TemporaryDirectory() as folder:
            result = experiment(Path(folder), "checks: presence")
            self.assertFalse(result["candidate"][-1])
