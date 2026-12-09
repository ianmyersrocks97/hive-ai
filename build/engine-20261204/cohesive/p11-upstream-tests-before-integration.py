"""P11 runtime upstream watch. Real Store, claims, canonical transactions, disk admission (fixture accounting), the real maintenance cycle (with the proposed two-hunk hook applied to
a COPY of maintenance.py's current source) and the real Supervisor. Only the outside world is injected: retrieval (a local source file read by the real source reader, release
JSON bytes) and the installed-environment identity. No network, no subprocess, no model, no torch."""
import importlib.abc
import importlib.util
import json
import os
import socket
import subprocess
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import hive
from hive import disk_admission as DA
from hive import executable_skills as ES
from hive import maintenance as MT
from hive import memory_store as MS
from hive import operator_runtime as O
from hive import research_tools as RT
from hive import supervisor as SV
from hive import upstream_learning as U
from hive.operator_runtime import Refused
from hive.storage import Store

# The exact proposed hook for hive/maintenance.py (root integrates after its own source check). Applied here to a copy of the CURRENT maintenance source.
# U2 fix: the optional module is never re-imported after its import/enumeration failed; that failure is represented locally (upstream_inspect) and any import/dispatch failure is a
# visible did_work False result that lets later ordinary units run.
ANCHOR_UNITS = '    return sorted(units, key=lambda u: (u["tier"], u["id"]))\n'
ANCHOR_DISPATCH = '        if u["kind"] == "cap_continuation":\n'
PATCH = [
    (ANCHOR_UNITS,
     '    try:  # P11: registered installed-component upstream watches are ordinary tier-2 units (one per supervisor-numbered cycle)\n'
     '        if importlib.util.find_spec("hive.upstream_learning"):\n'
     '            from . import upstream_learning as UL\n'
     '            units += UL.units(store_root)\n'
     '    except Exception as e:  # visible, never silent and never fatal; a failed module is NOT imported again by the dispatch below\n'
     '        units.append({"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})\n'
     '    return sorted(units, key=lambda u: (u["tier"], u["id"]))\n'),
    (ANCHOR_DISPATCH,
     '        if u["kind"].startswith("upstream_"):  # P11: a failing, unchanged or unimportable watch reports did_work False and never aborts or starves the units behind it\n'
     '            try:\n'
     '                if u["kind"] == "upstream_inspect":  # local: this unit exists BECAUSE importing/enumerating the module failed; it is never imported again here\n'
     '                    r = dict(base, outcome=u.get("error", "upstream watch enumeration failed"), status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")\n'
     '                else:\n'
     '                    from . import upstream_learning as UL\n'
     '                    r = dict(base, **UL.run_unit(store_root, u, ctx))\n'
     '            except Exception as e:  # an import or dispatch failure is visible, did_work False, and never aborts later units\n'
     '                r = dict(base, outcome=f"upstream watch dispatch failed: {type(e).__name__}: {str(e)[:160]}", status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")\n'
     '            if r["did_work"]:\n'
     '                return r\n'
     '            if r.get("yielded"):\n'
     '                return None\n'
     '            blocked = blocked or r\n'
     '            continue\n'
     '        if u["kind"] == "cap_continuation":\n'),
]
# SUPERSEDED (reviewed U2 defect): hunk 2 imported the module unguarded for every upstream_* kind, including the import-failure sentinel. Kept only to prove the new tests catch it.
OLD_DISPATCH = (ANCHOR_DISPATCH,
                '        if u["kind"].startswith("upstream_"):\n'
                '            from . import upstream_learning as UL\n'
                '            r = dict(base, **UL.run_unit(store_root, u, ctx))\n'
                '            if r["did_work"]:\n'
                '                return r\n'
                '            if r.get("yielded"):\n'
                '                return None\n'
                '            blocked = blocked or r\n'
                '            continue\n'
                '        if u["kind"] == "cap_continuation":\n')
REPORT = Path(__file__).resolve().parents[1] / "build/engine-20261204/cohesive/p11-upstream-fixes.json"


def patched_maintenance(patch=None):
    src = Path(MT.__file__).read_text(encoding="utf-8")
    for old, new in patch or PATCH:
        assert src.count(old) == 1, "hook anchor is not unique in the current maintenance.py"
        src = src.replace(old, new)
    mod = types.ModuleType("hive.maintenance")
    mod.__dict__.update(__package__="hive", __file__=MT.__file__, __spec__=MT.__spec__)
    exec(compile(src, MT.__file__, "exec"), mod.__dict__)
    return mod


