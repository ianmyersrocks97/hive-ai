"""P05 usage semantics: fixture observations only (no model, no endpoint, no canonical Store)."""
import copy
import json

import pytest

from hive import harness_proxy as HP
from hive import usage_ledger as U

OA, AN, NATIVE = "openai_chat", "anthropic_messages", "opencode_native"


def obs(raw, *, profile=OA, inv="inv", req="r1", oid=None, **kw):
    return U.normalize_usage(raw, endpoint_profile=profile, invocation_id=inv, request_id=req, observation_id=oid or f"{inv}:{req}:o", **kw)


def oa(p, c, cached=None, reasoning=None):
    r = {"prompt_tokens": p, "completion_tokens": c}
    if cached is not None:
        r["prompt_tokens_details"] = {"cached_tokens": cached}
    if reasoning is not None:
        r["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    return r


# ---- normalization -------------------------------------------------------------------------------------------------

def test_missing_usage_is_unknown_not_zero_and_raw_is_preserved():
    o = obs(None)
    assert o["raw"] is None and all(o["fields"][f] is None for f in U.AGG_FIELDS)
    assert o["issues"] == ["usage_missing"] and o["coverage"]["overall"] == "unknown"
    raw = {"prompt_tokens": 10, "completion_tokens": 2, "extra": {"vendor": [1, 2]}}
    o = obs(raw)
    assert o["raw"] == raw and o["raw"] is not raw


def test_explicit_zero_differs_from_absent_and_cache_is_independent_of_input_output():
    zero = obs(oa(100, 5, cached=0))
    assert (zero["fields"]["cache_read"], zero["presence"]["cache_read"]) == (0, "reported")
    assert (zero["fields"]["fresh_input"], zero["presence"]["fresh_input"]) == (100, "derived")
    missing = obs(oa(100, 5))
    assert (missing["fields"]["cache_read"], missing["presence"]["cache_read"]) == (None, "absent")
    assert missing["fields"]["fresh_input"] is None   # unknown cache means the fresh split is unknown too
    assert (missing["coverage"]["input"], missing["coverage"]["output"], missing["coverage"]["cache"]) == ("complete", "complete", "unknown")
    assert missing["presence"]["cache_write"] == "not_exposed"   # the endpoint cannot report it: distinct from absent
    explicit_null = obs({"prompt_tokens": 7, "completion_tokens": 1, "prompt_tokens_details": {"cached_tokens": None}})
    assert explicit_null["fields"]["cache_read"] is None and explicit_null["presence"]["cache_read"] == "absent"


@pytest.mark.parametrize("bad", [True, -1, 1.5, 5.0, "7", float("nan"), [3]])
def test_invalid_counters_are_never_coerced(bad):
    o = obs({"prompt_tokens": bad, "completion_tokens": 4})
    assert o["fields"]["input_total"] is None and o["presence"]["input_total"] == "invalid" and "input_total_invalid" in o["issues"]
    assert o["fields"]["output"] == 4


def test_cache_exceeding_input_is_invalid_not_clamped():
    o = obs(oa(10, 1, cached=11))
    assert o["fields"]["cache_read"] is None and o["presence"]["cache_read"] == "invalid" and o["fields"]["fresh_input"] is None
    assert "cache_read_exceeds_input_total" in o["issues"]


def test_endpoint_cache_semantics_subset_versus_disjoint():
    sub = obs(oa(100, 10, cached=40))                       # cache is a SUBSET of prompt_tokens
    assert (sub["fields"]["input_total"], sub["fields"]["fresh_input"], sub["fields"]["cache_read"]) == (100, 60, 40)
    dis = obs({"input_tokens": 10, "cache_read_input_tokens": 80, "cache_creation_input_tokens": 5, "output_tokens": 7}, profile=AN)   # DISJOINT buckets
    assert (dis["fields"]["fresh_input"], dis["fields"]["cache_read"], dis["fields"]["cache_write"], dis["fields"]["input_total"]) == (10, 80, 5, 95)
    assert dis["presence"]["input_total"] == "derived"
    partial = obs({"input_tokens": 10, "output_tokens": 7}, profile=AN)   # without cache counters the true input is unknown, not 10
    assert partial["fields"]["input_total"] is None and partial["coverage"]["cache"] == "unknown"


def test_endpoint_reasoning_semantics_included_versus_disjoint():
    inc = obs(oa(10, 20, reasoning=5))
    assert (inc["fields"]["output"], inc["fields"]["reasoning"], inc["fields"]["output_total"]) == (20, 5, 20)
    assert obs(oa(10, 3, reasoning=5))["presence"]["reasoning"] == "invalid"   # included reasoning cannot exceed output
    nat = obs({"input": 3, "output": 20, "reasoning": 5, "cache": {"read": 1, "write": 0}}, profile=NATIVE)
    assert nat["fields"]["output_total"] == 25 and nat["added_to_gateway"] is False and nat["authority"] == "native_harness"
    assert obs({"input": 3, "output": 20, "cache": {"read": 1, "write": 0}}, profile=NATIVE)["fields"]["output_total"] is None   # reasoning unreported -> total unknown


def test_identity_and_scope_arguments_are_validated():
    with pytest.raises(ValueError):
        obs({}, req="")
    with pytest.raises(ValueError):
        obs({}, mode="running")
    with pytest.raises(ValueError):
        obs({}, included_request_ids=["a"])           # request scope cannot include others
    with pytest.raises(ValueError):
        obs({}, scope="parent", included_request_ids="abc")
    with pytest.raises(ValueError):
        U.normalize_usage({}, endpoint_profile="nope", invocation_id="i", request_id="r", observation_id="o")


# ---- aggregation ---------------------------------------------------------------------------------------------------

def test_retry_is_a_distinct_request_but_exact_receipt_redelivery_is_not():
    a = obs(oa(100, 10, 0), req="r1", oid="d1")
    retry = obs(oa(100, 10, 0), req="r2", oid="d2")           # same numbers, a real retry: counted
    again = obs(oa(100, 10, 0), req="r1", oid="d1")           # the same delivery again
    alias = obs(oa(100, 10, 0), req="r1", oid="d9")           # same receipt under another delivery id
    agg = U.aggregate_usage([a, retry, again, alias])
    assert agg["fields"]["input_total"] == 200 and agg["fields"]["output_total"] == 20 and agg["units"] == 2
    assert agg["duplicates"] == ["d1", "d9"] and agg["counted"][0]["observation_ids"] == ["d1", "d9"]
    assert agg["coverage"] == "complete" and agg["cache_coverage"] == "complete" and agg["fields"]["cache_read"] == 0


def test_conflicting_duplicate_is_refused():
    a = obs(oa(100, 10, 0), oid="d1")
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([a, obs(oa(101, 10, 0), oid="d1")])                  # delivery id reused with a different payload
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([a, obs(oa(101, 10, 0), oid="other")])               # same request, different payload
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([a, obs(oa(100, 10, 0), req="r2", oid="d1")])        # delivery id reused for another request


def test_missing_zero_and_known_lower_bound_never_become_a_total():
    full, nousage, zero = obs(oa(100, 10, 20), req="a"), obs(None, req="b"), obs(oa(0, 0, 0), req="c")
    agg = U.aggregate_usage([full, nousage, zero])
    assert agg["fields"]["input_total"] is None and agg["known"]["input_total"] == 100 and agg["coverage"] == "partial"
    assert agg["field_coverage"]["cache_read"] == "partial" and agg["known"]["cache_read"] == 20
    assert U.aggregate_usage([zero])["fields"]["input_total"] == 0                 # explicit zero is a real total
    assert U.aggregate_usage([])["coverage"] == "none" and U.aggregate_usage([])["fields"]["input_total"] is None


def test_cumulative_replaces_instead_of_summing_and_chains_prior():
    first = obs(oa(10, 1, 0), mode="cumulative", oid="c1")
    second = obs(oa(30, 5, 0), mode="cumulative", oid="c2", prior=first)
    third = obs(oa(60, 9, 0), mode="cumulative", oid="c3", prior=second)
    agg = U.aggregate_usage([first, second, third])
    assert (agg["fields"]["input_total"], agg["fields"]["output_total"], agg["units"]) == (60, 9, 1)
    assert third["cumulative"] == {"prior_observation_id": "c2", "regressed_fields": [], "reset": None}
    with pytest.raises(ValueError):
        obs(oa(1, 1, 0), mode="cumulative", prior=obs(oa(1, 1, 0), req="other", mode="cumulative"))


def test_cumulative_regression_without_epoch_is_unknown_reset_but_declared_epoch_sums():
    a = obs(oa(50, 4, 0), mode="cumulative", oid="c1")
    b = obs(oa(20, 1, 0), mode="cumulative", oid="c2", prior=a)                      # counters went DOWN with no declared epoch
    assert b["cumulative"]["reset"] == "unknown" and "input_total" in b["cumulative"]["regressed_fields"]
    agg = U.aggregate_usage([a, b])
    assert agg["fields"]["input_total"] is None and agg["known"]["input_total"] == 50 and agg["reset_unknown"][0]["request_id"] == "r1"
    profile = dict(U.PROFILES[OA], epoch="session")
    mk = lambda raw, oid, prior=None: U.normalize_usage(raw, endpoint_profile=profile, invocation_id="inv", request_id="r1", observation_id=oid, mode="cumulative", prior=prior)  # noqa: E731
    e1 = mk(dict(oa(50, 4, 0), session=1), "e1")
    e2 = mk(dict(oa(20, 1, 0), session=2), "e2", e1)
    assert e2["cumulative"]["reset"] == "declared_epoch"
    assert U.aggregate_usage([e1, e2])["fields"]["input_total"] == 70                # finished epoch 50 + current 20
    e3 = mk(dict(oa(15, 1, 0), session=2), "e3", e2)
    assert U.aggregate_usage([e1, e2, e3])["fields"]["input_total"] is None          # a regression INSIDE the new epoch is unknown again


def test_cumulative_latest_missing_field_is_unknown():
    a = obs(oa(50, 4, 7), mode="cumulative", oid="c1")
    b = obs(oa(60, 5), mode="cumulative", oid="c2", prior=a)                         # later snapshot stopped reporting cache
    agg = U.aggregate_usage([a, b])
    assert agg["fields"]["input_total"] == 60 and agg["fields"]["cache_read"] is None and agg["known"]["cache_read"] == 7


def test_nested_parent_covers_children_without_double_count():
    c1, c2, outside = obs(oa(10, 1, 0), req="c1"), obs(oa(20, 2, 0), req="c2"), obs(oa(5, 1, 0), req="x")
    parent = obs(oa(35, 4, 0), req="turn", scope="parent", included_request_ids=["c1", "c2", "c3"])   # c3 never reported separately
    agg = U.aggregate_usage([c1, c2, parent, outside])
    assert agg["fields"]["input_total"] == 40 and agg["fields"]["output_total"] == 5          # 35 (parent) + 5 (outside), children not re-added
    assert sorted(c["request_id"] for c in agg["covered"]) == ["c1", "c2"] and {c["covered_by"] for c in agg["covered"]} == {"turn"}
    grand = obs(oa(100, 9, 0), req="session", scope="parent", included_request_ids=["turn"])   # transitive
    agg = U.aggregate_usage([c1, c2, parent, grand])
    assert agg["fields"]["input_total"] == 100 and agg["units"] == 1
    # a parent that did not report a field never lets covered children fill it in as an exact total
    blind = obs(None, req="turn", scope="parent", included_request_ids=["c1"])
    agg = U.aggregate_usage([c1, blind])
    assert agg["fields"]["input_total"] is None and agg["known"]["input_total"] == 0


def test_overlapping_parent_claims_become_unknown_and_cycles_are_refused():
    a = obs(oa(30, 3, 0), req="A", scope="parent", included_request_ids=["c1"])
    b = obs(oa(50, 5, 0), req="B", scope="parent", included_request_ids=["c1", "c2"])
    agg = U.aggregate_usage([obs(oa(1, 1, 0), req="c1"), a, b])
    assert agg["fields"]["input_total"] is None and len(agg["overlap_unknown"]) == 2
    x = obs(oa(1, 1, 0), req="X", scope="parent", included_request_ids=["Y"])
    y = obs(oa(1, 1, 0), req="Y", scope="parent", included_request_ids=["X"])
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([x, y])
    assert U.aggregate_usage([obs(oa(7, 1, 0), inv="i1"), obs(oa(9, 1, 0), inv="i2")])["fields"]["input_total"] == 16   # coverage never crosses invocations


def test_native_totals_are_reported_but_never_added_to_the_gateway_total():
    gw = obs(oa(100, 10, 0), req="g")
    nat = obs({"input": 40, "output": 8, "reasoning": 2, "cache": {"read": 60, "write": 0}}, profile=NATIVE, req="n")
    agg = U.aggregate_usage([gw, nat])
    assert agg["fields"]["input_total"] == 100 and agg["units"] == 1
    assert agg["native"]["added_to_gateway"] is False and agg["native"]["fields"]["input_total"] == 100 and agg["native"]["fields"]["output_total"] == 10
    assert "native" not in U.aggregate_usage([gw])


def test_cost_observed_vs_estimate_vs_unknown():
    priced = dict(U.PROFILES[AN], pricing={"fresh_input": 3.0, "cached_read": 0.3, "cache_write": 3.75, "output": 15.0}, cost="cost_usd")
    raw = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0, "output_tokens": 1_000_000}
    est = obs(raw, profile=priced)
    assert est["cost"]["observed_usd"] is None and est["cost"]["estimated_usd"] == pytest.approx(18.3) and est["cost"]["status"] == "estimated"
    seen = obs(dict(raw, cost_usd=0.5), profile=priced, req="r2")
    assert seen["cost"]["status"] == "observed" and seen["cost"]["observed_usd"] == 0.5 and seen["cost"]["estimated_usd"] == pytest.approx(18.3)
    agg = U.aggregate_usage([est, seen])
    assert agg["cost"]["observed_usd"] is None and agg["cost"]["observed_known_usd"] == 0.5 and agg["cost"]["estimated_usd"] == pytest.approx(36.6)   # one observed does not make both observed
    assert U.aggregate_usage([seen])["cost"]["observed_usd"] == 0.5 and U.aggregate_usage([seen])["cost"]["status"] == "observed"
    unpriced = obs(oa(10, 1, 0))
    assert unpriced["cost"] == {"observed_usd": None, "observed_status": "not_exposed", "estimated_usd": None, "status": "unknown"}
    assert obs(dict(raw, cost_usd=-1), profile=priced)["cost"]["observed_status"] == "invalid"
    # cache-write unreported while priced > 0 leaves the estimate unknown instead of zero
    assert obs({"input_tokens": 1, "cache_read_input_tokens": 1, "output_tokens": 1}, profile=priced)["cost"]["estimated_usd"] is None


