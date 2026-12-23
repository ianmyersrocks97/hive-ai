"""Per-member request limits and labelled HIVE jobs (hive.roster limits/route, m2_model.routed_call, resource_leases lane capture).
Everything is STUBBED: a fake big_model, a fake Basalt/LM Studio transport and an isolated canonical store. No model is loaded and no GPU is touched."""
import json
import urllib.error

import pytest

from hive import discovery as D, executable_skills as ES, gpu_swap as GS, m2_model as M, model_dispatch as MD, resource_leases as RL, roster as R, side_tasks as ST, source_workflow as SW
from hive.storage import Store
from test_gpu_swap import BIG, EMBED, EYES, GPT, ORNITH, QUICK, big, config, join, team  # noqa: F401 - fixtures
from test_p06_resident_context import make_env
from test_source_resident_context import prepared

CTX, IN, OUT = (MD.load(None)["roster"]["models"][BIG].get(k) or next(b["context"] for b in MD.load(None)["backends"]["list"] if b["id"] == BIG) for k in ("context", "max_in", "max_out"))
CAPS = (RL.ROLE_IN, RL.ROLE_OUT)
FLINT = "flint-v1.1"


def text(tokens):
    """One user message whose conservative bound is a little over `tokens`."""
    return [{"role": "user", "content": "x" * (3 * tokens)}]


class Lane:
    """The transport: Basalt's /health, any /models listing, any chat completion. `sent` = the chat bodies that left."""

    def __init__(self):
        self.count, self.sent, self.context, self.model, self.loaded, self.fail, self.used = 10, [], CTX, BIG, True, None, (100, 20)

    def __call__(self, req, timeout):
        if req.full_url.endswith("/health"):
            return json.dumps({"status": "ok", "loaded": self.loaded, "model": self.model, "max_context": self.context}).encode()
        if req.full_url.endswith("/count_tokens"):
            return json.dumps({"input_tokens": self.count}).encode()
        if req.full_url.endswith("/api/v0/models"):
            return json.dumps({"data": [{"id": self.model, "state": "loaded" if self.loaded else "not-loaded", "loaded_context_length": self.context}]}).encode()
        if req.data is None:
            return json.dumps({"data": [{"id": i} for i in (BIG, GPT, ORNITH, FLINT)]}).encode()
        body = json.loads(req.data)
        self.sent.append(body)
        if self.fail:
            raise self.fail
        return json.dumps({"id": "r", "model": body["model"], "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": self.used[0], "completion_tokens": self.used[1]}}).encode()


@pytest.fixture
def live(tmp_path, monkeypatch, big, team):  # noqa: F811
    """A ready team, an active canonical store with a campaign authorization, a fake lane."""
    root, _ = make_env(tmp_path, monkeypatch, True)
    cfg, lane = team(BIG, ORNITH, QUICK), Lane()
    monkeypatch.setattr(MD, "load", lambda p=None: cfg if p is None else p)
    monkeypatch.setattr(MD, "loaded", lambda *a, **k: None)
    monkeypatch.setattr(M, "_local_response", lane)
    monkeypatch.setattr(M, "_weights_cached", lambda *a: None)
    lane.root, lane.cfg, lane.big, lane.tmp = root, cfg, big, tmp_path
    return lane


def call(lane, op, msgs, i, o, backend=BIG, **kw):
    return M.source_call(lane.tmp / "store", lane.tmp / "out" / op, msgs, op, 1, i, o, 60, backend=backend, **kw)


def lease(op):
    return RL.operation(None, op)


# ---------------------------------------------------------------- who gets which limit
def test_the_shipped_limits_fit_the_shipped_context():
    assert IN + OUT <= CTX and IN > CAPS[0] and OUT > CAPS[1]
    others = {i: e for i, e in MD.load(None)["roster"]["models"].items() if i not in (BIG, FLINT)}
    flint = R.entry(FLINT)
    assert flint["max_in"] + flint["max_out"] < flint["context"]
    assert others and not any("max_in" in e or "max_out" in e for e in others.values())
    assert CAPS == (4096, 2048)   # the global constants did not move


