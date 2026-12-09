"""P11 runtime upstream watch: registered installed-component watches as ordinary maintenance units (the existing sleep cycle, Store, claims, disk admission).

No daemon, scheduler, second Store, install, model call, activation or selection authority. An operator REGISTERS a watch (an installed component, its upstream source and
release, the claim, the installed interface to read, the gap to raise); `units`/`run_unit` are called by hive.maintenance exactly like operational_learning's units. A watch is
due once per supervisor-numbered maintenance cycle (the existing cadence); there is no other timer. Per cycle one retrieval -> evidence basis -> dedup:

  unchanged basis      -> one observation (recorded, small), NO new action, no re-diagnosis, did_work False (never starves another unit)
  changed basis        -> one new action (QUALIFICATION_REQUIRED) + claim version; history is kept
  installed interface now names the checked parameter -> REQUALIFICATION_REQUIRED (a real status; the stale gap is not repeated)
  upstream unavailable / source no longer supports the claim / registration or identity invalid -> an explicit failure state for THAT watch only (deduplicated)

Retained evidence keeps the full bounded source and release bytes as content-addressed artifacts (`upstream_raw_bytes`), so a reviewer recomputes every raw hash.
Every observation says who ran it: a supervisor step (the recurring loop), the supervisor idle command, or an operator/unattested caller."""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
import re
import time
import urllib.request
from collections import namedtuple
from pathlib import Path

from . import disk_admission as DA
from . import memory_store as M
from . import research_tools as RT
from .operator_runtime import Refused, _txn
from .storage import Store, _json, _start_token

SCHEMA = "hive-upstream-watch-v1"
IDX, WATCH, STATE = "upstream/watches", "upstream/watch/", "upstream/state/"
ROOT = Path(__file__).resolve().parents[2]
SOURCE_ACCEPT, RELEASE_ACCEPT = "text/html,text/plain,application/json", "application/vnd.github+json"
ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
BASIS_KEYS = ("source_raw_sha256", "source_rendered_sha256", "release_id", "published_at", "installed_peft_sha256", "installed_environment", "hive_engine_sha256")  # the existing P11 basis


class UpstreamUnavailable(Exception): kind = "UPSTREAM_UNAVAILABLE"
class SourceRefused(Exception): kind = "SOURCE_REFUSED"
class LocalIdentityError(Exception): kind = "LOCAL_IDENTITY_UNAVAILABLE"
class _Yield(Exception): """A hold or foreground work is present: no watch, state, action, claim or accounting write is made."""


# ---------------------------------------------------------------- retrieval (one injectable seam: tests replace RETRIEVE, runtime uses the existing source reader)
def _http_bytes(url, accept, timeout=15):
    """The existing source reader's guards (public https, same-host redirects, 256 KiB bound), returning the exact bytes."""
    RT._public_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "HIVE-upstream-watch/1", "Accept": accept})
    with urllib.request.build_opener(RT._Redirect()).open(req, timeout=timeout) as r:
        raw = r.read(RT.MAX_SOURCE_BYTES + 1)
    if len(raw) > RT.MAX_SOURCE_BYTES:
        raise ValueError("upstream response exceeds the existing source-reader bound")
    return raw


def _run_identity():
    from . import adapter_runtime as AR  # the pinned training environment's identity: a job-confined subprocess, no torch, no CUDA, no model
    return AR.run_identity()


Retrieval = namedtuple("Retrieval", "source bytes identity clock")
RETRIEVE = Retrieval(RT.read_source, _http_bytes, _run_identity, time.time)


