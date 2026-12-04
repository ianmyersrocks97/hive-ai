import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hive_campaign_report.py"
SPEC = importlib.util.spec_from_file_location("hive_campaign_report", SCRIPT)
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)


class KnownTotalsTests(unittest.TestCase):
    def test_mixed_known_and_missing_values_keep_partial_subtotal_explicit(self):
        rows = [
            {"model_calls": 2, "input_tokens": 100, "active_s": 1.5},
            {"model_calls": None, "input_tokens": 40, "active_s": 2.5},
            {"model_calls": 0, "input_tokens": None, "active_s": None},
        ]

        totals = REPORT.known_totals(rows, ("model_calls", "input_tokens", "active_s"))

        self.assertEqual(totals["model_calls"], {
            "total": None, "known_only_subtotal": 2, "known_count": 2,
            "missing_count": 1, "contributor_count": 3,
        })
        self.assertEqual(totals["input_tokens"]["total"], None)
        self.assertEqual(totals["input_tokens"]["known_only_subtotal"], 140)
        self.assertEqual(totals["active_s"]["known_only_subtotal"], 4.0)
        self.assertEqual(totals["active_s"]["missing_count"], 1)

    def test_complete_zero_is_not_missing(self):
        self.assertEqual(REPORT.known_totals([{"calls": 0}, {"calls": 0}], ("calls",))["calls"], {
            "total": 0, "known_only_subtotal": 0, "known_count": 2,
            "missing_count": 0, "contributor_count": 2,
        })


if __name__ == "__main__":
    unittest.main()