def test_only_the_approved_big_member_gets_its_own_limits(team):  # noqa: F811
    c = team(BIG, ORNITH, QUICK)
    assert R.limits(BIG, c) == (IN, OUT)
    for other in (GPT, ORNITH, QUICK, EYES, EMBED, "somebody/else"):
        assert R.limits(other, c) == CAPS
    c["roster"]["models"][ORNITH].update(max_in=50000, max_out=9000)   # declaring it is not enough: it does not fit the context, or it is the everyday model
    c["roster"]["models"][GPT].update(max_in=50000, max_out=9000)
    assert R.limits(ORNITH, c) == R.limits(GPT, c) == CAPS


@pytest.mark.parametrize("change", [{"max_in": CTX, "max_out": 1}, {"max_in": None}, {"max_out": True}, {"max_in": "9000"}, {"max_in": 0}])
def test_a_bad_or_oversized_declaration_falls_back_to_the_caps(team, change):  # noqa: F811
    c = team(BIG)
    c["roster"]["models"][BIG].update(change)
    assert R.limits(BIG, c) == CAPS


def test_an_unapproved_big_member_keeps_the_caps():
    assert R.limits(BIG, config()) == CAPS


# ---------------------------------------------------------------- the big member through source_call
def test_a_large_request_is_sent_once_and_booked_as_measured(live):
    live.used = (60000, 5000)
    r = call(live, "large", text(100_000), IN, OUT)
    l = lease("large")
    assert r["status"] == "ok" and len(live.sent) == 1 and live.sent[0]["model"] == BIG and live.sent[0]["max_tokens"] == OUT
    assert (l["state"], l["lane"], l["context_length"], l["resident_context"]) == ("SETTLED", True, CTX, True)
    assert l["in"] > 100_000 and l["out"] == OUT and (l["settled_usage"]["in"], l["settled_usage"]["out"]) == (60000, 5000)
    assert live.big.n("start") == live.big.n("stop") == 1 and live.big.everyday   # the everyday model is back


def test_a_request_with_more_real_tokens_than_estimated_is_refused_before_a_lease(live):
    live.count = IN
    with pytest.raises(M.PromptTooLarge):
        call(live, "dense", text(9000), IN, OUT)
    assert live.sent == [] and lease("dense") is None and live.big.everyday
    live.count = 500_000
    call(live, "dense-ok", text(9000), IN, OUT)
    assert lease("dense-ok")["in"] == 500_000 + M.LANE_COUNT_MARGIN


@pytest.mark.parametrize("msgs,i,o", [(text(IN + 1), IN * 2, OUT), (text(5000), 4096, 2048), (text(10), 100, OUT + 1)])
def test_over_limit_requests_are_refused_before_any_load(live, msgs, i, o):
    with pytest.raises((ValueError, M.PromptTooLarge)):
        call(live, "over", msgs, i, o)
    assert live.sent == [] and live.big.calls == [] and lease("over") is None


def test_the_other_swap_member_still_refuses_what_is_over_the_caps(live):
    for i, o, msgs in ((50000, 100, text(5000)), (100, 2049, text(10))):
        with pytest.raises((ValueError, M.PromptTooLarge)):
            call(live, "small-member", msgs, i, o, backend=ORNITH)
        with pytest.raises((ValueError, M.PromptTooLarge)):
            call(live, "small-member", msgs, i, o, backend=ORNITH, resident_context=True)
    assert live.sent == [] and live.big.calls == []


def test_the_dispatch_boundary_itself_refuses_over_limit_bodies(live):
    import urllib.request
    model = M.Model.__new__(M.Model)
    for who, tokens, out in ((GPT, 5000, 10), (ORNITH, 5000, 10), (ORNITH, 10, 3000), (BIG, IN + 10, 10), (BIG, 10, OUT + 1)):
        body = {"model": who, "messages": text(tokens), "max_tokens": out}
        with pytest.raises(M.Refused, match="runtime role cap"):
            model._gated_fetch(urllib.request.Request("http://127.0.0.1:1/v1/chat/completions", data=json.dumps(body).encode()), 60)
    assert live.sent == []


