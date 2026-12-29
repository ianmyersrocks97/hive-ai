"""Suite-wide isolation (WO-01): existing tests drive hosted stubs, so they run under the development profile, and no test may touch the real campaign ledger.
tests/test_runtime_profile.py overrides both per test."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_runtime(monkeypatch, tmp_path_factory):
    isolate(monkeypatch, tmp_path_factory)


def isolate(monkeypatch, tmp_path_factory):
    """Also for module-scoped fixtures, which run BEFORE the autouse fixture: call it inside pytest.MonkeyPatch.context()."""
    import json, subprocess, time
    lim = tmp_path_factory.mktemp("campaign") / "limits.json"
    # Generic HTTP fixtures start on day zero; explicit expiry/day-cap tests
    # provide their own pinned limits and clock.
    lim.write_text(json.dumps({"t0": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "total": 100000, "day_caps": [100000] * 5, "ledger": str(lim.with_name("attempts.jsonl"))}), encoding="utf-8")
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")  # resource leases book on the test's own store (rf- leases); canonical-store tests unset it and point RL.AMEND_FILE at a tmp config
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(lim))
    monkeypatch.setenv("HIVE_SWAP_DIR", str(lim.with_name("swap")))  # no test sees or creates the machine-wide GPU swap folder
    from hive import gpu_swap

    def no_gpu(*a, **k):
        raise AssertionError("a test tried to run HexGenieOS big_model")

    monkeypatch.setattr(gpu_swap, "_big", no_gpu)
    monkeypatch.setattr(gpu_swap, "_loaded", lambda *a: None)  # nor asks a real LM Studio what is loaded
    from hive import supervisor
    monkeypatch.setattr(supervisor, "_obs_active", lambda: False)  # nor depends on OBS being open on this PC
    monkeypatch.setattr(supervisor, "_idle_jobs", lambda: {"jobs": []})  # an idle step in a test stays idle
    from hive import resource_leases
    real_run, rows = subprocess.run, resource_leases._lms_resident_rows

    def no_lms(*a, **k):
        if subprocess.run is real_run: raise AssertionError("a test tried to read the real LM Studio inventory (lms ps)")
        return rows(*a, **k)   # a test that fakes the lms process itself

    monkeypatch.setattr(resource_leases, "_lms_resident_rows", no_lms)
    from hive import m2_model
    m2_model.init_attempts()  # the attempt ledger starts with a genesis line + head file (a missing ledger refuses every live call)


def pin_ref_resolve_1_0_0(mp):
    """Substitute site.ref-resolve 1.0.0 (one input, suite/) in the repo contract scan, so get / contracts / contracts_for_gap all agree. `mp` is a MonkeyPatch."""
    import copy
    from hive import capcontract as CC
    real, v1 = CC._scan, CC.load(CC.CAPS / "site.ref-resolve" / "contract-1.0.0.json")

    def scan():
        good, bad = real()
        if "site.ref-resolve" in good:
            good["site.ref-resolve"] = copy.deepcopy(v1)
        return good, bad
    mp.setattr(CC, "_scan", scan)


@pytest.fixture
def ref_resolve_1_0_0(monkeypatch):
    """For tests that pin site.ref-resolve 1.0.0: the repo contract is 1.1.0 since c5d WO-06 (the 1.0.0 file is contract-1.0.0.json, what admitted v1 statements embed)."""
    pin_ref_resolve_1_0_0(monkeypatch)