def test_edited_observation_is_refused():
    o = obs(oa(100, 10, 0))
    forged = copy.deepcopy(o)
    forged["fields"]["input_total"] = 1
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([forged])
    forged = copy.deepcopy(o)
    forged["raw"]["prompt_tokens"] = 1
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([forged])
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([{"schema": "x"}])


def test_missing_snapshot_cannot_hide_a_cumulative_regression():
    a, gap, low = (obs(r, mode="cumulative", oid=o) for r, o in ((oa(10, 1, 0), "c1"), (None, "c2"), (oa(5, 1, 0), "c3")))
    agg = U.aggregate_usage([a, gap, low])
    assert agg["fields"]["input_total"] is None and agg["known"]["input_total"] == 10
    assert agg["reset_unknown"][0]["request_id"] == "r1" and "input_total" in agg["reset_unknown"][0]["fields"]
    # a gap followed by a normal increase is still just a gap: the latest value is exact
    assert U.aggregate_usage([a, gap, obs(oa(12, 1, 0), mode="cumulative", oid="c4")])["fields"]["input_total"] == 12


def test_missing_epoch_does_not_declare_a_reset_or_double_count():
    profile = dict(U.PROFILES[OA], epoch="session")
    def mk(raw, oid, prior=None):
        return U.normalize_usage(raw, endpoint_profile=profile, invocation_id="epoch-gap", request_id="r1", observation_id=oid, mode="cumulative", prior=prior)
    first = mk(dict(oa(10, 1, 0), session="a"), "first")
    gap = mk(None, "gap", first)
    assert gap["cumulative"]["reset"] is None
    last = mk(dict(oa(12, 2, 0), session="a"), "last", gap)
    assert last["cumulative"]["reset"] is None
    assert U.aggregate_usage([first, gap, last])["fields"]["input_total"] == 12
    low = mk(dict(oa(5, 2, 0), session="a"), "low")
    out = U.aggregate_usage([first, gap, low])
    assert out["fields"]["input_total"] is None and out["known"]["input_total"] == 10
    unlabelled = mk(oa(12, 2, 0), "unlabelled", first)
    assert U.aggregate_usage([first, unlabelled])["fields"]["input_total"] == 12
    new_epoch = mk(dict(oa(3, 1, 0), session="b"), "new", unlabelled)
    assert U.aggregate_usage([first, unlabelled, new_epoch])["fields"]["input_total"] == 15