def test_discovery_style_calls_book_one_lane_lease_for_the_big_member(live):
    import urllib.request
    model = M.Model.__new__(M.Model)
    body = {"model": BIG, "messages": text(9000), "max_tokens": 4096}
    with GS.session(BIG):
        model._gated_fetch(urllib.request.Request("http://127.0.0.1:1/v1/chat/completions", data=json.dumps(body).encode()), 60)
        with pytest.raises(M.Refused, match="runtime role cap"):   # the server's own count wins over the estimate
            live.count = IN + 1
            model._gated_fetch(urllib.request.Request("http://127.0.0.1:1/v1/chat/completions", data=json.dumps(body).encode()), 60)
        held = GS.running()
    s = Store(live.root)
    try: rows = [s.get(RL.LEASE + rid) for rid in s.get(RL.IDX, [])]
    finally: s.close()
    assert held == BIG and len(live.sent) == 1 and len(rows) == 1 and rows[0]["lane"] is True and rows[0]["state"] == "SETTLED"
    p = M.apply_backend(D.pol(), BIG)
    assert D._load_blocker(p, text(9000)) is None and "role cap" in D._load_blocker(D.pol(), text(9000))
    assert "role cap" in D._load_blocker(p, text(IN + 10))


@pytest.mark.parametrize("change,match", [({"context": CTX // 2}, "context mismatch"), ({"model": GPT}, "does not serve"), ({"loaded": False}, "does not serve")])
def test_a_lane_that_is_not_what_the_pin_says_gets_nothing(live, change, match):
    vars(live).update(change)
    with pytest.raises(RL.Refused, match=match):
        call(live, "mismatch", text(9000), IN, OUT)
    assert live.sent == [] and lease("mismatch") is None and live.big.everyday


def test_a_timed_out_large_request_is_charged_in_full_and_its_slot_is_freed_by_the_proven_stop(live):
    live.fail = TimeoutError("slow")
    r = call(live, "slow", text(9000), IN, OUT)
    l = lease("slow")
    assert r["outcome"] == "unknown" and l["state"] == "SETTLED" and l["outcome"] == "lane_stopped"
    assert (l["settled_usage"]["in"], l["settled_usage"]["out"]) == (l["in"], OUT) and l["completion_evidence"]["kind"] == "lane_stopped"
    assert live.big.everyday and RL.status(None)["physical_holds"] == []


def test_a_large_lease_stays_held_while_the_stop_is_not_proven(live):
    live.fail, live.big.fail_stop = TimeoutError("slow"), True
    r = call(live, "stuck", text(9000), IN, OUT)
    assert "swap_restore_failed" in r["swap_error"] and lease("stuck")["state"] == "UNKNOWN"
    live.big.fail_stop = False
    GS.restore()
    assert lease("stuck")["state"] == "SETTLED"


def test_a_timeout_over_the_lease_or_a_deadline_shorter_than_the_load_is_refused_before_loading(live):
    import time
    with pytest.raises(RL.Refused, match="lease"):
        M.source_call(live.tmp / "s", live.tmp / "o", text(9000), "long", 1, IN, OUT, 5000, backend=BIG)
    with pytest.raises(M.Refused, match="deadline is shorter than loading"):
        call(live, "soon", text(9000), IN, OUT, dispatch_deadline=time.monotonic() + 120)
    assert live.big.calls == [] and live.sent == []


# ---------------------------------------------------------------- which member a label reaches
CASES = [  # label, input, output, extra, on the card, expected member (None = everyday), reason
    ("source_edit", 700, 900, {}, None, None, "too_small_for_a_swap"),
    ("source_edit", 700, 900, {}, ORNITH, ORNITH, "already_loaded"),
    ("source_edit", 1900, 2048, {}, None, ORNITH, "worth_a_swap"),
    ("source_edit", 3000, 2048, {}, None, None, "everyday_model"),                              # over the code model's context
    ("source_edit_large", 5000, 2000, {"resident_context": True}, None, None, "too_small_for_a_swap"),   # gpt-oss runs at 8192
    ("source_edit_large", 90000, 8000, {"resident_context": True}, None, BIG, "everyday_cannot"),
    ("discovery", 3000, 4096, {}, None, BIG, "everyday_cannot"),
    ("discovery", 900, 1000, {}, None, None, "too_small_for_a_swap"),
    ("composition", 90000, 1024, {"resident_context": True}, None, None, "this job never moves the card"),
    ("composition", 900, 1024, {}, None, None, "this job never moves the card"),
    ("learning", 3072, 1024, {}, None, None, "everyday_model"),
    ("side_task", 3000, 1024, {}, None, None, "this job never moves the card"),
]


@pytest.mark.parametrize("label,i,o,extra,loaded,member,reason", CASES)
def test_each_label_reaches_its_member(team, monkeypatch, label, i, o, extra, loaded, member, reason):  # noqa: F811
    c = team(BIG, ORNITH, QUICK)
    monkeypatch.setattr(GS, "running", lambda cfg=None: loaded)
    got = R.route(R.labelled(label, i, o, **extra), c)
    assert (got["backend"], got["reason"]) == (member, reason)


def test_the_slow_thinker_never_takes_a_code_edit_the_others_can_do(team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(GS, "running", lambda cfg=None: None)
    c = team(BIG, ORNITH, FLINT)
    assert [R.route(R.labelled("source_edit", i, o), c)["backend"] for i, o in ((1900, 2048), (3000, 2048))] == [ORNITH, None]
    assert R.chain({"task_type": "code-edit"}, c)["chain"] == [ORNITH, GPT, FLINT]


def test_every_chat_member_is_priced_or_every_call_to_it_would_be_refused():
    c = MD.load(None)
    assert {b["id"] for b in c["backends"]["list"] if b["id"] in c["roster"]["models"]} <= set(c["pricing"])


def test_every_label_is_covered_and_known():
    assert {c[0] for c in CASES} == set(R.LABELS)
    for job in R.LABELS.values():
        assert R.classify(job)[0] in R.block()["roles"] and R.classify(job)[1] != "nothing special: everyday work"


def test_an_unapproved_team_changes_nothing():
    for label, i, o, extra, *_ in CASES:
        assert R.route(R.labelled(label, i, o, **extra), config())["backend"] is None


# ---------------------------------------------------------------- the callers
def routed(lane, op, label, tokens, out, i=4096, **kw):
    return M.routed_call(R.labelled(label, tokens, out, **({"resident_context": True} if kw.get("resident_context") else {})),
                         lane.tmp / "store", lane.tmp / "out" / op, text(tokens), op, 1, i, out, 60, **kw)


def test_a_routed_job_goes_to_its_member_and_says_so(live):
    r = routed(live, "edit", "source_edit", 1500, 2048)
    assert live.sent[0]["model"] == ORNITH and r["job_route"]["backend"] == ORNITH and live.big.everyday


def coding(live):  # noqa: F811
    join(live.cfg, live.tmp, FLINT)
    live.model, live.context = FLINT, 8192
    return call(live, "edit", text(1900), 3584, 4096, backend=FLINT)


def test_the_coding_model_gets_its_own_limits_on_one_lane_lease(live):
    r = coding(live)
    assert r["status"] == "ok" and [b["max_tokens"] for b in live.sent] == [4096]
    assert lease("edit")["lane"] is True and lease("edit")["out"] == 4096 and lease("edit")["state"] == "SETTLED"


def test_the_coding_model_at_another_context_gets_nothing(live):
    join(live.cfg, live.tmp, FLINT)
    live.model, live.context = FLINT, 4096
    with pytest.raises(RL.Refused, match="context mismatch"):
        call(live, "edit", text(1900), 3584, 4096, backend=FLINT)
    assert live.sent == []


def test_a_coding_job_that_times_out_frees_its_slot_after_the_stop(live):
    live.fail = TimeoutError("slow")
    assert coding(live)["status"] != "ok"
    assert lease("edit")["state"] == "SETTLED" and lease("edit")["outcome"] == "lane_stopped"


def test_a_small_job_and_an_explicit_backend_keep_the_exact_call(live, monkeypatch):
    seen = []
    monkeypatch.setattr(M, "source_call", lambda *a, **k: seen.append(k) or {"status": "ok"})
    assert routed(live, "tiny", "source_edit", 100, 100) == {"status": "ok"} and seen[-1] == {"backend": None}
    routed(live, "named", "source_edit", 1500, 2048, backend=GPT)
    routed(live, "stub", "source_edit", 1500, 2048, stub_endpoint="http://127.0.0.1:1/v1")
    routed(live, "maint", "source_edit", 1500, 2048, category="maintenance")
    assert [k.get("backend") for k in seen[1:]] == [GPT, None, None]


def test_a_failed_load_falls_back_only_when_the_everyday_model_can_do_it(live):
    live.big.fail_start = True
    r = routed(live, "fallback", "source_edit", 1500, 2048)
    assert live.sent[-1]["model"] == GPT and r["job_route"]["backend"] is None and "swap_start_failed" in r["job_route"]["fallback"]
    with pytest.raises(M.SwapUnavailable):
        routed(live, "no-fallback", "source_edit_large", 90000, 8000, i=100_000, resident_context=True)
    assert len(live.sent) == 1


def test_a_source_job_is_labelled_when_queued_and_an_older_one_is_not_touched(tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    jobs = []
    reply = {"content": '{"edits":[]}', "usage": {}, "est_in": 1, "active_s": 0.1, "status": "ok", "finish": "stop", "lease": "t"}
    monkeypatch.setattr(M, "source_call", lambda *a, **k: dict(reply))
    monkeypatch.setattr(M, "routed_call", lambda job, *a, **k: jobs.append(job) or dict(reply))
    try:
        assert j["job_label"] == "source_edit"
        SW._propose(s, j["job_id"], c, jd, 1, "op", pk, None)
        SW._propose(s, j["job_id"], c, jd, 1, "op2", dict(pk, limits={"in": 9000, "out": 5000}), None)
        assert [x["task_type"] for x in jobs] == ["code-edit", "big-code"]
        old = s.get(SW.JOB + j["job_id"]); old.pop("job_label"); s.set(SW.JOB + j["job_id"], old)
        SW._propose(s, j["job_id"], c, jd, 1, "op3", pk, None)
        assert len(jobs) == 2
    finally: s.close()


def test_loading_time_is_given_back_to_the_source_job(tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    clock = [1000.0]
    monkeypatch.setattr(SW.time, "time", lambda: clock[0])
    def slow(job, *a, **k):
        clock[0] += 900
        return {"content": '{"edits":[]}', "usage": {}, "est_in": 1, "active_s": 100, "status": "ok", "finish": "stop", "lease": "t", "job_route": {"backend": BIG}}
    monkeypatch.setattr(M, "routed_call", slow)
    try:
        before = s.get(SW.JOB + j["job_id"])["work_lease"]["expires_at"]
        SW._propose(s, j["job_id"], c, jd, 1, "op", pk, None)
        after = s.get(SW.JOB + j["job_id"])
        assert after["work_lease"]["expires_at"] == before + 800 and after["model_route"] == {"backend": BIG}
    finally: s.close()


def test_new_discovery_freezes_a_route_only_under_the_gate_that_refuses_the_everyday_model(live, monkeypatch):
    got = D.job_route()
    assert got["proposer_model"] == BIG and got["model_choice"]["backend"] == BIG and got["model_choice"]["reason"] == "everyday_cannot"
    monkeypatch.setattr(M, "_gate_state", lambda: "fixture")
    assert D.job_route() == {}