# ---------------------------------------------------------------- the registered watch
def peft_watch():
    """The existing PEFT adapter-key watch (maintenance/upstream/peft-adapter-key-compatibility), exactly the inputs the P11 operator script used."""
    peft = "D:/envs/soup-p02-gpu/Lib/site-packages/peft/peft_model.py"
    return {"schema": SCHEMA, "watch_id": "peft-adapter-key-compatibility", "key": "maintenance/upstream/peft-adapter-key-compatibility", "component": "peft",
            "source": "https://raw.githubusercontent.com/huggingface/peft/v0.22.0/src/peft/peft_model.py",
            "release": "https://api.github.com/repos/huggingface/peft/releases/tags/v0.22.0", "release_tag": "v0.22.0",
            "release_html_url": "https://github.com/huggingface/peft/releases/tag/v0.22.0", "question": "strict_adapter_check missing unexpected keys error",
            "claim_id": "p11-peft-strict-adapter-check", "family": "peft-adapter-serving",
            "assertion": 'strict_adapter_check (`Literal["warn", "error", "ignore"]`, *optional*, defaults to `"warn"`):',
            "installed": {"module_file": peft, "class": "PeftModel", "methods": ["from_pretrained", "load_adapter"], "interface_param": "strict_adapter_check",
                          "engine_file": str(ROOT / "src/hive/adapter_runtime.py"),
                          "locally_exercised": {"record": str(ROOT / "build/engine-20261204/cohesive/p09-adapter-gated-run003-root-readback.json"),
                                                "sha256": "dacdd9b79bc433fa11823224454435c828f98f4ab7607840ca683c8f4ffdee39",
                                                "scope": "controlled fixture train/export/gated serving, isolation and restore",
                                                "strict_missing_or_unexpected_key_refusal": "NOT_EXERCISED"}},
            "gap": {"named_gap": "HIVE validates adapter file identity but has no independently exercised fail-closed proof for missing or unexpected adapter tensor keys.",
                    "next_action": "Freeze and execute valid, missing-key, unexpected-key and incompatible-target adapter-load cases against the installed path; then choose an explicit key check or separately qualified PEFT upgrade.",
                    "acceptance": ["Valid installed adapter retains exact served behavior", "Missing or unexpected tensor keys refuse before generation",
                                   "Incompatible target refuses without corrupting base state", "Base recovery and existing request bindings remain intact"],
                    "requalify_gap": "The installed PEFT loader now names strict_adapter_check: the earlier gap record (no named strict check) no longer describes the installed path, and nothing here shows what the installed check does.",
                    "requalify_next_action": "Re-diagnose against the installed interface: exercise valid, missing-key, unexpected-key and incompatible-target loads with the installed check at the settings HIVE can use; then choose an explicit check or keep the default."}}


def _validate_spec(spec):
    bad = []
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA:
        raise Refused(f"watch spec must be a {SCHEMA} object")
    for k in ("watch_id", "key", "component", "source", "release", "release_tag", "release_html_url", "question", "claim_id", "family", "assertion"):
        if not isinstance(spec.get(k), str) or not spec[k].strip():
            bad.append(k)
    if not bad and not (ID_RE.fullmatch(spec["watch_id"]) and spec["key"].startswith("maintenance/upstream/") and spec["source"].startswith("https://") and spec["release"].startswith("https://")):
        bad.append("watch_id/key/source/release shape")
    ins, gap = spec.get("installed"), spec.get("gap")
    if not (isinstance(ins, dict) and all(isinstance(ins.get(k), str) and ins[k] for k in ("module_file", "class", "interface_param", "engine_file"))
            and isinstance(ins.get("methods"), list) and ins["methods"] and all(isinstance(m, str) for m in ins["methods"])):
        bad.append("installed")
    if not (isinstance(gap, dict) and all(isinstance(gap.get(k), str) and gap[k] for k in ("named_gap", "next_action", "requalify_gap", "requalify_next_action"))
            and isinstance(gap.get("acceptance"), list) and gap["acceptance"]):
        bad.append("gap")
    if bad:
        raise Refused("invalid watch spec: " + ", ".join(bad))


def register(store_root, spec, authority):
    """Operator, explicit. Record one immutable watch (idempotent for the identical spec; a changed spec needs a new watch_id). Only registered watches are ever monitored."""
    _validate_spec(spec)
    if not isinstance(authority, str) or not authority.strip():
        raise Refused("registration needs an authority")
    s = Store(store_root)
    try:
        with _txn(s):
            idx, cur, digest = s.get(IDX, []), s.get(WATCH + spec["watch_id"]), M._sha(spec)
            if cur:
                if cur.get("spec_sha256") == digest:
                    return {"watch_id": spec["watch_id"], "created": False, "spec_ref": cur["spec_ref"]}
                raise Refused(f"watch {spec['watch_id']} is registered with a different spec: register a new watch_id")
            for other in idx:
                try:
                    other_key = s.read_artifact((s.get(WATCH + other) or {}).get("spec_ref"))["key"]
                except (ValueError, OSError, KeyError, TypeError):
                    continue  # a malformed older registration cannot own a key
                if other_key == spec["key"]:
                    raise Refused(f"state key {spec['key']} already belongs to watch {other}")
            ref = s.put_artifact(spec)
            s.set(WATCH + spec["watch_id"], {"spec_ref": ref, "spec_sha256": digest, "registered_at": time.time(), "authority": authority.strip()})
            s.set(IDX, idx + [spec["watch_id"]])
        return {"watch_id": spec["watch_id"], "created": True, "spec_ref": ref}
    finally:
        s.close()


