"""P09 supervised gated CPU adapter fixture wrapper (controlled plumbing only; the specialist stages stay OPEN).

Runs the frozen adapter_runtime.run_fixture (AR) and, inside its `gated_probe` seam (same process, server ready, stub probes done), freezes a P08 comparison of the
base-only incumbent against the freshly trained adapter and evaluates BOTH through the ordinary gated HIVE request path (m2_model.Model, non-stub, canonical lease,
occupancy_parent = the AR parent lease, evaluation_candidate per frozen candidate). Requirements and criteria were frozen in p09-adapter-gated-requirements.json BEFORE
this file or any outcome existed. This module writes no config except through the explicit, reviewed `prepare --apply`.

CLI (Python 3.11, -B -X utf8, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=<repo>/src):
  preflight --evaluator-identity ID [--root R]      read-only; refuses on missing pins/gate/approval/live holds/foreign port listener
  prepare --approver A --approved-at T [--apply --expect-config-sha S] [--root R]   dry proposal (exact bytes + sha256) or, once reviewed, append-only apply
  run --evaluator-identity ID --expect-wrapper-sha256 H [--root R]    the supervised execution (real torch via AR; parent only, after independent review)

Trust limit (disclosed, not hidden): the receipt writer / evaluator role runs in the SAME process as this wrapper and the trainer launcher. Its separation from the candidate
authors is an assigned identity label plus pinned code and structured receipts, not a process or trust boundary.
"""
from __future__ import annotations

import argparse, copy, hashlib, importlib, json, os, subprocess, sys, time, uuid
from pathlib import Path

HERE = Path(__file__).resolve()
CMP = HERE.parents[3]
if str(CMP / "src") not in sys.path: sys.path.insert(0, str(CMP / "src"))

from hive import adapter_learning as AL, adapter_runtime as AR, disk_admission as DA, executable_skills as ES, lineage as L, m2_model as M, m2_workflow as W  # noqa: E402
from hive import local_profile as LP, model_registry as MR, resource_leases as RL, selection_pipeline as SP  # noqa: E402
from hive.checkpoint_manager import Checkpoints  # noqa: E402
from hive.storage import Store, _json, _start_token  # noqa: E402

REQ_PATH = HERE.with_name("p09-adapter-gated-requirements.json")
CFG_PATH = CMP / "configs" / "model_dispatch.json"
APPROVAL_REL = "build/engine-20261204/autonomous/profiles/hive-qwen3-0.6b-peft.approval.json"
CFG_BACKUP = HERE.with_name("p09-adapter-gated-config-before.json")
EVIDENCE = HERE.with_name("p09-adapter-gated-run003-evidence.json")
QUALIFICATION = HERE.with_name("p09-adapter-gated-run003-qualification.json")
MIB = 1 << 20
SEED, KIND = 1, "p09_gated"
CAND_AUTHOR = {"base": "p09-base-incumbent", "adapter": "p09-adapter-trainer-run003"}
COMPARISON_AUTHOR = "p09-gated-wrapper-coordinator"
EVAL_VERSION = "p09-adapter-gated-run.py/1"
QUALIFICATION_PENDING = "pending: derived after close by AL.qualify_plumbing (the AR report cannot be closed during the callback); stub-client probes are author/noncertifying"


def _sha(b): return hashlib.sha256(b).hexdigest()
def _fsha(p): return _sha(Path(p).read_bytes())
def _load_req():
    raw = REQ_PATH.read_bytes()
    return json.loads(raw), _sha(raw)


R, R_SHA = _load_req()
PORT = R["run"]["port"]
REQUIREMENT = dict(R["requirement"])
CALL_TIMEOUT = R["gated_request_policy"]["per_call_timeout_s"]
SAMPLING = dict(R["gated_request_policy"]["sampling"]); SAMPLING.pop("seed", None)
SLOT_KEYS = ("store", "base_ref", "runtime_sha256", "requirement")


class Refused(RuntimeError):
    """Preflight/apply refusal: nothing native ran and nothing was written."""
    def __init__(self, problems): super().__init__("; ".join(problems)); self.problems = list(problems)


class GatedFailure(RuntimeError):
    """A mechanical/assertion failure inside the gated callback: the run fails (children killed, lease settled error)."""


def ensure(cond, msg):
    if not cond: raise GatedFailure(msg)


def _ro(fn, root=None):
    s = ES.ReadOnlyStore(root or RL.canonical_root())
    try: return fn(s)
    finally: s.close()


def _write_json(path, obj, create_only=False):
    path = Path(path)
    if create_only and path.exists(): raise FileExistsError(f"{path} exists: never overwritten")
    AR._atomic_write_json(path, obj)


def _norm(p): return os.path.normcase(os.path.realpath(str(p)))


# ----------------------------------------------------------------------------------------------------------------------- read-only facts
def git_head():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=CMP, capture_output=True, text=True, check=True, timeout=30).stdout.strip()


def check_hold():
    h = R["root_hold"]
    l = _ro(lambda s: s.get(DA.REC + h["rid"]))
    ok = bool(l) and l["state"] == "RESERVED" and (l["pid"], l["token"]) == (h["owner_pid"], h["owner_token"]) and _start_token(l["pid"]) == l["token"]
    return ok, {"rid": h["rid"], "state": (l or {}).get("state"), "pid": (l or {}).get("pid"), "token": (l or {}).get("token"), "live_token": _start_token(h["owner_pid"])}


def canonical_checkpoint():
    return _ro(lambda s: {"current": s.get("current_checkpoint"), "previous": s.get("previous_checkpoint")})


def canonical_holds():
    """Read-only view of live leases, unknown/physical holds, campaign authorization and disk holds (never reconciles or writes)."""
    now = time.time()
    def go(s):
        leases = [l for l in (s.get(RL.LIVE.LEASE + rid) for rid in s.get(RL.LIVE.IDX, [])) if l]
        disks = [l for l in (s.get(DA.REC + rid) for rid in s.get(DA.IDX, [])) if l]
        try: auth = RL._campaign(s.get(RL.LIVE.AMEND) or {})
        except Exception as e: auth = {"invalid": f"{type(e).__name__}: {e}"}
        return {"live_cpu": [l["rid"] for l in RL._live_leases(s, RL.LIVE, now) if RL._device(l) == "cpu"], "live_all": [l["rid"] for l in RL._live_leases(s, RL.LIVE, now)],
                "unknown": [l["rid"] for l in leases if l["state"] == "UNKNOWN"], "physical": [l["rid"] for l in leases if RL._physical_hold(l)],
                "lifecycle_unknown": s.get(RL.LIFECYCLE_UNKNOWN), "campaign_authorization": auth,
                "disk_uncertain": [{"rid": l["rid"], "op_key": l["op_key"], "paths": sorted({d["path"] for d in l["demands"] if d.get("observe_growth", True)})} for l in disks if DA._state(l, now) == "UNCERTAIN"],
                "disk_active": [{"rid": l["rid"], "op_key": l["op_key"]} for l in disks if DA._state(l, now) in DA.ACTIVE]}
    return _ro(go)


