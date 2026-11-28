"""Suite-wide isolation (WO-01): existing tests drive hosted stubs, so they run under the development profile, and no test may touch the real campaign ledger.
tests/test_runtime_profile.py overrides both per test."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_runtime(monkeypatch, tmp_path_factory):
    import json
    lim = tmp_path_factory.mktemp("campaign") / "limits.json"
    lim.write_text(json.dumps({"t0": "2026-11-28T07:48:24Z", "total": 100000, "day_caps": [100000] * 5, "ledger": str(lim.with_name("attempts.jsonl"))}), encoding="utf-8")
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(lim))