class World:
    """The outside world for one test store: files the injected retrievers return, the installed PEFT/engine files and their identity."""
    ASSERT = U.peft_watch()["assertion"]

    def __init__(self, tmp, monkeypatch):
        self.dir, self.root = tmp / "world", tmp / "store"
        self.dir.mkdir()
        self.sources, self.releases, self.failures, self.tick = {}, {}, {}, [1000.0]
        self.peft, self.engine = self.dir / "peft_model.py", self.dir / "adapter_runtime.py"
        self.write_peft(), self.engine.write_bytes(b"engine v1\n")
        self.ident = {"packages": {"peft": "0.20.0"}, "python_path": "fixture-python"}
        self.reads = {"source": 0, "bytes": 0, "identity": 0}
        monkeypatch.setattr(U, "RETRIEVE", U.Retrieval(self._source, self._bytes, self._identity, self._clock))

    def write_peft(self, interface=False):
        extra = ", strict_adapter_check='warn'" if interface else ""
        self.peft.write_text("class PeftModel:\n    def from_pretrained(cls, model, model_id, adapter_name='default', **kwargs): pass\n"
                             f"    def load_adapter(self, model_id, adapter_name{extra}, **kwargs): pass\n", encoding="utf-8")

    def spec(self, wid="peft-adapter-key-compatibility"):
        spec = U.peft_watch()
        spec["installed"].update(module_file=str(self.peft), engine_file=str(self.engine))
        if wid != spec["watch_id"]:
            spec.update(watch_id=wid, key="maintenance/upstream/" + wid, source=f"https://example.test/{wid}/peft_model.py", release=f"https://example.test/{wid}/release",
                        release_html_url=f"https://example.test/{wid}/releases/v0.22.0")
        self.sources[spec["source"]] = (self.dir / f"{wid}.txt")
        self.sources[spec["source"]].write_text(self.ASSERT + "\nBody line.\n", encoding="utf-8")
        self.set_release(spec)
        return spec

    def set_release(self, spec, **chg):
        rel = {"id": 450935538, "tag_name": spec["release_tag"], "html_url": spec["release_html_url"], "draft": False, "prerelease": False,
               "published_at": "2026-11-19T15:30:52Z", "created_at": "2026-11-19T15:00:00Z", **chg}
        self.releases[spec["release"]] = json.dumps(rel).encode()

    def text(self, spec, body):
        self.sources[spec["source"]].write_text(body, encoding="utf-8")

    def _source(self, url, root, question):
        self.reads["source"] += 1
        if url in self.failures:
            raise self.failures[url]
        return RT.read_source(self.sources[url].name, str(self.dir), question)

    def _bytes(self, url, accept):
        self.reads["bytes"] += 1
        if url in self.failures:
            raise self.failures[url]
        return self.sources[url].read_bytes() if url in self.sources else self.releases[url]

    def _identity(self):
        self.reads["identity"] += 1
        return dict(self.ident)

    def _clock(self):
        self.tick[0] += 1.0
        return self.tick[0]

    def artifacts(self):
        return len(list((self.root / "artifacts").glob("*.json")))

    def kv(self, key, default=None):
        s = Store(self.root)
        try:
            return s.get(key, default)
        finally:
            s.close()


@pytest.fixture
def w(tmp_path, monkeypatch):
    # nothing here may reach the network, spawn a process or load a model
    def boom(*a, **k):
        raise AssertionError("network/subprocess is forbidden in this test")
    for target, name in ((subprocess, "Popen"), (urllib.request, "urlopen"), (socket, "getaddrinfo"), (socket, "create_connection")):
        monkeypatch.setattr(target, name, boom)
    return World(tmp_path, monkeypatch)


def register(w, **kw):
    spec = w.spec(**kw)
    U.register(w.root, spec, "test-operator")
    return spec


def key_of(spec):
    return spec["key"]


# ---------------------------------------------------------------- registration
def test_registration_is_explicit_idempotent_and_refuses_bad_or_conflicting_specs(w):
    assert U.units(w.root) == []  # nothing registered: nothing is monitored
    spec = w.spec()
    assert U.register(w.root, spec, "op")["created"] is True and U.register(w.root, spec, "op")["created"] is False
    assert [u["id"] for u in U.units(w.root)] == [spec["watch_id"]]
    with pytest.raises(Refused):
        U.register(w.root, dict(spec, assertion="a different claim"), "op")  # a changed spec needs a new watch id
    with pytest.raises(Refused):
        U.register(w.root, dict(w.spec("other"), key=spec["key"]), "op")  # one state key, one watch
    with pytest.raises(Refused):
        U.register(w.root, dict(spec, watch_id="x", key="not/under/maintenance"), "op")
    with pytest.raises(Refused):
        U.register(w.root, {**w.spec("noauth")}, " ")
    assert U.status(w.root)[0]["registration"] == "OK"