def test_cumulative_receipt_redelivery_under_a_new_delivery_id_counts_once():
    a, b = obs(oa(10, 1, 0), mode="cumulative", oid="a"), obs(oa(20, 2, 0), mode="cumulative", oid="b")
    again = obs(oa(10, 1, 0), mode="cumulative", oid="c")        # the first receipt delivered again, after the newer one
    agg = U.aggregate_usage([a, b, again])
    assert agg["duplicates"] == ["c"] and agg["reset_unknown"] == [] and agg["counted"][0]["observation_ids"] == ["a", "b", "c"]
    assert agg["fields"]["input_total"] == 20 and agg["fields"]["output_total"] == 2
    # a truly different regressed payload is still an unknown reset
    low = obs(oa(10, 2, 0), mode="cumulative", oid="d")
    agg = U.aggregate_usage([a, b, low])
    assert agg["duplicates"] == [] and agg["fields"]["input_total"] is None and agg["known"]["input_total"] == 20
    # declared epochs still add the finished epoch
    profile = dict(U.PROFILES[OA], epoch="session")
    mk = lambda raw, oid: U.normalize_usage(raw, endpoint_profile=profile, invocation_id="inv", request_id="r1", observation_id=oid, mode="cumulative")  # noqa: E731
    e1, e2, e1_again = mk(dict(oa(50, 4, 0), session=1), "e1"), mk(dict(oa(20, 1, 0), session=2), "e2"), mk(dict(oa(50, 4, 0), session=1), "e3")
    agg = U.aggregate_usage([e1, e2, e1_again])
    assert agg["duplicates"] == ["e3"] and agg["fields"]["input_total"] == 70


