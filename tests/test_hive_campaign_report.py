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

    def test_gateway_read_and_write_cache_fields_are_separate(self):
        rows = [
            {"cache_read_tokens": 3, "cache_write_tokens": 7},
            {"cache_read_tokens": 2, "cache_write_tokens": None},
        ]

        totals = REPORT.known_totals(rows, ("cache_read_tokens", "cache_write_tokens"))

        self.assertEqual(totals["cache_read_tokens"]["total"], 5)
        self.assertEqual(totals["cache_write_tokens"]["total"], None)
        self.assertEqual(totals["cache_write_tokens"]["known_only_subtotal"], 7)
        self.assertEqual(totals["cache_write_tokens"]["missing_count"], 1)

    def test_composition_cached_token_fallback_preserves_zero_and_null(self):
        job = {"composition": {"calls": {
            "top-level-zero": {"usage": {"cached_tokens": 0, "prompt_tokens_details": {"cached_tokens": 9}}},
            "nested-zero": {"usage": {"prompt_tokens_details": {"cached_tokens": 0}}},
            "unavailable": {"usage": {"prompt_tokens": 12}},
        }}}

        rows = {row["call_key"]: row for row in REPORT.call_stats(job)}

        self.assertEqual(rows["top-level-zero"]["cached_tokens"], 0)
        self.assertEqual(rows["nested-zero"]["cached_tokens"], 0)
        self.assertIsNone(rows["unavailable"]["cached_tokens"])


if __name__ == "__main__":
    unittest.main()