# ---------------------------------------------------------------- evidence, dedup, changed installed inputs
def test_first_observation_retains_exact_bytes_one_action_and_no_activation(w):
    spec = register(w)
    s = Store(w.root); before_kv = {r[0] for r in s.db.execute("SELECT key FROM kv")}; jobs = s.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]; s.close()
    modules = set(sys.modules)
    r = U.run_watch(w.root, spec["watch_id"])
    assert r["did_work"] and r["status"] == "AWAITING_CHECK" and r["detail"]["origin"] == "operator_or_unattested"
    assert r["detail"]["action_count"] == 1 and r["detail"]["observation_count"] == 1 and not r["detail"]["duplicate_action"]
    s = Store(w.root)
    try:
        rec = s.get(key_of(spec))
        action, obs = s.read_artifact(rec["action_ref"]), s.read_artifact(rec["last_observation"])
        assert rec["status"] == action["status"] == "QUALIFICATION_REQUIRED" and action["kind"] == "upstream_actionable_gap"
        assert action["upstream_capability_locally_verified"] is False and action["automatic_upgrade"] is False and action["no_selection_or_activation"] is True and obs["activation"] is None
        assert read_blob_equal(s, obs["source_bytes_ref"], w.sources[spec["source"]].read_bytes()) and read_blob_equal(s, obs["release_bytes_ref"], w.releases[spec["release"]])
        assert U.check_observation(s, rec["last_observation"]) == {"source_raw_ok": True, "release_raw_ok": True, "rendered_reproduced": True, "basis_ok": True}
        assert s.read_artifact(rec["claim"]["current_ref"])["status"] == "source_supported" and s.get(MS.CLAIMS)[spec["claim_id"]]["version"] == 1
        assert obs["basis"]["hive_engine_sha256"] == U._identity(spec, U.RETRIEVE)["hive_engine_sha256"]
        # only watch/claim/accounting keys were written; no job, capability, adapter or selection record exists
        new_kv = {r[0] for r in s.db.execute("SELECT key FROM kv")} - before_kv
        assert all(k.startswith(("maintenance/upstream/", "upstream/", "memory/claims", "resources/")) for k in new_kv), new_kv
        assert s.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == jobs
        res = [s.get(DA.REC + i) for i in s.get(DA.IDX, [])]
        assert len(res) == 1 and res[0]["state"] == "RELEASED" and res[0]["outcome"] == "ok" and res[0]["op_key"] == "upstream-watch/" + spec["watch_id"]
        assert res[0]["demands"][0]["bytes"] > len(w.sources[spec["source"]].read_bytes()) * 4 // 3  # the hold is derived from the actual payload (blob + observation + claim + rows)
    finally:
        s.close()
    assert not {m for m in set(sys.modules) - modules if m.split(".")[0] in ("torch", "peft", "transformers") or m in ("hive.adapter_runtime", "hive.adapter_learning")}


def read_blob_equal(s, ref, raw):
    return U.read_blob(s, ref) == raw


def test_unchanged_basis_records_an_observation_but_no_new_action_claim_or_rediagnosis(w, monkeypatch):
    spec = register(w)
    first = U.run_watch(w.root, spec["watch_id"])
    spy = []
    real = MS.claim_version
    monkeypatch.setattr(MS, "claim_version", lambda *a, **k: spy.append(1) or real(*a, **k))
    n_art = w.artifacts()
    for i in (2, 3):
        r = U.run_watch(w.root, spec["watch_id"])
        assert not r["did_work"] and r["status"] == "NO_NEW_EVIDENCE" and r["detail"]["duplicate_action"] and r["detail"]["action_ref"] == first["detail"]["action_ref"]
        assert r["detail"]["observation_count"] == i and r["detail"]["action_count"] == 1
    assert not spy  # no claim version, no action: the evidence basis alone decides
    assert w.artifacts() == n_art + 2  # exactly one small observation per repeat; the retained source/release blobs are shared by content
    assert w.kv(key_of(spec))["claim"]["version"] == 1


def test_changed_installed_inputs_are_new_actions_with_history_and_interface_change_is_requalification(w):
    spec = register(w)
    base = U.run_watch(w.root, spec["watch_id"])["detail"]
    w.engine.write_bytes(b"engine v2\n")  # installed HIVE engine changed
    r2 = U.run_watch(w.root, spec["watch_id"])
    assert r2["did_work"] and r2["detail"]["action_count"] == 2 and r2["detail"]["status"] == "QUALIFICATION_REQUIRED"
    w.ident = {**w.ident, "packages": {"peft": "0.21.0"}}  # installed environment changed
    r3 = U.run_watch(w.root, spec["watch_id"])
    assert r3["did_work"] and r3["detail"]["action_count"] == 3
    w.write_peft()  # same interface, different bytes (a comment-only reformat is still a different installed file)
    w.peft.write_text(w.peft.read_text() + "# reformatted\n")
    r4 = U.run_watch(w.root, spec["watch_id"])
    assert r4["did_work"] and r4["detail"]["action_count"] == 4
    w.write_peft(interface=True)  # the installed loader now NAMES strict_adapter_check
    r5 = U.run_watch(w.root, spec["watch_id"])
    assert r5["did_work"] and r5["detail"]["status"] == "REQUALIFICATION_REQUIRED" and r5["outcome"].startswith("REQUALIFICATION_REQUIRED")
    r6 = U.run_watch(w.root, spec["watch_id"])  # and it is not repeated as a stale claim
    assert not r6["did_work"] and r6["detail"]["duplicate_action"] and r6["detail"]["action_ref"] == r5["detail"]["action_ref"]
    s = Store(w.root)
    try:
        rec = s.get(key_of(spec))
        acts = [s.read_artifact(a) for a in rec["actions"]]
        assert rec["actions"][0] == base["action_ref"] and len(acts) == 5 and len(rec["observations"]) == 6  # six observations, five actionable statuses
        assert [a["kind"] for a in acts] == ["upstream_actionable_gap"] * 4 + ["upstream_requalification"]
        assert acts[1]["changed_basis_fields"] == ["hive_engine_sha256"] and acts[1]["supersedes_action"] == rec["actions"][0]
        assert "installed_interface_names" in acts[4]["changed_basis_fields"] and acts[4]["status"] == "REQUALIFICATION_REQUIRED"
        assert "no longer describes the installed path" in acts[4]["named_gap"]
        assert rec["origin_counts"] == {"operator_or_unattested": 6}
    finally:
        s.close()