def test_native_and_gateway_totals_never_cover_each_other():
    gw = obs(oa(100, 10, 0), req="child")
    nat_parent = obs({"input": 40, "output": 8, "reasoning": 2, "cache": {"read": 60, "write": 0}}, profile=NATIVE, req="turn", scope="parent", included_request_ids=["child"])
    agg = U.aggregate_usage([gw, nat_parent])
    assert agg["fields"]["input_total"] == 100 and agg["units"] == 1 and agg["covered"] == []   # the gateway child is NOT suppressed
    assert agg["native"]["fields"]["input_total"] == 100 and agg["native"]["units"] == 1
    assert [c["included_request_id"] for c in agg["cross_authority_includes"]] == ["child"]
    nat_child = obs({"input": 40, "output": 8, "reasoning": 2, "cache": {"read": 60, "write": 0}}, profile=NATIVE, req="n1")
    gw_parent = obs(oa(300, 30, 0), req="turn", scope="parent", included_request_ids=["n1"])
    agg = U.aggregate_usage([nat_child, gw_parent])
    assert agg["fields"]["input_total"] == 300 and agg["native"]["fields"]["input_total"] == 100 and agg["covered"] == []
    # coverage inside the native group still works
    native_kid = obs({"input": 1, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}, profile=NATIVE, req="k")
    both = obs({"input": 5, "output": 2, "reasoning": 0, "cache": {"read": 0, "write": 0}}, profile=NATIVE, req="p", scope="parent", included_request_ids=["k"])
    agg = U.aggregate_usage([native_kid, both])
    assert agg["native"]["fields"]["input_total"] == 5 and [c["request_id"] for c in agg["covered"]] == ["k"]