# ----------------------------------------------------------------------------------------------------------------------- dependency manifest (captured at preflight, again at freeze)
def capture_manifest():
    for m in R["dependency_manifest"]["declared_modules"]: importlib.import_module("hive." + m)
    srcdir = _norm(CMP / "src" / "hive")
    files = {}
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if (name == "hive" or name.startswith("hive.")) and f and f.endswith(".py") and _norm(Path(f).parent) == srcdir: files[str(Path(f).resolve())] = "code"
    files[str(REQ_PATH)] = "config"
    deps = [{"path": p, "role": role, "sha256": _fsha(p)} for p, role in sorted(files.items())]
    return {"dependencies": deps, "manifest_sha256": MR.digest([[d["role"], d["sha256"], Path(d["path"]).name] for d in deps]), "count": len(deps)}


def evaluator_spec(identity, manifest):
    return {"identity": identity, "version": EVAL_VERSION, "sha256": _fsha(HERE), "path": str(HERE), "dependencies": copy.deepcopy(manifest["dependencies"])}


def identity_problems(identity):
    if not isinstance(identity, str) or not identity.strip(): return ["evaluator identity (root-assigned) is required"]
    authors = {*(a.casefold() for a in CAND_AUTHOR.values()), COMPARISON_AUTHOR.casefold()}
    return ["evaluator identity must differ from every candidate/comparison author"] if identity.strip().casefold() in authors else []


# ----------------------------------------------------------------------------------------------------------------------- config / approval proposal (append only)
def expected_slot(base, runtime_sha, root):
    return {"store": (Path(root).resolve() / "out" / "selection-store").as_posix(), "base_ref": "artifacts/" + _sha(_json(base).encode("utf-8")) + ".json", "runtime_sha256": runtime_sha,
            "requirement": dict(REQUIREMENT)}


def backend_entry(base, slot, snapshot=AR.SNAPSHOT):
    w = base["weights"][0]
    return {"id": AR.DISPATCH_LABEL, "endpoint": f"http://127.0.0.1:{PORT}/v1", "file": str(Path(snapshot) / w["name"]).replace("\\", "/"), "bytes": w["bytes"], "sha256": base["base_sha256"],
            "context": 4096, "approval_path": APPROVAL_REL, "approval_sha256": None, "adapter_slot": slot, "adapter_scope": "plumbing_fixture",
            "note": "P09 controlled plumbing fixture only: temporary CPU PEFT process (adapter_runtime), fixed loopback port, local $0. Not a specialist, not a default, not a production backend."}


def approval_doc(entry, approver, approved_at):
    pol = W.load_policy()
    return {"schema": pol["approval_schema"], "status": "active", "approver": approver, "approved_at": approved_at, "protocol_path": pol["protocol_path"], "protocol_blob_sha256": W.protocol_sha(),
            "protocol_commit": pol["protocol_commit"], "model_id": entry["id"], "model_file_sha256": entry["sha256"], "endpoint": entry["endpoint"], "caps": pol["approval_caps"],
            "adapter_slot": entry["adapter_slot"], "adapter_scope": entry["adapter_scope"],
            "statement": "Controlled P09 plumbing fixture (requirements sha256 " + R_SHA + "): one CPU PEFT adapter served on loopback port " + str(PORT) + " for the gated evaluation of a frozen fixture comparison. "
                         "Local files only, $0 additional spend, no publication, no specialist claim, no production activation.",
            "authority_source": "root coordinator assignment of the P09 gated wrapper; applied only after independent review"}


def _dump(obj): return json.dumps(obj, indent=1).replace("\n", "\r\n") + "\r\n"


def _approval_bytes(doc): return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def build_proposal(old_text, base, runtime_sha, root, approver, approved_at):
    """-> exact new config text + approval bytes (+ digests). Raises Refused unless the old config round-trips byte-exactly and ONLY additions are made."""
    problems, old = [], json.loads(old_text)
    if _dump(old) != old_text: problems.append("the old config does not round-trip byte-exactly (CRLF, indent 1): an append-only rewrite cannot be proven")
    if AR.DISPATCH_LABEL in [e["id"] for e in old["backends"]["list"]] or AR.DISPATCH_LABEL in old["pricing"]: problems.append("the PEFT backend is already in the config")
    if problems: raise Refused(problems)
    slot = expected_slot(base, runtime_sha, root)
    entry = backend_entry(base, slot)
    doc = approval_doc(entry, approver, approved_at)
    raw = _approval_bytes(doc)
    entry["approval_sha256"] = _sha(raw)
    new = copy.deepcopy(old)
    new["backends"]["list"].append(entry)
    new["pricing"][AR.DISPATCH_LABEL] = {"fresh_input": 0.0, "cached_read": 0.0, "cache_write": 0.0, "output": 0.0}
    text = _dump(new)
    ok, why = append_only(old, json.loads(text))
    if not ok: raise Refused([why])
    return {"old_config_sha256": _sha(old_text.encode("utf-8")), "new_config_text": text, "new_config_sha256": _sha(text.encode("utf-8")), "approval_path": APPROVAL_REL, "approval_bytes": raw,
            "approval_sha256": entry["approval_sha256"], "backend_entry": entry, "slot": slot, "default_backend": new["backends"]["default"]}


def append_only(old, new):
    """True only when `new` equals `old` plus exactly one appended backend entry and one new pricing key (the default incumbent and every old record unchanged)."""
    n = copy.deepcopy(new)
    added = n["backends"]["list"][len(old["backends"]["list"]):]
    n["backends"]["list"] = n["backends"]["list"][:len(old["backends"]["list"])]
    p = n["pricing"].pop(AR.DISPATCH_LABEL, None)
    if len(added) != 1 or added[0]["id"] != AR.DISPATCH_LABEL or p is None or any(v != 0.0 for v in p.values()): return False, "not exactly one backend entry plus one zero price"
    if n != old: return False, "an old record or the default changed"
    return True, None