def test_upstream_source_or_release_change_is_a_new_basis_and_keeps_the_old_claim_version(w):
    spec = register(w)
    v1 = U.run_watch(w.root, spec["watch_id"])["detail"]["claim"]
    w.text(spec, w.ASSERT + "\nBody line, revised upstream.\n")  # source changed, claim still supported
    r = U.run_watch(w.root, spec["watch_id"])
    assert r["did_work"] and r["detail"]["action_count"] == 2
    w.set_release(spec, id=450935999)  # a re-cut release id
    assert U.run_watch(w.root, spec["watch_id"])["did_work"]
    s = Store(w.root)
    try:
        head = s.get(MS.CLAIMS)[spec["claim_id"]]
        # the re-cut release shares the source evidence (same second-resolution retrieval), so its claim content may equal version 2: never fewer than 2, v1 kept
        assert head["version"] >= 2 and head["versions"][0] == v1 and len(head["versions"]) == head["version"]
        assert all(s.read_artifact(v)["status"] == "source_supported" for v in head["versions"]) and s.read_artifact(head["versions"][1])["parent"] == v1
    finally:
        s.close()


# ---------------------------------------------------------------- refusal, unavailability, isolation
def test_source_refusal_and_unavailable_upstream_are_explicit_deduplicated_and_leave_the_gap_untouched(w):
    spec = register(w)
    U.run_watch(w.root, spec["watch_id"])
    held = w.kv(key_of(spec))
    w.text(spec, "Unrelated cosmetic change.\n")  # source no longer supports the watched claim
    r = U.run_watch(w.root, spec["watch_id"])
    assert not r["did_work"] and r["failure"] == "SOURCE_REFUSED" and r["status"] == "NEEDS_INPUT"
    n_art = w.artifacts()
    r = U.run_watch(w.root, spec["watch_id"])
    assert w.kv("upstream/state/" + spec["watch_id"])["failure"]["count"] == 2 and w.artifacts() == n_art  # a repeat only counts
    assert w.kv(key_of(spec)) == held and w.kv(MS.CLAIMS)[spec["claim_id"]]["version"] == 1
    w.text(spec, w.ASSERT + "\nBody line.\n")
    w.failures[spec["source"]] = urllib.error.URLError("upstream down")
    r = U.run_watch(w.root, spec["watch_id"])
    assert not r["did_work"] and r["failure"] == "UPSTREAM_UNAVAILABLE" and r["status"] == "AWAITING_CHECK" and w.kv(key_of(spec)) == held
    del w.failures[spec["source"]]
    w.failures[spec["release"]] = TimeoutError("slow")
    assert U.run_watch(w.root, spec["watch_id"])["failure"] == "UPSTREAM_UNAVAILABLE"
    del w.failures[spec["release"]]
    w.set_release(spec, tag_name="v9.9.9")
    assert U.run_watch(w.root, spec["watch_id"])["failure"] == "SOURCE_REFUSED"
    w.set_release(spec)
    w.ident = {"error": "training interpreter missing"}
    assert U.run_watch(w.root, spec["watch_id"])["failure"] == "LOCAL_IDENTITY_UNAVAILABLE"
    w.ident = {"packages": {"peft": "0.20.0"}, "python_path": "fixture-python"}
    ok = U.run_watch(w.root, spec["watch_id"])  # recovery: the failure clears, the unchanged basis still dedups
    assert not ok["did_work"] and ok["detail"]["duplicate_action"] and w.kv("upstream/state/" + spec["watch_id"])["failure"] is None
    assert w.kv(key_of(spec))["actions"] == held["actions"] and len(w.kv(key_of(spec))["observations"]) == 2


def test_byte_capture_that_disagrees_with_the_reader_is_refused_not_retained(w, monkeypatch):
    spec = register(w)
    real = w._bytes
    monkeypatch.setattr(U, "RETRIEVE", U.Retrieval(w._source, lambda u, a: b"different bytes" if u == spec["source"] else real(u, a), w._identity, w._clock))
    r = U.run_watch(w.root, spec["watch_id"])
    assert r["failure"] == "UPSTREAM_UNAVAILABLE" and w.kv(key_of(spec)) is None