def _load(s, watch_id):
    rec = s.get(WATCH + str(watch_id))
    if not isinstance(rec, dict):
        raise Refused(f"watch {watch_id!r} is not registered")
    try:
        spec = s.read_artifact(rec.get("spec_ref"))
    except (ValueError, OSError) as e:
        raise Refused(f"watch spec unreadable: {e}") from None
    if M._sha(spec) != rec.get("spec_sha256") or spec.get("watch_id") != watch_id:
        raise Refused("registered watch spec does not match its recorded digest")
    _validate_spec(spec)
    return spec


# ---------------------------------------------------------------- evidence gathering (no store access)
def _blob(url, raw):
    return {"kind": "upstream_raw_bytes", "source": url, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "encoding": "base64", "data": base64.b64encode(raw).decode("ascii")}


def read_blob(store, ref):
    """-> exact retained bytes, verified against the blob's own digest and length."""
    b = store.read_artifact(ref)
    raw = base64.b64decode(b["data"], validate=True)
    if b.get("kind") != "upstream_raw_bytes" or hashlib.sha256(raw).hexdigest() != b["sha256"] or len(raw) != b["bytes"]:
        raise ValueError("retained upstream bytes do not match their digest")
    return raw


def _identity(spec, R):
    ins = spec["installed"]
    try:
        ident = R.identity()
        if not isinstance(ident, dict) or ident.get("error"):
            raise ValueError((ident or {}).get("error", "identity unavailable") if isinstance(ident, dict) else "identity unavailable")
        raw, engine = Path(ins["module_file"]).read_bytes(), Path(ins["engine_file"]).read_bytes()
        cls = next((n for n in ast.parse(raw).body if isinstance(n, ast.ClassDef) and n.name == ins["class"]), None)
        methods = {n.name: [a.arg for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs]
                   for n in (cls.body if cls else []) if isinstance(n, ast.FunctionDef) and n.name in ins["methods"]}
        if len(methods) != len(ins["methods"]):
            raise ValueError("installed loader methods not found")
    except (OSError, SyntaxError, ValueError) as e:
        raise LocalIdentityError(f"{type(e).__name__}: {str(e)[:200]}") from None
    return {"training_env": ident, "peft_source": ins["module_file"], "peft_source_sha256": hashlib.sha256(raw).hexdigest(), "loader_parameters": methods,
            "hive_engine_path": ins["engine_file"], "hive_engine_sha256": hashlib.sha256(engine).hexdigest(), "locally_exercised": ins.get("locally_exercised")}


def _gather(spec, R):
    try:
        envelope = R.source(spec["source"], str(ROOT), spec["question"])
        raw, release_raw = R.bytes(spec["source"], SOURCE_ACCEPT), R.bytes(spec["release"], RELEASE_ACCEPT)
    except ValueError as e:
        raise SourceRefused(f"{type(e).__name__}: {str(e)[:240]}") from None
    except OSError as e:  # URLError/HTTPError/timeouts/DNS are all OSError
        raise UpstreamUnavailable(f"{type(e).__name__}: {str(e)[:240]}") from None
    try:
        normalized = RT.normalize_evidence(envelope)
        data = json.loads(release_raw)
    except ValueError as e:
        raise SourceRefused(f"{type(e).__name__}: {str(e)[:240]}") from None
    if hashlib.sha256(raw).hexdigest() != normalized["raw_sha256"] or len(raw) != normalized["raw_bytes"]:
        raise UpstreamUnavailable("source changed between the reader fetch and the byte capture; retried at the next cycle")
    passage = next((p for p in normalized["supporting_passages"] if spec["assertion"] in p["passage"]), None)
    if passage is None:
        raise SourceRefused("watched upstream claim no longer has the expected source support")
    if not (isinstance(data, dict) and data.get("tag_name") == spec["release_tag"] and data.get("html_url") == spec["release_html_url"] and not data.get("draft") and not data.get("prerelease")):
        raise SourceRefused("unexpected release identity")
    text = raw.decode("utf-8", errors="replace")
    rendered = "\n".join(x.strip() for x in text.splitlines() if x.strip())
    release = {"retrieved_at": R.clock(), "raw_sha256": hashlib.sha256(release_raw).hexdigest(), "source": spec["release"], "id": data["id"], "tag": data["tag_name"],
               "published_at": data["published_at"], "created_at": data["created_at"], "url": data["html_url"]}
    return {"normalized": normalized, "raw": raw, "release_raw": release_raw, "release": release, "installed": _identity(spec, R),
            "rendered_reproduced": hashlib.sha256(rendered.encode("utf-8")).hexdigest() == normalized["rendered_sha256"]}