def test_edited_authority_flags_and_malformed_identity_are_refused_but_exact_receipts_still_pass():
    nat = obs({"input": 40, "output": 8, "reasoning": 2, "cache": {"read": 60, "write": 0}}, profile=NATIVE, req="n")
    forged = copy.deepcopy(nat)
    forged["added_to_gateway"] = True
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([forged])
    for edit in (lambda o: o.update(authority="gateway"), lambda o: o["semantics"].update(cache="subset_of_input"), lambda o: o["profile"].update(added_to_gateway=True),
                 lambda o: o.update(observation_id=""), lambda o: o.update(request_id=""), lambda o: o.update(invocation_id=7), lambda o: o.update(scope=""),
                 lambda o: o.update(mode="running"), lambda o: o.update(included_request_ids=["x"]), lambda o: o.update(included_request_ids="abc"),
                 lambda o: o.update(sha256="0" * 64), lambda o: o.pop("profile"), lambda o: o.update(cumulative={"reset": "x"}), lambda o: o["profile"].update(paths={})):
        forged = copy.deepcopy(nat)
        edit(forged)
        with pytest.raises(U.UsageConflict):
            U.aggregate_usage([forged])
    assert U.aggregate_usage([nat, copy.deepcopy(nat)])["duplicates"] == [nat["observation_id"]]
    assert U.aggregate_usage([nat])["native"]["fields"]["input_total"] == 100 and U.aggregate_usage([nat])["fields"]["input_total"] is None