def apply_proposal(proposal, expect_config_sha):
    """Once, after review: create the approval file (never overwritten), keep the exact old config bytes in a create-only backup, replace the config atomically."""
    ok, hold = check_hold()
    if not ok: raise Refused(["root hold is not RESERVED with the live token: " + json.dumps(hold)])
    cur = CFG_PATH.read_bytes()
    problems = []
    if _sha(cur) != expect_config_sha or expect_config_sha != proposal["old_config_sha256"]: problems.append("the config on disk is not the reviewed one (expected sha256 differs)")
    ap = CMP / proposal["approval_path"]
    if ap.exists(): problems.append("approval file already exists: never overwritten")
    if CFG_BACKUP.exists(): problems.append("config backup already exists: never overwritten")
    if problems: raise Refused(problems)
    ap.parent.mkdir(parents=True, exist_ok=True)
    with open(ap, "xb") as f: f.write(proposal["approval_bytes"]); f.flush(); os.fsync(f.fileno())
    with open(CFG_BACKUP, "xb") as f: f.write(cur); f.flush(); os.fsync(f.fileno())
    tmp = CFG_PATH.with_name(CFG_PATH.name + ".p09tmp")
    with open(tmp, "xb") as f: f.write(proposal["new_config_text"].encode("utf-8")); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, CFG_PATH)
    after = CFG_PATH.read_bytes()
    ok2, why = append_only(json.loads(cur.decode("utf-8")), json.loads(after.decode("utf-8")))
    return {"applied": _sha(after) == proposal["new_config_sha256"] and ok2, "why": why, "config_sha256": _sha(after), "backup": str(CFG_BACKUP), "approval": str(ap)}


# ----------------------------------------------------------------------------------------------------------------------- preflight
def real_probes():
    return {"head": git_head, "hold": check_hold, "gate": RL.gate_state, "holds": canonical_holds, "listeners": AR._netstat_listeners, "runtime_identity": AR.run_identity,
            "base_identity": lambda: MR.base_identity(AR.SNAPSHOT, AR.MODEL_ID, AR.TEMPLATE_KWARGS), "attempts": M.campaign_attempts, "checkpoint": canonical_checkpoint,
            "manifest": capture_manifest, "approval_problems": M.approval_problems, "ledger_dir": lambda: M.campaign_limits()["_path"].parent}