# ---------------------------------------------------------------- invocation evidence and gates
def _ordinal(s):
    from . import supervisor as SV
    return (s.get(SV.MAINT) or {}).get("n", 0) + 1  # the supervisor numbers its maintenance cycles; this is the existing cadence


def _origin(s, ctx):
    """Who ran this: the live supervisor-instance holder in a maintenance step, the supervisor idle command, or an operator/unattested caller."""
    from . import supervisor as SV
    owner = getattr(getattr((ctx or {}).get("queue_waiting"), "__self__", None), "owner", None)
    inst = s.get(SV.INST) or {}
    if owner and inst.get("owner") == owner and inst.get("pid") == os.getpid() and inst.get("token") == _start_token(os.getpid()):
        n = _ordinal(s)
        m = s.get(f"supervisor/maintenance/{n}") or {}
        return {"origin": "supervisor_step" if (s.get(SV.SUP) or {}).get("owner") == owner else "supervisor_idle_command", "owner": owner, "pid": inst["pid"], "token": inst["token"],
                "maintenance_n": n if m.get("state") == "MAINTENANCE" else None, "maintenance_started_at": m.get("started_at")}
    return {"origin": "operator_or_unattested", "ctx_supplied": ctx is not None}


def _held(s, store_root):
    from . import supervisor as SV
    c = s.get(SV.CTL, {}) or {}
    return bool(c.get("pause") or c.get("stop") or c.get("maintenance_hold") or (Path(store_root) / "STOP").exists())