def test_one_failing_or_malformed_watch_never_blocks_another_and_a_disk_refusal_is_per_watch(w, monkeypatch):
    broken, good = register(w, wid="aaa-broken"), register(w)
    w.failures[broken["source"]] = RuntimeError("malformed upstream fixture")
    s = Store(w.root)
    with O._txn(s):  # a malformed registration record: unreadable spec ref
        s.set(U.WATCH + "zzz-bad", {"spec_ref": "artifacts/" + "0" * 64 + ".json", "spec_sha256": "x"})
        s.set(U.IDX, s.get(U.IDX) + ["zzz-bad"])
    s.close()
    assert [u["id"] for u in U.units(w.root)] == ["aaa-broken", "peft-adapter-key-compatibility", "zzz-bad"]
    r = [U.run_unit(w.root, u, {"queue_waiting": lambda: False}) for u in U.units(w.root)]
    assert [x.get("failure") for x in r] == ["WATCH_ERROR", None, "REGISTRATION_INVALID"] and r[1]["did_work"] and not r[0]["did_work"] and not r[2]["did_work"]
    assert w.kv(key_of(broken)) is None and w.kv(key_of(good))["status"] == "QUALIFICATION_REQUIRED"
    assert {x["watch_id"]: x["registration"] for x in U.status(w.root)} == {"aaa-broken": "OK", "peft-adapter-key-compatibility": "OK", "zzz-bad": "INVALID"}
    # a disk refusal for one write is visible, isolated, and leaves the record as it was
    w.engine.write_bytes(b"engine v3\n")
    before = w.kv(key_of(good))

    def refuse(*a, **k):
        raise DA.DiskRefused("need 1, free 0")
    monkeypatch.setattr(DA, "reserve", refuse)
    r = U.run_watch(w.root, good["watch_id"])
    assert not r["did_work"] and r["failure"] == "RECORD_REFUSED" and r["status"] == "LOCAL_RESOURCE_LIMIT" and w.kv(key_of(good)) == before


# ---------------------------------------------------------------- the proposed maintenance seam (real cycle on a copy of the current maintenance source)
def cycle_ctx(waiting=lambda: False, **kw):
    return {"episodes": [], "queue_waiting": waiting, "now": 1.0, "source_episodes": [], **kw}


def test_hook_applies_to_the_current_maintenance_source_and_matches_the_report():
    patched_maintenance()
    if REPORT.exists():
        assert json.loads(REPORT.read_text(encoding="utf-8"))["hook"]["patch"] == [list(p) for p in PATCH]


def test_real_maintenance_cycle_runs_a_new_watch_dedups_it_and_never_starves_other_units(w, monkeypatch):
    mt = patched_maintenance()
    broken, good = register(w, wid="aaa-broken"), register(w)
    w.failures[broken["source"]] = urllib.error.URLError("down")
    out = mt.run_cycle(str(w.root), cycle_ctx())
    assert out["unit"]["kind"] == "upstream_watch" and out["unit"]["id"] == good["watch_id"] and out["unit"]["did_work"]  # the broken unit sorted first and was skipped
    assert out["unit"]["detail"]["status"] == "QUALIFICATION_REQUIRED" and out["decision"] == "no justified change"
    assert w.kv("upstream/state/aaa-broken")["failure"]["kind"] == "UPSTREAM_UNAVAILABLE"
    out2 = mt.run_cycle(str(w.root), cycle_ctx())  # next cycle, nothing changed
    assert not out2["unit"]["did_work"] and out2["unit"]["id"] == "aaa-broken" and "cleanup" in out2  # not a new action; the rest of the cycle (cleanup/status) still ran
    assert len(w.kv(key_of(good))["actions"]) == 1 and len(w.kv(key_of(good))["observations"]) == 2
    assert [x["watch_id"] for x in U.status(w.root) if x["failure"]] == ["aaa-broken"]


def test_real_cycle_yields_to_foreground_and_to_hold_and_writes_nothing(w):
    mt = patched_maintenance()
    spec = register(w)
    assert mt.run_cycle(str(w.root), cycle_ctx(lambda: True))["yielded"]
    flip = iter([False, True, True, True, True, True, True])  # waiting appears after the retrieval, before the write
    r = U.run_watch(w.root, spec["watch_id"], {"queue_waiting": lambda: next(flip)})
    assert r.get("yielded") and w.kv(key_of(spec)) is None and w.reads["source"] == 1
    s = Store(w.root)
    SV.control_flags(s, maintenance_hold=True)
    s.close()
    reads = dict(w.reads)
    assert U.run_watch(w.root, spec["watch_id"])["yielded"] and w.reads == reads and w.kv(key_of(spec)) is None  # an operator call does not bypass the hold either
    s = Store(w.root)
    SV.control_flags(s, maintenance_hold=False, pause=True)
    s.close()
    assert U.run_watch(w.root, spec["watch_id"])["yielded"]
    s = Store(w.root)
    SV.control_flags(s, pause=False)
    s.close()
    (w.root / "STOP").write_text("x")
    assert U.run_watch(w.root, spec["watch_id"])["yielded"] and w.kv(key_of(spec)) is None