def preflight(root, evaluator_identity, probes=None):
    """Read-only. -> {ok, problems, facts}. Refuses on a missing pin, gate, approval, live hold or a foreign listener on the fixed port."""
    pr = {**real_probes(), **(probes or {})}
    problems, facts = list(identity_problems(evaluator_identity)), {"requirements_sha256": R_SHA, "wrapper_sha256": _fsha(HERE)}
    def need(cond, msg):
        if not cond: problems.append(msg)
    def safe(name, fn, default=None):
        try: return fn()
        except Exception as e: problems.append(f"{name} unreadable: {type(e).__name__}: {str(e)[:200]}"); return default
    root = Path(root).resolve()
    head = safe("git head", pr["head"]); facts["head"] = head
    need(head == R["repo"]["head"], f"HEAD {head} is not the declared {R['repo']['head']}")
    facts["pins"] = {}
    for rel, want in R["frozen_pins"].items():
        got = safe("pin " + rel, lambda rel=rel: _fsha(CMP / rel)); facts["pins"][rel] = got
        need(got == want, f"frozen pin {rel} differs: {got}")
    need(os.environ.get("HIVE_RESOURCE_FIXTURE") in (None, ""), "HIVE_RESOURCE_FIXTURE is set: fixture accounting never authorises a live call")
    hold = safe("root hold", pr["hold"], (False, {})); need(hold[0], "root hold dk-bb2e4055a3ec is not RESERVED with its live owner token: " + json.dumps(hold[1])); facts["hold"] = hold[1]
    gate = safe("gate", pr["gate"]); facts["gate"] = gate; need(gate == "active", f"canonical resource gate is {gate!r}, not 'active'")
    h = safe("canonical holds", pr["holds"], {}) or {}; facts["holds"] = h
    auth = h.get("campaign_authorization")
    need(isinstance(auth, dict) and not auth.get("invalid") and auth.get("fixture") is False, "no active non-fixture local campaign authorization (campaign attempt cap would refuse every gated request)")
    for k, label in (("live_cpu", "live CPU lease"), ("unknown", "UNKNOWN lease"), ("physical", "physical hold")):
        need(not h.get(k), f"{label} present: {h.get(k)}")
    need(not h.get("lifecycle_unknown"), f"unresolved model lifecycle {h.get('lifecycle_unknown')!r}")
    ports = safe("port listeners", lambda: pr["listeners"](PORT), None)
    facts["port_listeners"] = ports; need(ports == [], f"something is already listening on port {PORT}: {ports}")
    need(not root.exists() or not any(root.iterdir()), f"run root {root} is not fresh (absent or empty required)")
    cp = safe("canonical checkpoint", pr["checkpoint"], {}); facts["canonical_checkpoint"] = cp; need((cp or {}).get("current") is None, "canonical current_checkpoint is not None")
    need(Path(AR.SOUP_PYTHON).is_file(), f"training interpreter missing: {AR.SOUP_PYTHON}")
    base = safe("base identity", pr["base_identity"]); ri = safe("runtime identity", pr["runtime_identity"], {}) or {}
    facts["runtime_sha256"] = ri.get("sha256")
    need("error" not in ri and MR.is_sha256(ri.get("sha256")), f"runtime identity unavailable: {ri.get('error')}")
    need(ri.get("engine_sha256") == R["frozen_pins"]["src/hive/adapter_runtime.py"], "runtime identity engine hash is not the frozen adapter_runtime")
    attempts = safe("attempt ledger", pr["attempts"], {}) or {}; need(attempts.get("intact") is True, f"campaign attempt ledger not intact: {attempts.get('problem')}")
    ldir = safe("ledger dir", pr["ledger_dir"]); facts["ledger_dir"] = str(ldir)
    need(ldir is not None and _norm(ldir) == _norm(R["accounting"]["model_ledger_path"]), "campaign ledger directory is not the declared model ledger path")
    mine = [_norm(x) for x in (root / "out", root / "tmp", root / "registry", ldir or "") if str(x)]  # an UNCERTAIN disk hold elsewhere is another job's and does not block; one on MY paths does
    clash = [u["rid"] for u in h.get("disk_uncertain") or [] if any(DA._overlap(_norm(q), m) for q in u["paths"] for m in mine)]
    need(not clash, f"UNCERTAIN disk hold on this run's paths: {clash}"); facts["disk_uncertain_unrelated"] = [u["rid"] for u in h.get("disk_uncertain") or [] if u["rid"] not in clash]
    mf = safe("dependency manifest", pr["manifest"]); facts["manifest"] = {k: v for k, v in (mf or {}).items() if k != "dependencies"}
    facts["manifest_dependencies"] = (mf or {}).get("dependencies")
    if base and ri.get("sha256"):
        slot = expected_slot(base, ri["sha256"], root); facts["slot"] = slot; facts["base_id"] = base["id"]
        try: cfg = json.loads(CFG_PATH.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e: cfg = None; problems.append(f"dispatch config unreadable: {e}")
        if cfg:
            ent = next((e for e in cfg["backends"]["list"] if e["id"] == AR.DISPATCH_LABEL), None)
            need(ent is not None, f"dispatch config has no backend {AR.DISPATCH_LABEL!r} (run `prepare` and have the root apply it)")
            need(cfg["backends"]["default"] == "openai/gpt-oss-20b", "the default backend changed")
            need(cfg.get("pricing", {}).get(AR.DISPATCH_LABEL) == {"fresh_input": 0.0, "cached_read": 0.0, "cache_write": 0.0, "output": 0.0}, "the PEFT backend is not priced at exactly zero")
            if ent:
                want = backend_entry(base, slot)
                for k in ("id", "endpoint", "file", "bytes", "sha256", "context", "adapter_slot", "adapter_scope", "approval_path"): need(ent.get(k) == want[k], f"backend entry field {k} differs from the pinned expectation")
                need("adapter_binding" not in ent, "the backend carries a static adapter_binding")
                ap = CMP / str(ent.get("approval_path"))
                need(ap.is_file() and ent.get("approval_sha256") == _fsha(ap), "approval file missing or its sha256 is not the one bound in the config")
                if ap.is_file():
                    bad = safe("approval check", lambda: pr["approval_problems"](ap, M.apply_backend(W.load_policy(), AR.DISPATCH_LABEL, cfg)), ["unreadable"])
                    need(not bad, f"approval refused: {bad}")
    return {"ok": not problems, "problems": problems, "facts": facts}


# ----------------------------------------------------------------------------------------------------------------------- gated callback
def _slot(label, case_id, messages):
    return {"kind": "p09_gated_output_slot", "note": "predeclared output identity (the evaluated response cannot exist before the frozen comparison id); the actual response is bound by receipt and result artifact",
            "candidate_label": label, "case_id": case_id, "messages_sha256": MR.digest(messages), "requirements_sha256": R_SHA}


def _public_input(name, messages): return {"kind": "public_task_input", "name": name, "messages": messages, "claim": "controlled plumbing fixture input; no oracle, no hidden answer"}


class Gated:
    """One execution of the gated stage. Every collaborator is injectable so the ordering/refusal workflow is testable without a native engine."""

    def __init__(self, ctx, op, base, adapter, ready, root, report):
        self.c, self.op, self.base, self.adapter, self.ready, self.root, self.report = ctx, op, base, adapter, ready, Path(root), report
        self.out = self.root / "out"; self.steps, self.n, self.frozen_at = [], 0, None
        self.rt = ready["identity"]["runtime_sha256"]
        self.bind = {"base": AR.make_binding(base, None, self.rt), "adapter": AR.make_binding(base, adapter, self.rt)}

    def log(self, rec):
        with open(self.out / "gated-steps.jsonl", "ab") as f: f.write((json.dumps(rec, sort_keys=True, default=str) + "\n").encode("utf-8")); f.flush(); os.fsync(f.fileno())

    # -- one fresh, sequential, prechecked request ------------------------------------------------------------------------------------
    def request(self, name, messages, expect_binding, evaluation=None):
        self.n += 1
        ensure(self.frozen_at is not None, "a gated request before the comparison was frozen")
        model = self.c["factory"](self.out / "gated" / f"{self.n:02d}-{name}", evaluation)  # a NEW Model immediately before its call: physical re-hash happens here
        body = self.c["precheck"](model, messages, self.op, self.base)
        ensure(body.get("hive_binding") == expect_binding, f"{name}: Model resolved {body.get('hive_binding')} not the expected exact binding")
        want_eval = None if evaluation is None else {"comparison": evaluation["comparison"], "candidate": evaluation["candidate"], "frozen_ref": self.frozen_ref, "evidence_class": "controlled_fixture"}
        ensure(body.get("hive_evaluation") == want_eval, f"{name}: request body carries hive_evaluation {body.get('hive_evaluation')}, expected {want_eval}")
        listener = self.c["listener"](name)  # AR.owned_listener immediately before the request, with the recorded serve child identity and ready pid
        ensure(listener.get("ok") is True, f"{name}: listener ownership not proven: {listener.get('reason')}")
        t0, started = time.monotonic(), time.time()
        res = model.call(KIND, messages, SEED)
        wall = round(time.monotonic() - t0, 3)
        rows = model.ledger()
        ensure(len(rows) == 1 and rows[0].get("status") == "ok", f"{name}: expected exactly one ok model_calls row, got {[r.get('status') for r in rows]}")
        row = rows[0]
        ensure(res["status"] == "ok" and res.get("adapter_binding_verified") is True, f"{name}: request not ok or binding not verified")
        echoed = json.loads(row["response_text"]).get("hive_binding")
        ensure(echoed == expect_binding, f"{name}: server echoed a different binding")
        ensure(res.get("hive_evaluation") == want_eval and row.get("hive_evaluation") == want_eval, f"{name}: result/ledger hive_evaluation is not exactly the frozen identity (the server never echoes it)")
        e = res["hive_engine"]; adapter_id = expect_binding["adapter_id"] or "base"
        ensure(e.get("adapter_state_before") == "base" and e.get("adapter_state_during") == adapter_id and e.get("adapter_state_after") == "base", f"{name}: engine states {e} (want base/{adapter_id}/base)")
        cache = res.get("hive_cache") or {}
        ensure(cache.get("reuse") is False and cache.get("prefill") == "fresh" and cache.get("cached_tokens") is None and res["cache_count_available"] is False, f"{name}: a cache claim appeared: {cache}")
        u = res.get("usage") or {}
        rec = {"step": self.n, "name": name, "evaluation": evaluation, "started_at": started, "wall_s": wall, "messages_sha256": MR.digest(messages), "content": res["content"], "status": "ok",
               "request_sha256": row["request_sha256"], "response_sha256": row["response_sha256"], "binding": echoed, "hive_evaluation": res.get("hive_evaluation"), "hive_engine": e, "hive_cache": cache,
               "usage": u, "usage_known": all(isinstance(u.get(k), int) and not isinstance(u.get(k), bool) for k in ("prompt_tokens", "completion_tokens")),
               "cache_count_available": res["cache_count_available"], "provider_request_id": res.get("provider_request_id"), "response_model": res.get("response_model"), "listener": {"ok": True, "pid_chain": listener.get("listeners")}}
        ensure(started >= self.frozen_at, f"{name}: request started before the freeze")
        self.log(rec); self.steps.append(rec)
        return rec

    # -- criteria (frozen in the requirements file) ----------------------------------------------------------------------------------
    def grade_marker(self, rec, expect_binding):
        target = AR.FIXTURE["target"]
        c = {"content_exact": rec["content"] == target, "content_stripped_equal_diagnostic": rec["content"].strip() == target, "binding_exact": rec["binding"] == expect_binding,
             "states": [rec["hive_engine"].get(k) for k in ("adapter_state_before", "adapter_state_during", "adapter_state_after")] == ["base", expect_binding["adapter_id"] or "base", "base"],
             "evaluation_identity": rec["hive_evaluation"] is not None}
        return ("PASS" if c["content_exact"] and c["binding_exact"] and c["states"] and c["evaluation_identity"] else "FAIL"), c

    def grade_restoration(self, rec, t0):
        c = {"content_equals_initial_base": rec["content"] == t0["content"], "binding_exact_base": rec["binding"] == self.bind["base"],
             "states": [rec["hive_engine"].get(k) for k in ("adapter_state_before", "adapter_state_during", "adapter_state_after")] == ["base", "base", "base"], "no_evaluation_identity": rec["hive_evaluation"] is None}
        return ("PASS" if all(c.values()) else "FAIL"), c

    # -- comparison -----------------------------------------------------------------------------------------------------------------
    def build_comparison(self, s):
        c = self.c
        snap = self.report["paths"]["snapshot"]
        qual = {"status": QUALIFICATION_PENDING, "requirements_sha256": R_SHA}
        recs = {"base": AL.candidate_record(self.base, None, self.bind["base"], qual, base_path=snap),
                "adapter": AL.candidate_record(self.base, self.adapter, self.bind["adapter"], qual, base_path=snap, adapter_path=self.report["paths"]["adapter_dir"])}
        self.msgs = {"marker": AR.FIXTURE["messages"], "retention": AR.RETENTION}
        pub = {k: s.put_artifact(_public_input(k, m)) for k, m in self.msgs.items()}
        self.slots = {(lab, case): s.put_artifact(_slot(lab, case, self.msgs["marker" if case == "marker-whole-result" else "retention"]))
                      for lab in ("base", "adapter") for case in ("marker-whole-result", "base-restoration")}
        self.cand = {}
        for lab in ("base", "adapter"):
            self.cand[lab] = SP.register_candidate(s, kind="model_adapter", requirement=REQUIREMENT, candidate_ref=s.put_artifact(recs[lab]),
                                                   output_refs=[self.slots[(lab, "marker-whole-result")], self.slots[(lab, "base-restoration")]], method_lineage=["p09-gated:" + lab],
                                                   source_refs=sorted(pub.values()), applicability={"preconditions": ["controlled fixture", "CPU PEFT process under an owned lease"]},
                                                   predictions=[{"claim": "controlled fixture only: " + ("reply is not the marker (baseline)" if lab == "base" else "reply is exactly the marker; base restored after the request")}],
                                                   author=CAND_AUTHOR[lab])
        cases = [{"case_id": "marker-whole-result", "group": "g-marker", "split": "evaluation", "refs": [pub["marker"]]},
                 {"case_id": "base-restoration", "group": "g-restoration", "split": "retention", "refs": [pub["retention"], pub["marker"]]}]
        now = c["manifest_now"]()  # a SUPERSET of the preflight manifest: AR loads more hive modules lazily while it runs. Every preflight pin must be unchanged; the frozen pins are the full set loaded NOW
        old, cur = ({d["path"]: d["sha256"] for d in m["dependencies"]} for m in (c["manifest"], now))
        ensure(all(cur.get(path) == sha for path, sha in old.items()), "a dependency pinned at preflight changed or disappeared before the freeze")
        self.ev = evaluator_spec(c["evaluator_identity"], now)
        cid = SP.freeze(s, requirement=REQUIREMENT, candidates=[self.cand["base"], self.cand["adapter"]], incumbent=self.cand["base"], evaluator=self.ev, cases=cases,
                        operating_conditions={"port": PORT, "cpu": True, "requirements_sha256": R_SHA, "wrapper_sha256": self.ev["sha256"], "sequence": "initial-base,incumbent-marker,incumbent-retention,adapter-marker,adapter-retention"},
                        retention={"holder": c["evaluator_identity"], "case_ids": ["base-restoration"]}, output_type="code", author=COMPARISON_AUTHOR, evidence_class="controlled_fixture",
                        retention_mode="same_source_mechanism", exposed_inputs=sorted(pub.values()), min_groups=1)
        self.cid = cid
        spec, self.frozen_ref = SP.frozen(s, cid)
        self.spec_ev = spec["evaluator"]
        ensure(bool(self.spec_ev.get("manifest_sha256")), "the frozen evaluator carries no dependency manifest")
        self.frozen_at = time.time()
        _write_json(self.out / "gated-frozen.json", {"schema": "hive-p09-gated-frozen-v1", "frozen_at": self.frozen_at, "comparison": cid, "frozen_ref": self.frozen_ref, "candidates": self.cand,
                                                    "slots": {f"{a}/{b}": r for (a, b), r in self.slots.items()}, "requirements_sha256": R_SHA, "wrapper_sha256": self.ev["sha256"],
                                                    "evaluator": {k: self.spec_ev.get(k) for k in ("identity", "version", "sha256", "manifest_sha256")}, "state_before_any_gated_request": "ADMITTED"})

    def ingest(self, s, lab, case, rec, verdict, criteria):
        slot_ref, dig = self.slots[(lab, case)], lambda r: r[len("artifacts/"):-len(".json")]
        result_ref = s.put_artifact({"kind": "p09_gated_result", **{k: rec[k] for k in ("step", "name", "content", "request_sha256", "response_sha256", "binding", "hive_evaluation", "hive_engine", "hive_cache", "usage", "usage_known")}})
        receipt = s.put_artifact({"kind": "external_checker_receipt", "evaluator_sha256": self.spec_ev["sha256"], "evaluator_manifest_sha256": self.spec_ev["manifest_sha256"], "comparison": self.cid,
                                  "candidate": self.cand[lab], "case_id": case, "verdict": verdict, "output_sha256": dig(slot_ref), "actual_output_ref": result_ref, "actual_output_sha256": dig(result_ref),
                                  "request_sha256": rec["request_sha256"], "response_sha256": rec["response_sha256"], "criteria": criteria,
                                  "role_trust": "evaluator role runs in the same process as the wrapper (controlled fixture, not independent)"})
        check = SP.make_check(s, comparison=self.cid, candidate=self.cand[lab], case_id=case, output_ref=slot_ref, evaluator_sha256=self.spec_ev["sha256"], checker=self.c["evaluator_identity"],
                              independence_key="p09-gated-eval", scope="whole_result", output_type="code", verdict=verdict, receipt_refs=[receipt], note=json.dumps(criteria, sort_keys=True))
        return SP.ingest(s, self.cid, {"comparison": self.cid, "frozen_ref": self.frozen_ref, "candidate": self.cand[lab], "case_id": case, "attempt": 1,
                                       "evaluator": {k: self.spec_ev[k] for k in ("identity", "version", "sha256")}, "status": "COMPLETED", "output_ref": slot_ref, "check_refs": [check],
                                       "effort": {"calls": 1, "wall_s": rec["wall_s"]}, "detail": {"result_ref": result_ref, "receipt_ref": receipt}})

    # -- the stage --------------------------------------------------------------------------------------------------------------------
    def run(self):
        c, root_store = self.c, self.out / "selection-store"
        ensure(self.rt == c["slot"]["runtime_sha256"], "served runtime_sha256 is not the one pinned in the approved slot")
        before = c["canonical_checkpoint"]()
        ensure(before["current"] is None, "canonical current_checkpoint is not None before the gated stage")
        s = Store(root_store)
        try:
            Checkpoints(s).mark_fixture("p09-gated-fixture-run003")
            ensure(Path(c["slot"]["store"]).resolve() == root_store.resolve(), "the approved slot store is not this run's selection store")
            ensure(s.put_artifact(self.base) == c["slot"]["base_ref"], "the base record artifact differs from the approved slot base_ref")
            self.build_comparison(s)
            t0 = self.request("initial-base", self.msgs["retention"], self.bind["base"])
            outcomes, ev = {}, lambda lab: {"comparison": self.cid, "candidate": self.cand[lab]}
            for lab in ("base", "adapter"):
                m = self.request(lab + "-marker", self.msgs["marker"], self.bind[lab], ev(lab))
                v, crit = self.grade_marker(m, self.bind[lab]); self.ingest(s, lab, "marker-whole-result", m, v, crit); outcomes[(lab, "marker")] = v
                r = self.request(lab + "-retention", self.msgs["retention"], self.bind["base"])
                v, crit = self.grade_restoration(r, t0); self.ingest(s, lab, "base-restoration", r, v, crit); outcomes[(lab, "retention")] = v
            ensure(s.get("current_checkpoint") is None and SP.active(s) is None, "a checkpoint appeared during evaluation")
            d = SP.decide(s, self.cid)
            result = {"comparison": self.cid, "frozen_ref": self.frozen_ref, "candidates": self.cand, "decision": d["decision"], "winner": d["winner"], "reasons": d["reasons"],
                      "decision_ref": d["decision_ref"], "case_verdicts": {f"{a}/{b}": v for (a, b), v in outcomes.items()}, "verdict_table": d["verdicts"], "expected_incumbent_marker": "FAIL",
                      "lifecycle": None, "overall": "COMPARISON_NOT_SELECTED"}
            if d["decision"] == "SELECTED":
                ensure(d["winner"] == self.cand["adapter"], "SELECTED but the winner is not the adapter candidate")
                result["lifecycle"] = self.lifecycle(s, t0)
                result["overall"] = "SELECTED_ACTIVATED_REVERTED"
            else:
                ensure(s.get("current_checkpoint") is None and SP.active(s) is None, "a not-selected comparison left a checkpoint")
            after = c["canonical_checkpoint"]()
            ensure(after == before and after["current"] is None, f"canonical checkpoint changed: {before} -> {after}")
            result.update(steps=self.steps, canonical_checkpoint={"before": before, "after": after}, store=str(root_store), requests=len(self.steps), checkpoint_in_selection_store=s.get("current_checkpoint"))
            return result
        finally: s.close()

    def lifecycle(self, s, t0):
        act = SP.activate(s, self.cid, fixture=True)
        cur, inc = act["checkpoint"], act["incumbent_checkpoint"]
        ensure(act["promoted"] is True and s.get("current_checkpoint") == cur and inc and inc != cur, "fixture activation did not make the adapter checkpoint current over the bootstrapped incumbent")
        ensure(SP.active(s)["active"] == self.cand["adapter"], "the active selection is not the adapter")
        ordinary = self.request("after-activation-ordinary", self.msgs["marker"], self.bind["adapter"])
        ensure(ordinary["content"] == AR.FIXTURE["target"], "an ordinary request after activation did not match the marker")
        def refused(target, expected, needle):
            try: SP.revert(s, target, expected)
            except ValueError as e: ensure(needle in str(e), f"revert refused for the wrong reason: {e}"); ensure(s.get("current_checkpoint") == cur, "a refused revert changed the current checkpoint"); return str(e)
            raise GatedFailure(f"a {needle} revert was accepted")
        stale = refused(cur, inc, "stale revert")  # the caller believes the incumbent is current: it is not
        incompatible = refused(cur, cur, "incompatible revert")  # the target is not the active policy's predecessor
        rev = SP.revert(s, inc, cur)
        ensure(s.get("current_checkpoint") == inc and rev["active"] == self.cand["base"], "revert did not restore the actual compatible incumbent")
        back = self.request("after-revert-ordinary", self.msgs["retention"], self.bind["base"])
        ensure(back["content"] == t0["content"], "an ordinary base request after revert does not match the initial base text")
        return {"activation": act, "stale_revert_refused": stale, "incompatible_revert_refused": incompatible, "reverted": rev, "after_activation_content": ordinary["content"], "after_revert_content": back["content"]}


# ----------------------------------------------------------------------------------------------------------------------- real collaborators
def make_precheck():
    def precheck(model, messages, op, base):
        ensure(RL.gate_state() == "active" and os.environ.get("HIVE_RESOURCE_FIXTURE") in (None, ""), "canonical gate is not active")
        LP.check(RL.canonical_root(), "local_inference", demand={"device": "cpu", "ram_mib": 0, "cpu_threads": 0})
        parent, now, me = op.lease["rid"], time.time(), (os.getpid(), _start_token(os.getpid()))
        def go(s):
            l = s.get(RL.LIVE.LEASE + parent)
            others = [x["rid"] for x in RL._live_leases(s, RL.LIVE, now) if RL._device(x) == "cpu" and x["rid"] != parent]
            return l, others, s.get(RL.LIFECYCLE_UNKNOWN)
        l, others, lifecycle = _ro(go)
        ensure(l and l["state"] == "RESERVED" and l["expires_at"] > now and (l.get("pid"), l.get("token")) == me and l.get("occupancy") == "until_completion"
               and l.get("occupancy_model") == "peft:" + base["id"] and RL._device(l) == "cpu" and not l.get("in") and not l.get("out") and not l.get("occupancy_parent"),
               "the AR parent lease is not this live owner's pinned CPU service")
        ensure(not others and not lifecycle, f"another cpu lease or an unresolved lifecycle is present: {others} {lifecycle}")
        a = M._local_campaign_authorization(); ensure(bool(a) and not a["fixture"], "no active non-fixture local campaign authorization")
        ensure(M.campaign_attempts()["intact"] is True, "campaign attempt ledger is not intact")
        body = model.body(messages, SEED)  # resolves the exact binding: any refusal happens here, before a budget reservation
        est_in, out_cap = M.prompt_bound(body["messages"]), int(body.get("max_tokens") or 0)
        ensure(est_in <= RL.ROLE_IN and 0 < out_cap <= RL.ROLE_OUT, f"role caps: assembled input ~{est_in}, max_tokens {out_cap}")
        left = min(op.t0 + op.timeout_s - time.monotonic(), l["expires_at"] - now)
        ensure(CALL_TIMEOUT + 5 <= left, f"only {left:.0f}s of the parent lease remain for a {CALL_TIMEOUT}s call")
        return body
    return precheck


def make_factory(op):
    pol = W.load_policy()
    pol["sampling"] = dict(pol["sampling"], **SAMPLING)
    pol.update(transport_retries=0, call_timeout_s=CALL_TIMEOUT)
    def factory(out, evaluation):
        return M.Model(out, stub=False, pol=copy.deepcopy(pol), backend=AR.DISPATCH_LABEL, occupancy_parent=op.lease["rid"], evaluation_candidate=evaluation, timeout=CALL_TIMEOUT)
    return factory


def make_listener(op, ready):
    def listener(label):
        serve = [r for r in op.job.records() if r["role"] == "serve"]
        ensure(len(serve) == 1 and ready["port"] == PORT, "no unique recorded serve child on the fixed port")
        return dict(AR.owned_listener(ready["port"], serve[0]["pid"], serve[0]["start_token"], ready.get("pid")), label=label)
    return listener


def real_ctx(evaluator_identity, manifest, slot):
    return {"evaluator_identity": evaluator_identity, "manifest": manifest, "manifest_now": capture_manifest, "slot": slot, "canonical_checkpoint": canonical_checkpoint, "precheck": make_precheck()}


def gated_callback(ctx):
    """-> the `gated_probe` callable for AR.run_fixture. Raises on any mechanical/assertion failure; a not-selected comparison returns normally and is graded honestly."""
    def callback(*, op, base, adapter, ready, root, report):
        c = dict(ctx, factory=ctx.get("factory") or make_factory(op), listener=ctx.get("listener") or make_listener(op, ready))
        return Gated(c, op, base, adapter, ready, root, report).run()
    return callback


# ----------------------------------------------------------------------------------------------------------------------- run + post-close evidence
def joined_leases(parent):
    def go(s):
        return [{"rid": l["rid"], "state": l["state"], "outcome": l.get("outcome"), "in": l["in"], "out": l["out"], "timeout_s": l["timeout_s"], "settled_usage": l.get("settled_usage"),
                 "op_key": l["op_key"], "occupancy_parent": l.get("occupancy_parent"), "campaign_authorization_id": l.get("campaign_authorization_id"), "pid": l.get("pid")}
                for l in (s.get(RL.LIVE.LEASE + rid) for rid in s.get(RL.LIVE.IDX, [])) if l and l.get("occupancy_parent") == parent]
    return _ro(go)


def derive_grade(report, qual, joined, gated, ckpt_after):
    """Post-close grade. Every item is derived from canonical re-reads or the closed report, never from a flag the run wrote about itself."""
    adm, closing = report["admission"], report.get("closing") or {}
    lease = _ro(lambda s: s.get(RL.LIVE.LEASE + adm["lease_rid"]))
    checks = {"ar_closing_outcome_ok": closing.get("outcome") == "ok", "plumbing_complete": qual["plumbing_complete"] is True,
              "active_s_equal": bool(lease) and (lease.get("settled_usage") or {}).get("active_s") == closing.get("active_s"),
              "joined_all_settled_ok": bool(joined) and all(j["state"] == "SETTLED" and j["outcome"] == "ok" for j in joined),
              "joined_count_matches_requests": len(joined) == (gated or {}).get("requests"), "canonical_checkpoint_none": ckpt_after["current"] is None,
              "decision_selected": (gated or {}).get("decision") == "SELECTED", "lifecycle_checked": bool((gated or {}).get("lifecycle"))}
    if not (checks["ar_closing_outcome_ok"] and checks["plumbing_complete"] and checks["active_s_equal"] and checks["joined_all_settled_ok"] and checks["joined_count_matches_requests"] and checks["canonical_checkpoint_none"]):
        overall = "FAILED_PLUMBING"
    elif checks["decision_selected"] and checks["lifecycle_checked"]: overall = "PASS_CONTROLLED_FIXTURE_GATED"
    else: overall = "COMPARISON_NOT_SELECTED:" + str((gated or {}).get("decision"))
    return overall, checks


def run(root, evaluator_identity, probes=None):
    pf = preflight(root, evaluator_identity, probes)
    if not pf["ok"]: raise Refused(pf["problems"])
    root, f = Path(root).resolve(), pf["facts"]
    ctx = real_ctx(evaluator_identity, {"dependencies": f["manifest_dependencies"], **f["manifest"]}, f["slot"])
    ledger_dir = M.campaign_limits()["_path"].parent
    hold = DA.reserve(None, f"p09-gated-ledger-{root.name}-{uuid.uuid4().hex[:10]}", [{"path": str(ledger_dir), "bytes": R["accounting"].get("ledger_hold_mib", 8) * MIB, "kind": "output"}])
    if hold.get("reused"): raise Refused(["the model-ledger disk reservation already existed: never joined"])
    report, err, outcome = None, None, "error"
    try:
        report = AR.run_fixture(root, store_root=None, port=PORT, gated_probe=gated_callback(ctx))
        outcome = "ok"
    except BaseException as e: err = e
    finally: DA.release(None, hold["rid"], outcome)  # the last ledger writer (the in-process callback) has ended
    if report is None and isinstance(err, (AR.Refused, RL.Refused)) and not (root / "out" / "report.json").exists(): raise err  # refused before any native work: nothing to record, a retry stays possible
    return finish(root, evaluator_identity, pf, report, err, hold)


def finish(root, evaluator_identity, pf, report, err, hold):
    """After the AR release: read everything back canonically and write create-only evidence under the root hold."""
    ok, hold_state = check_hold()
    if not ok: raise Refused(["root hold no longer RESERVED with its token: refusing to write post-run evidence: " + json.dumps(hold_state)])
    path = root / "out" / "report.json"
    if report is None and path.is_file(): report = json.loads(path.read_text(encoding="utf-8"))
    ckpt_after = canonical_checkpoint()
    gated = ((report or {}).get("stages", {}).get("gated") or {}).get("result")
    parent = ((report or {}).get("admission") or {}).get("lease_rid")
    joined = joined_leases(parent) if parent else []
    ledger_hold = _ro(lambda s: s.get(DA.REC + hold["rid"]))
    qual = AL.qualify_plumbing(report) if report and report.get("closing") else {"plumbing_complete": False, "failures": {"report": "no closed report"}}
    overall, checks = derive_grade(report, qual, joined, gated, ckpt_after) if report and report.get("closing") else ("FAILED_NO_CLOSED_REPORT", {})
    calls = [json.loads(l) for p in sorted((root / "out" / "gated").glob("*/model_calls.jsonl")) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    ev = {"schema": "hive-p09-gated-run-evidence-v1", "requirements_sha256": R_SHA, "wrapper_sha256": _fsha(HERE), "overall": overall, "checks": checks, "error": None if err is None else f"{type(err).__name__}: {err}",
          "preflight_facts": {k: v for k, v in pf["facts"].items() if k != "manifest_dependencies"}, "dependency_manifest": pf["facts"].get("manifest_dependencies"), "report_path": str(path),
          "closing": (report or {}).get("closing"), "admission": (report or {}).get("admission"), "failure": (report or {}).get("failure"), "gated": gated, "joined_leases": joined,
          "canonical_checkpoint_after": ckpt_after, "ledger_hold": {"rid": hold["rid"], "state": (ledger_hold or {}).get("state"), "outcome": (ledger_hold or {}).get("outcome")},
          "model_calls": {"rows": len(calls), "request_sha256": [c["request_sha256"] for c in calls], "usage_known": sum(1 for c in calls if c.get("usage")), "usage_unknown": sum(1 for c in calls if not c.get("usage"))},
          "root_hold_after": hold_state, "native_subagent_usage": "unknown", "additional_spend_usd": 0, "claims": R["non_claims"],
          "trust_limit": R["comparison"]["evaluator"]["trust_limit"]}
    _write_json(EVIDENCE, ev, create_only=True)
    _write_json(QUALIFICATION, {"schema": "hive-p09-gated-run-qualification-v1", "overall": overall, "checks": checks, "plumbing": qual, "requirements_sha256": R_SHA, "useful_specialist_claim": False,
                                "specialist_stages": "OPEN"}, create_only=True)
    if err is not None and not isinstance(err, Exception): raise err
    return {"overall": overall, "evidence": str(EVIDENCE), "qualification": str(QUALIFICATION), "error": ev["error"]}


# ----------------------------------------------------------------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(prog="p09-adapter-gated-run"); sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("preflight", "prepare", "run"):
        p = sub.add_parser(n); p.add_argument("--root", default=R["run"]["root"])
        if n != "prepare": p.add_argument("--evaluator-identity", default=None)
    sub.choices["prepare"].add_argument("--approver", required=True); sub.choices["prepare"].add_argument("--approved-at", required=True)
    sub.choices["prepare"].add_argument("--apply", action="store_true"); sub.choices["prepare"].add_argument("--expect-config-sha", default=None)
    sub.choices["run"].add_argument("--expect-wrapper-sha256", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "preflight":
            pf = preflight(a.root, a.evaluator_identity); print(json.dumps(pf, indent=1, default=str)); return 0 if pf["ok"] else 3
        if a.cmd == "prepare":
            base, ri = MR.base_identity(AR.SNAPSHOT, AR.MODEL_ID, AR.TEMPLATE_KWARGS), AR.run_identity()
            if "error" in ri: raise Refused(["runtime identity unavailable: " + ri["error"]])
            prop = build_proposal(CFG_PATH.read_bytes().decode("utf-8"), base, ri["sha256"], a.root, a.approver, a.approved_at)
            summary = {k: v for k, v in prop.items() if k not in ("new_config_text", "approval_bytes")}
            summary["approval_text"] = prop["approval_bytes"].decode("utf-8"); summary["config_diff_note"] = "exactly one appended backends.list entry and one pricing key; every old byte otherwise identical"
            if a.apply:
                if not a.expect_config_sha: raise Refused(["--apply needs --expect-config-sha (the reviewed old config sha256)"])
                summary["applied"] = apply_proposal(prop, a.expect_config_sha)
            print(json.dumps(summary, indent=1, default=str)); return 0
        if _fsha(HERE) != a.expect_wrapper_sha256: raise Refused(["wrapper sha256 differs from the reviewed one"])
        out = run(a.root, a.evaluator_identity); print(json.dumps(out, indent=1, default=str)); return 0 if out["overall"] == "PASS_CONTROLLED_FIXTURE_GATED" else 1
    except Refused as e:
        print(json.dumps({"status": "REFUSED", "problems": e.problems}, indent=1)); return 3
    except (AR.Refused, RL.Refused) as e:
        print(json.dumps({"status": "REFUSED", "reason": str(e), "wake": getattr(e, "wake", None)}, indent=1, default=str)); return 3


if __name__ == "__main__":
    sys.exit(main())