def test_cumulative_series_needs_one_full_profile_not_just_a_name():
    moved = dict(U.PROFILES[OA], authority="provider")                      # same name, different authority
    a = obs(oa(10, 1, 0), mode="cumulative", oid="a")
    b = obs(oa(20, 2, 0), mode="cumulative", oid="b", profile=moved)
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([a, b])
    with pytest.raises(ValueError):
        obs(oa(20, 2, 0), mode="cumulative", oid="b", profile=moved, prior=a)
    gw_flag = dict(U.PROFILES[OA], added_to_gateway=False)                  # a flag flip must not move the whole series to native
    with pytest.raises(U.UsageConflict):
        U.aggregate_usage([a, obs(oa(20, 2, 0), mode="cumulative", oid="b2", profile=gw_flag)])
    assert U.aggregate_usage([a, obs(oa(20, 2, 0), mode="cumulative", oid="b3")])["fields"]["input_total"] == 20


# ---- ledger rows ---------------------------------------------------------------------------------------------------

PRICING = {"m": {"fresh_input": 1.0, "cached_read": 0.1, "cache_write": 1.0, "output": 2.0}}


def test_ledger_rows_are_additive_idempotent_and_separate_from_reservations(tmp_path):
    ledger = U.UsageLedger(tmp_path / "led.jsonl", PRICING)
    ledger.record(U.UsageRecord("run", None, "t", "m", 1000, 0, 0, 10, 1.0, True, "x"))
    rid = ledger.reserve("run2", "t", "m", 1.25)
    before = (tmp_path / "led.jsonl").read_bytes()
    a, retry = obs(oa(100, 10, 0), req="r1", oid="d1"), obs(oa(100, 10, 0), req="r2", oid="d2")
    assert ledger.append_observation(a) == {"appended": True}
    assert ledger.append_observation(a) == {"appended": False, "reason": "exact_duplicate"}
    assert ledger.append_observation(retry)["appended"] is True
    assert (tmp_path / "led.jsonl").read_bytes().startswith(before)          # nothing earlier was rewritten
    with pytest.raises(U.UsageConflict):
        ledger.append_observation(obs(oa(999, 10, 0), req="r1", oid="d1"))
    with pytest.raises(U.UsageConflict):
        ledger.append_observation(obs(oa(999, 10, 0), req="r1", oid="dX"))
    rows = [json.loads(x) for x in (tmp_path / "led.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r.get("kind") for r in rows] == [None, "reservation", "usage_observation", "usage_observation"]
    assert ledger.verify_chain() and ledger.usage_aggregate()["fields"]["input_total"] == 200 and ledger.usage_aggregate("nope")["coverage"] == "none"
    assert ledger.totals()["fresh_input_tokens"] == 1000 and ledger.outstanding_reserved_usd() == pytest.approx(1.25)   # old counters + conservative reservation unchanged
    assert rid and [o["observation_id"] for o in ledger.observations("inv")] == ["d1", "d2"]


def test_hosted_ledger_accepts_observation_rows(tmp_path):
    led = U.HostedLedger(tmp_path / "h.jsonl", PRICING)
    led.init()
    led.append_observation(obs(oa(5, 1, 0)))
    led.check()


# ---- harness proxy cache fix ---------------------------------------------------------------------------------------

def rec(n, usage, state="DONE"):
    return {"ordinal": n, "state": state, "usage": usage}


def test_proxy_summary_does_not_coerce_missing_cached_tokens_to_zero():
    s = HP.usage_summary([rec(1, {"prompt_tokens": 100, "completion_tokens": 5})])      # in/out fully reported, cache never reported
    assert s["coverage"] == "complete" and (s["in"], s["out"]) == (100, 5)
    assert s["cache_read"] is None and s["cache_coverage"] == "unknown" and s["known_cache_read"] == 0 and s["cache_write"] is None


def test_proxy_summary_cache_is_covered_independently_and_zero_is_a_measurement():
    full = rec(1, oa(100, 5, cached=30))
    zero = rec(2, oa(50, 5, cached=0))
    silent = rec(3, oa(10, 1))
    s = HP.usage_summary([full, zero])
    assert s["cache_read"] == 30 and s["cache_coverage"] == "complete" and s["calls_with_cache_report"] == 2
    s = HP.usage_summary([full, zero, silent])
    assert s["coverage"] == "complete" and s["in"] == 160 and s["cache_read"] is None and s["cache_coverage"] == "partial" and s["known_cache_read"] == 30
    assert HP.usage_summary([rec(1, oa(10, 1, cached=11))])["cache_read"] is None             # impossible count is unknown, not clamped
    # a rejected call ran nothing: known zero for cache as for in/out
    s = HP.usage_summary([full, {"ordinal": 2, "state": "REJECTED"}])
    assert s["coverage"] == "complete" and s["cache_read"] == 30 and s["cache_coverage"] == "complete"
    assert HP.usage_summary([])["cache_coverage"] == "none" and HP.usage_summary([])["cache_read"] is None
    s = HP.usage_summary([full, {"ordinal": 2, "state": "DISPATCHED"}])
    assert s["coverage"] == "partial" and s["cache_read"] is None and s["cache_coverage"] == "partial"