def seed(sv, n):
    with O._txn(sv.s):
        sv.s.set(SV.EPI, [{"job_id": f"x{i}", "outcome": "FAILED", "family": "other", "signature": "S", "at": 0} for i in range(n)])


def test_supervisor_owned_recurrence_is_distinguishable_from_operator_and_idle_command(w, monkeypatch):
    mt = patched_maintenance()
    monkeypatch.setitem(sys.modules, "hive.maintenance", mt)
    spec = register(w)
    clock = lambda: 1e6
    sv = SV.Supervisor(w.root, clock=clock); seed(sv, 8)
    assert sv.run(once=True) == "maintenance"  # the recurring loop: step -> maintenance_due -> hive.maintenance.run_cycle -> the watch unit
    rec = w.kv(key_of(spec))
    s = Store(w.root); obs = s.read_artifact(rec["last_observation"]); s.close()
    o = obs["origin"]
    assert o["origin"] == "supervisor_step" and o["maintenance_n"] == 1 and o["pid"] == os.getpid() and o["owner"].startswith("sup-") and rec["origin_counts"] == {"supervisor_step": 1}
    assert w.kv(SV.MAINT)["n"] == 1 and w.kv("supervisor/maintenance/1")["state"] == "COMPLETE" and w.kv("upstream/state/" + spec["watch_id"])["last_ordinal"] == 1
    sv = SV.Supervisor(w.root, clock=clock); seed(sv, 16)
    assert sv.run(once=True) == "maintenance"  # the second recurrence, same unchanged basis: counted, no new action
    r = w.kv(key_of(spec))
    assert r["origin_counts"] == {"supervisor_step": 2} and len(r["actions"]) == 1 and len(r["observations"]) == 2
    assert SV.idle(w.root)["ran"] is True  # the operator-triggered single cycle through the same seam
    assert U.run_watch(w.root, spec["watch_id"])["detail"]["origin"] == "operator_or_unattested"  # the operator API
    st = U.status(w.root)[0]
    assert st["origin_counts"] == {"supervisor_step": 2, "supervisor_idle_command": 1, "operator_or_unattested": 1} and st["observations"] == 4 and st["actions"] == 1
    # held by the root-owned dispatcher: maintenance never starts, so the watch is not run
    s = Store(w.root); SV.control_flags(s, maintenance_hold=True); s.close()
    sv = SV.Supervisor(w.root, clock=clock); seed(sv, 24)
    reads = dict(w.reads)
    assert sv.run(once=True) == "idle" and w.reads == reads


def test_watch_is_due_once_per_supervisor_numbered_cycle(w):
    spec = register(w)
    assert len(U.units(w.root)) == 1
    s = Store(w.root); s.set(SV.MAINT, {"n": 4, "last_at": 0, "last_count": 0}); s.set(U.STATE + spec["watch_id"], {"last_ordinal": 5}); s.close()
    assert U.units(w.root) == []  # already observed in cycle 5
    s = Store(w.root); s.set(SV.MAINT, {"n": 5, "last_at": 0, "last_count": 0}); s.close()
    assert len(U.units(w.root)) == 1  # cycle 6 is the next due run
    s = Store(w.root); s.set(U.IDX, "corrupt"); s.close()
    u = U.units(w.root)
    assert u[0]["kind"] == "upstream_inspect" and not U.run_unit(w.root, u[0], {})["did_work"]  # a broken index is visible, never an exception in maintenance


def test_canonical_preserving_basis_matches_the_existing_p11_digest_shape(w):
    """The runtime basis is the same seven fields the operator script hashed, so an unchanged real upstream dedups against the existing canonical record."""
    spec = register(w)
    U.run_watch(w.root, spec["watch_id"])
    basis = w.kv(key_of(spec))["basis"]
    assert set(basis) == set(U.BASIS_KEYS)
    assert w.kv(key_of(spec))["basis_sha256"] == MS._sha(basis)
    legacy = {"basis_sha256": MS._sha(basis), "claim": w.kv(key_of(spec))["claim"], "action_ref": "artifacts/" + "1" * 64 + ".json", "actions": ["artifacts/" + "1" * 64 + ".json"], "observations": ["a", "b"]}
    s = Store(w.root); s.set(key_of(spec), legacy); s.close()  # the shape the operator script left in canonical
    r = U.run_watch(w.root, spec["watch_id"])
    assert not r["did_work"] and r["detail"]["duplicate_action"] and r["detail"]["action_count"] == 1 and r["detail"]["observation_count"] == 3
    assert w.kv(key_of(spec))["origin_counts"] == {"operator_script_legacy": 2, "operator_or_unattested": 1}