def _need(s, payloads, kv_values):
    """Bytes this write adds, from the actual payloads: artifacts once + each kv row rewritten as whole pages in the db and the WAL. An accounting hold, not a ceiling."""
    page = s.db.execute("PRAGMA page_size").fetchone()[0]
    return sum(len(_json(p).encode("utf-8")) for p in payloads) + sum((len(_json(v).encode("utf-8")) // page + 3) * page * 2 for v in kv_values)


def _blocked(store_root, waiting):
    """The one fresh gate: pause/stop/STOP/maintenance_hold or foreground work, read now (never a snapshot)."""
    s = Store(store_root)
    try:
        return _held(s, store_root) or bool(waiting())
    finally:
        s.close()


def _reserved(store_root, watch_id, need, fn, gate):
    """The existing disk admission around one canonical write, gated fresh before the reservation record and again before the write (_Yield, reservation released 'cancelled').
    A refusal affects this watch only. EVERY canonical write of a watch (observation, action, state, failure) goes through here."""
    if gate():
        raise _Yield()
    res = DA.reserve(store_root, f"upstream-watch/{watch_id}", [{"path": str(Path(store_root) / "artifacts"), "bytes": need, "kind": "output", "observe_growth": False}])
    outcome = "error"
    try:
        if gate():
            outcome = "cancelled"
            raise _Yield()
        out = fn()
        outcome = "ok"
        return out
    finally:
        DA.release(store_root, res["rid"], outcome)


def _yielded(why, **kw):
    return _res(False, why, yielded=True, **kw)


def _res(did, outcome, **kw):
    return {"did_work": did, "outcome": outcome, **kw}


def _fail(store_root, watch_id, kind, exc, origin, gate):
    """Explicit, deduplicated failure state for ONE watch; touches no action, claim or other watch. A repeat of the same failure only increments a counter. Under a hold or foreground
    work (checked fresh here, after the failed retrieval) nothing is written: no state, no ordinal mark, no reservation; the cycle yields."""
    detail = f"{type(exc).__name__}: {str(exc)[:300]}"
    sig = M._sha({"kind": kind, "detail": re.sub(r"\d+", "#", detail)})[:16]
    s = Store(store_root)
    try:
        prev = s.get(STATE + watch_id) or {}
        fail = prev.get("failure") or {}
        same = fail.get("signature") == sig
        state = dict(prev, watch_id=watch_id, failure={"kind": kind, "signature": sig, "detail": detail, "first_at": fail.get("first_at") if same else time.time(),
                                                      "count": (fail.get("count", 0) + 1) if same else 1, "last_at": time.time()},
                     last_attempt={"at": time.time(), "outcome": kind, "origin": origin})
        if origin["origin"].startswith("supervisor"):
            state["last_ordinal"] = _ordinal(s)
        _reserved(store_root, watch_id, _need(s, [], [state]), lambda: s.set(STATE + watch_id, state), gate)
    except _Yield:
        return _yielded(f"held or foreground work is present; the {kind} failure was not recorded", suppressed_failure=kind)
    except Exception as e:  # the failure itself could not be retained: still never raise into the maintenance cycle
        detail += f" (not retained: {type(e).__name__})"
    finally:
        s.close()
    return _res(False, f"{kind}: {detail}", status={"RECORD_REFUSED": "LOCAL_RESOURCE_LIMIT", "UPSTREAM_UNAVAILABLE": "AWAITING_CHECK"}.get(kind, "NEEDS_INPUT"),
                failure=kind, next_action="retried at the next maintenance cycle; other watches and units are unaffected")


# ---------------------------------------------------------------- one watch, one run
def run_watch(store_root, watch_id, ctx=None):
    """Observe one registered watch once. -> {did_work, outcome, status?, detail?, next_action?}. Never raises for a per-watch failure. did_work is True only for a NEW actionable
    status; an unchanged observation is recorded (counts) but does no work and never starves another unit. Honours foreground work, pause/stop/STOP file and maintenance_hold."""
    given, ctx = ctx, ctx or {}
    waiting = ctx.get("queue_waiting") or (lambda: False)
    gate = lambda: _blocked(store_root, waiting)
    if gate():
        return _yielded("held or foreground work is waiting")
    s = Store(store_root)
    try:
        origin = _origin(s, given)
        try:
            spec, err = _load(s, watch_id), None
        except Refused as e:
            spec, err = None, e
    finally:
        s.close()
    if err:
        return _fail(store_root, str(watch_id), "REGISTRATION_INVALID", err, origin, gate)
    try:
        got = _gather(spec, RETRIEVE)
    except (UpstreamUnavailable, SourceRefused, LocalIdentityError) as e:
        return _fail(store_root, watch_id, e.kind, e, origin, gate)
    except Exception as e:  # a malformed injected/extension failure in this watch is isolated and visible
        return _fail(store_root, watch_id, "WATCH_ERROR", e, origin, gate)
    if gate():  # foreground work or a hold arrived during retrieval: nothing is written
        return _yielded("held or foreground work arrived during retrieval; nothing written")
    try:
        return _record(store_root, spec, got, origin, gate)
    except _Yield:
        return _yielded("held or foreground work arrived before the write; nothing written")
    except Exception as e:
        return _fail(store_root, watch_id, "RECORD_REFUSED" if isinstance(e, DA.RL.Refused) else "WATCH_ERROR", e, origin, gate)


def _record(store_root, spec, got, origin, gate):
    ins, gap, key, wid = spec["installed"], spec["gap"], spec["key"], spec["watch_id"]
    normalized, release, installed = got["normalized"], got["release"], got["installed"]
    named = any(ins["interface_param"] in args for args in installed["loader_parameters"].values())
    basis = {"source_raw_sha256": normalized["raw_sha256"], "source_rendered_sha256": normalized["rendered_sha256"], "release_id": release["id"], "published_at": release["published_at"],
             "installed_peft_sha256": installed["peft_source_sha256"], "installed_environment": installed["training_env"], "hive_engine_sha256": installed["hive_engine_sha256"],
             **({"installed_interface_names": ins["interface_param"]} if named else {})}
    digest = M._sha(basis)
    src_blob, rel_blob, observed_at = _blob(spec["source"], got["raw"]), _blob(spec["release"], got["release_raw"]), RETRIEVE.clock()
    s = Store(store_root)
    try:
        prev_rec = s.get(key) or {}
        refs = "artifacts/" + "0" * 64 + ".json"

        def observation(blobs):
            return {"kind": "upstream_observation", "schema": SCHEMA, "watch_id": wid, "key": key, "observed_at": observed_at, "origin": origin, "basis_sha256": digest, "basis": basis,
                    "source": normalized, "source_bytes_ref": blobs[0], "source_bytes_sha256": src_blob["sha256"], "rendered_reproduced": got["rendered_reproduced"],
                    "release": release, "release_bytes_ref": blobs[1], "release_bytes_sha256": rel_blob["sha256"], "installed": installed, "interface_named": named,
                    "automatic_upgrade": False, "activation": None}

        def action(claim_ref, obs_ref, blobs, prev):
            body = {"kind": "upstream_requalification" if named else "upstream_actionable_gap", "id": key, "watch_id": wid, "basis_sha256": digest,
                    "status": "REQUALIFICATION_REQUIRED" if named else "QUALIFICATION_REQUIRED", "claim_ref": claim_ref, "observation_ref": obs_ref,
                    "named_gap": gap["requalify_gap"] if named else gap["named_gap"], "next_action": gap["requalify_next_action"] if named else gap["next_action"],
                    "acceptance": gap["acceptance"], "installed": installed, "upstream_publish_time": release["published_at"], "retrieval_time": normalized["retrieved_at"],
                    "source_bytes_ref": blobs[0], "release_bytes_ref": blobs[1], "origin": origin, "supersedes_action": prev.get("action_ref"),
                    "changed_basis_fields": [k for k in sorted(set(basis) | set(prev["basis"])) if prev["basis"].get(k) != basis.get(k)] if prev.get("basis") else None,
                    "upstream_capability_locally_verified": False, "automatic_upgrade": False, "no_selection_or_activation": True}
            return body
        state_now = s.get(STATE + wid) or {}
        rec_est = {**prev_rec, "basis": basis, "observations": (prev_rec.get("observations") or []) + [refs], "actions": (prev_rec.get("actions") or []) + [refs], "claim": prev_rec.get("claim") or {"x": [refs] * 8}}
        need = _need(s, [src_blob, rel_blob, observation([refs, refs]), normalized, normalized, action(refs, refs, [refs, refs], prev_rec)], [rec_est, s.get(M.CLAIMS, {}), state_now, state_now])

        def write():
            with _txn(s):
                previous = s.get(key) or {}
                blobs = [s.put_artifact(src_blob), s.put_artifact(rel_blob)]
                obs_ref = s.put_artifact(observation(blobs))
                duplicate = previous.get("basis_sha256") == digest
                if duplicate:
                    head, action_ref = previous["claim"], previous["action_ref"]
                else:
                    source_ref = s.put_artifact(normalized)
                    old = s.get(M.CLAIMS, {}).get(spec["claim_id"])
                    passage = next(p for p in normalized["supporting_passages"] if spec["assertion"] in p["passage"])
                    head = M.claim_version(s, assertion=spec["assertion"], basis="extract", supports=[{"evidence_ref": source_ref, "passage_id": passage["passage_id"]}],
                                           evidence_by_ref={source_ref: normalized}, claim_id=spec["claim_id"], expected_version=(old or {}).get("version", 0),
                                           applicability={"family": spec["family"], "scope": "upstream API claim only"}, origin={"family": spec["family"], "watch": key}, in_txn=True)
                    action_ref = s.put_artifact(action(head["current_ref"], obs_ref, blobs, previous))
                counts = dict(previous.get("origin_counts") or ({"operator_script_legacy": len(previous["observations"])} if previous.get("observations") else {}))
                counts[origin["origin"]] = counts.get(origin["origin"], 0) + 1
                value = {"watch_id": wid, "basis_sha256": digest, "basis": basis, "status": "REQUALIFICATION_REQUIRED" if named else "QUALIFICATION_REQUIRED", "claim": head,
                         "action_ref": action_ref, "actions": previous.get("actions", []) + ([] if duplicate else [action_ref]), "observations": previous.get("observations", []) + [obs_ref],
                         "origin_counts": counts, "last_observation": obs_ref}
                s.set(key, value)
                st = dict(s.get(STATE + wid) or {}, watch_id=wid, failure=None, last_attempt={"at": time.time(), "outcome": "DUPLICATE" if duplicate else "NEW_ACTION", "origin": origin})
                if origin["origin"].startswith("supervisor"):
                    st["last_ordinal"] = _ordinal(s)
                s.set(STATE + wid, st)
            return duplicate, value, obs_ref
        duplicate, value, obs_ref = _reserved(store_root, wid, need, write, gate)
    finally:
        s.close()
    detail = {"watch_id": wid, "key": key, "duplicate_action": duplicate, "action_ref": value["action_ref"], "action_count": len(value["actions"]), "observation_ref": obs_ref,
              "observation_count": len(value["observations"]), "status": value["status"], "origin": origin["origin"], "claim": value["claim"]["current_ref"]}
    if duplicate:
        return _res(False, f"NO_NEW_EVIDENCE: basis unchanged; observation {len(value['observations'])} recorded, no new action", status="NO_NEW_EVIDENCE", detail=detail)
    return _res(True, f"{value['status']}: new evidence basis, action {len(value['actions'])}", status="AWAITING_CHECK", detail=detail, next_action=gap["requalify_next_action"] if named else gap["next_action"])


# ---------------------------------------------------------------- maintenance seam (hive.maintenance calls these exactly as it calls operational_learning's)
def units(store_root):
    """Pending watch units: one per registered watch not yet observed in the current supervisor-numbered maintenance cycle. Never raises (a broken index is a visible unit)."""
    try:
        s = Store(store_root)
        try:
            idx, n, out = s.get(IDX, []), _ordinal(s), []
            if not isinstance(idx, list):
                raise TypeError("watch index is not a list")
            for wid in idx:
                st = s.get(STATE + str(wid))
                if not (isinstance(st, dict) and st.get("last_ordinal") == n):
                    out.append({"tier": 2, "kind": "upstream_watch", "id": str(wid), "need": (0, 0, 0), "category": "maintenance"})
            return out
        finally:
            s.close()
    except Exception as e:
        return [{"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"}]


def run_unit(store_root, unit, ctx):
    """One unit -> {did_work, outcome, status?, detail?, next_action?}. Never raises; yields (did_work False, yielded True) while foreground work waits."""
    try:
        if unit["kind"] == "upstream_inspect":
            return _res(False, unit.get("error", "upstream watch index unreadable"), status="NEEDS_INPUT")
        return run_watch(store_root, unit["id"], ctx)
    except Exception as e:
        return _res(False, f"upstream watch failed: {type(e).__name__}: {str(e)[:200]}", status="NEEDS_INPUT")


def status(store_root):
    """Read-only: per watch the registration, head status, observation vs actionable-action counts by origin, the last attempt and any current failure."""
    s = Store(store_root)
    try:
        out = []
        for wid in s.get(IDX, []):
            try:
                spec = _load(s, wid)
            except Refused as e:
                out.append({"watch_id": wid, "registration": "INVALID", "error": str(e)})
                continue
            rec, st = s.get(spec["key"]) or {}, s.get(STATE + wid) or {}
            out.append({"watch_id": wid, "key": spec["key"], "registration": "OK", "status": rec.get("status"), "observations": len(rec.get("observations") or []),
                        "actions": len(rec.get("actions") or []), "origin_counts": rec.get("origin_counts"), "last_attempt": st.get("last_attempt"), "failure": st.get("failure"),
                        "last_ordinal": st.get("last_ordinal")})
        return out
    finally:
        s.close()


def check_observation(store, obs_ref):
    """Independent recomputation for a reviewer: the retained bytes reproduce the raw digests the evidence declares."""
    o = store.read_artifact(obs_ref)
    src, rel = read_blob(store, o["source_bytes_ref"]), read_blob(store, o["release_bytes_ref"])
    return {"source_raw_ok": hashlib.sha256(src).hexdigest() == o["source"]["raw_sha256"] and len(src) == o["source"]["raw_bytes"],
            "release_raw_ok": hashlib.sha256(rel).hexdigest() == o["release"]["raw_sha256"], "rendered_reproduced": o["rendered_reproduced"], "basis_ok": M._sha(o["basis"]) == o["basis_sha256"]}


def main(argv=None):
    """Operator CLI: register-peft AUTHORITY | status | run WATCH_ID (an operator-labelled observation; it still honours foreground work, pause/stop and maintenance_hold)."""
    import argparse
    p = argparse.ArgumentParser(prog="python -m hive.upstream_learning")
    p.add_argument("--store", required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("register-peft").add_argument("authority")
    sub.add_parser("status")
    sub.add_parser("run").add_argument("watch_id")
    a = p.parse_args(argv)
    out = register(a.store, peft_watch(), a.authority) if a.cmd == "register-peft" else status(a.store) if a.cmd == "status" else run_watch(a.store, a.watch_id)
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 0 if not isinstance(out, dict) or out.get("failure") is None else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