def test_operator_cli_registers_the_peft_watch_and_reports_status(w, capsys):
    assert U.main(["--store", str(w.root), "register-peft", "test-operator"]) == 0
    assert json.loads(capsys.readouterr().out)["created"] is True
    assert U.main(["--store", str(w.root), "status"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert [x["watch_id"] for x in st] == ["peft-adapter-key-compatibility"] and st[0]["observations"] == 0 and st[0]["actions"] == 0


# ---------------------------------------------------------------- U1: a hold or foreground work arriving during a FAILING retrieval writes nothing
EXPECT = {"unavailable": "UPSTREAM_UNAVAILABLE", "refused": "SOURCE_REFUSED", "identity": "LOCAL_IDENTITY_UNAVAILABLE", "error": "WATCH_ERROR"}


def kv_rows(root):
    s = Store(root)
    try:
        return {k: v for k, v in s.db.execute("SELECT key,value FROM kv")}
    finally:
        s.close()


def set_control(w, how, fg):
    """The gate arrives NOW (called from inside the retrieval): a supervisor control flag, the STOP file, or foreground work."""
    if how == "foreground":
        fg.append(True)
    elif how == "stop_file":
        (w.root / "STOP").write_text("x")
    else:
        s = Store(w.root)
        SV.control_flags(s, **{how: True})
        s.close()


def failing_retrieval(w, kind, arrive):
    """A retrieval that signals `arrive()` and then fails the way `kind` fails."""
    def src(url, root, q):
        if kind in ("unavailable", "refused", "error"):
            arrive()
            raise {"unavailable": urllib.error.URLError("down"), "refused": ValueError("no text"), "error": RuntimeError("boom")}[kind]
        return w._source(url, root, q)

    def ident():
        if kind == "identity":
            arrive()
            return {"error": "interpreter missing"}
        return w._identity()
    return U.Retrieval(src, w._bytes, ident, w._clock)


@pytest.mark.parametrize("how", ["maintenance_hold", "pause", "stop_file", "foreground"])
@pytest.mark.parametrize("kind", list(EXPECT))
def test_u1_hold_or_foreground_arriving_during_a_failing_retrieval_writes_nothing(w, monkeypatch, kind, how):
    spec = register(w)
    fg = []
    monkeypatch.setattr(U, "RETRIEVE", failing_retrieval(w, kind, lambda: set_control(w, how, fg)))
    before, n_art = kv_rows(w.root), w.artifacts()
    r = U.run_watch(w.root, spec["watch_id"], {"queue_waiting": lambda: bool(fg)})
    assert r["yielded"] and not r["did_work"] and r["suppressed_failure"] == EXPECT[kind] and "not recorded" in r["outcome"]
    after = kv_rows(w.root)
    after.pop("supervisor/control", None)  # the test's own hold flag; everything else must be byte-identical: no watch, state, ordinal, claim, action or accounting row
    assert after == before and w.artifacts() == n_art
    assert w.kv(U.STATE + spec["watch_id"]) is None and w.kv(spec["key"]) is None


@pytest.mark.parametrize("kind", list(EXPECT))
def test_u1_control_the_same_failure_without_a_hold_is_persisted(w, monkeypatch, kind):
    spec = register(w)
    monkeypatch.setattr(U, "RETRIEVE", failing_retrieval(w, kind, lambda: None))
    r = U.run_watch(w.root, spec["watch_id"], {"queue_waiting": lambda: False})
    assert not r.get("yielded") and r["failure"] == EXPECT[kind]
    assert w.kv(U.STATE + spec["watch_id"])["failure"]["kind"] == EXPECT[kind]


@pytest.mark.parametrize("path", ["failure", "success"])
def test_u1_hold_arriving_after_the_reservation_cancels_it_and_writes_nothing(w, monkeypatch, path):
    spec = register(w)
    if path == "failure":
        w.failures[spec["source"]] = urllib.error.URLError("down")
    real = DA.reserve

    def reserve_then_hold(*a, **k):
        res = real(*a, **k)
        set_control(w, "maintenance_hold", [])
        return res
    monkeypatch.setattr(DA, "reserve", reserve_then_hold)
    before, n_art = kv_rows(w.root), w.artifacts()
    r = U.run_watch(w.root, spec["watch_id"])
    assert r["yielded"] and not r["did_work"]
    after = kv_rows(w.root)
    assert all(k.startswith("resources/") or k == "supervisor/control" for k in set(after) - set(before))  # accounting only
    assert w.kv(spec["key"]) is None and w.kv(U.STATE + spec["watch_id"]) is None and w.kv(MS.CLAIMS) is None and w.artifacts() == n_art
    recs = [json.loads(v) for k, v in after.items() if k.startswith(DA.REC)]
    assert len(recs) == 1 and recs[0]["state"] == "RELEASED" and recs[0]["outcome"] == "cancelled"


def test_u1_held_during_retrieval_under_the_real_supervisor_marks_no_ordinal_and_stays_due(w, monkeypatch):
    mt = patched_maintenance()
    monkeypatch.setitem(sys.modules, "hive.maintenance", mt)
    spec = register(w)
    monkeypatch.setattr(U, "RETRIEVE", failing_retrieval(w, "unavailable", lambda: set_control(w, "maintenance_hold", [])))
    sv = SV.Supervisor(w.root, clock=lambda: 1e6)
    seed(sv, 8)
    assert sv.run(once=True) == "maintenance"
    assert w.kv("supervisor/maintenance/1")["state"] == "YIELDED" and w.kv(SV.MAINT)["n"] == 0  # the cycle yielded and stays due
    assert w.kv(U.STATE + spec["watch_id"]) is None and w.kv(spec["key"]) is None


# ---------------------------------------------------------------- U2: a failed optional import is represented locally and never aborts later ordinary units
@pytest.fixture
def broken_import(monkeypatch):
    """hive.upstream_learning is findable (find_spec truthy) but every import of it fails; returns the list of failed import attempts."""
    attempts = []

    class Loader(importlib.abc.Loader):
        def create_module(self, spec):
            return None

        def exec_module(self, module):
            attempts.append(1)
            raise ImportError("optional dependency vanished")

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            return importlib.util.spec_from_loader(name, Loader()) if name == "hive.upstream_learning" else None
    monkeypatch.delitem(sys.modules, "hive.upstream_learning")
    monkeypatch.delattr(hive, "upstream_learning")
    monkeypatch.setattr(sys, "meta_path", [Finder(), *sys.meta_path])
    return attempts


def episode(job="zzz-job"):
    return {"job_id": job, "source_group": "g1", "objective": "repair broken reference resolver in site tool", "source_revision": "abc", "repository": "C:/r/site",
            "allowed_files": ["tools/resolve.py"], "checks": ["python -m unittest"], "artifact_refs": ["artifacts/" + "a" * 64 + ".json"], "outcome": "VERIFIED",
            "provenance": {"executor": "source_workflow", "data_kind": "synthetic"}}


def count_enumerations(mt):
    n, orig = [], mt._skill_units
    mt._skill_units = lambda *a, **k: n.append(1) or orig(*a, **k)
    return n


def test_u2_import_failure_is_local_visible_and_a_later_ordinary_unit_still_runs(w, broken_import, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    mt = patched_maintenance()
    enumerations = count_enumerations(mt)
    out = mt.run_cycle(str(w.root), cycle_ctx(source_episodes=[episode()]))
    assert out["unit"]["kind"] == "consolidate_episode" and out["unit"]["did_work"] and len(ES.list_skills(str(w.root))) == 1  # the ordinary unit ran AFTER the failed upstream unit
    assert len(enumerations) >= 2 and len(broken_import) == len(enumerations)  # one failed import per enumeration; the dispatch never imports the failed module again
    assert any(u["kind"] == "upstream_inspect" for u in out["learning_status"]["units"])  # and the failure stays visible in the surfaced state


def test_u2_import_failure_alone_is_a_visible_no_work_result_and_the_rest_of_the_cycle_completes(w, broken_import):
    mt = patched_maintenance()
    r = mt.learning_unit(str(w.root), cycle_ctx())
    assert r["kind"] == "upstream_inspect" and r["did_work"] is False and r["status"] == "NEEDS_INPUT" and "ImportError: optional dependency vanished" in r["outcome"]
    out = mt.run_cycle(str(w.root), cycle_ctx())
    assert out["unit"]["kind"] == "upstream_inspect" and not out["unit"]["did_work"] and out["decision"] == "no justified change" and "cleanup" in out


def test_u2_the_superseded_unguarded_hook_aborts_the_cycle_so_these_tests_are_discriminating(w, broken_import, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    mt = patched_maintenance([PATCH[0], OLD_DISPATCH])
    with pytest.raises(ImportError, match="optional dependency vanished"):
        mt.run_cycle(str(w.root), cycle_ctx(source_episodes=[episode()]))
    assert not ES.list_skills(str(w.root))  # the later ordinary unit never ran


def test_u2_dispatch_failure_after_a_good_import_is_did_work_false_and_later_units_run(w, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    register(w)

    def boom(*a, **k):
        raise RuntimeError("dispatch exploded")
    monkeypatch.setattr(U, "run_unit", boom)
    mt = patched_maintenance()
    r = mt.learning_unit(str(w.root), cycle_ctx())
    assert r["kind"] == "upstream_watch" and not r["did_work"] and "upstream watch dispatch failed: RuntimeError: dispatch exploded" in r["outcome"]
    out = mt.run_cycle(str(w.root), cycle_ctx(source_episodes=[episode("zzz-job")]))  # the watch (id sorts first) fails, then the ordinary unit works
    assert out["unit"]["kind"] == "consolidate_episode" and out["unit"]["did_work"]
