"""Executable learning (B3/B5): a verified source-work episode becomes a versioned, *generalised* skill; a failure/decline/partial episode becomes a bounded improvement job.

Everything lives in the existing Store: kv for indexes/records, content-addressed artifacts for immutable skill versions and episodes, the one persistent job queue
(typed `skill_improvement` side-jobs, claimed by id only) for improvement work. No new database. A skill never replays a saved patch: its entrypoint dispatches
the source workflow (`source_workflow.submit` + `run_job`) with a contract built from the CURRENT parameters plus the skill's retained check specs and limits.

API: capture_episode, retrieve_skills(limit<=3), execute_skill, record_failure, run_improvement, verify_candidate, promote_candidate.

Evidence rules (B2): a skill learns/promotes only from an episode the Store itself can vouch for (`grounded_episode`: the source job record, its passed checks and behaviour, its
immutable delivery evidence, and any visual gate the contract demands), never from a caller-supplied dict. Every record carries `data_kind` = real | fixture | stub | synthetic |
bootstrap so demonstration data can never be reported as campaign work. All live model inference goes through `local_call` -> m2_model.source_call (gateway + lease + accounting)."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .operator_runtime import _txn
from .storage import Store, _json

SCHEMA = 1
EXECUTOR_MODULE = "hive.source_workflow"  # tests point it at any importable module when they inject a dispatcher
MAX_CANDIDATES, MAX_PREREQS, MAX_DELTA_OPS = 3, 3, 4
K_REC, K_INV, K_IMP, K_EPI, K_GAP, K_SHADOW = "skill/rec/", "skill/inv/", "skill/imp/", "skill/episode/", "skill/gap/", "skill/shadow/"
INFRA = {"TIMEOUT", "PREPARATION", "CHECKER", "TOOL", "MODEL"}  # the run did not test the skill: never evidence about applicability, never a skill defect
SKILL_FAULT = {"CHECK_FAILED", "WRONG_OUTPUT", "PARTIAL", "DECLINED"}
OUTCOMES = {"VERIFIED", "FAILED", "DECLINED", "PARTIAL"}
SOURCE_FAILURE_STATES = {"BLOCKED", "PREPARATION_REPAIRABLE", "NEEDS_RECONCILIATION"}  # source_workflow job states that arrive as an episode outcome
STOP = set("a an the of to for and or in on with by from into is are be this that it as at we you your please make add fix update use using new".split())
LOCAL_MODEL = "openai/gpt-oss-20b"
ROLE_LIMITS = {"curator": (3072, 1024), "training_planner": (2048, 1024), "executor": (4096, 2048)}  # (input tokens, output tokens): the assembled messages are counted, never cut after counting
DATA_KINDS = ("real", "fixture", "stub", "synthetic", "bootstrap")
K_CALL, K_JOBKIND, FIXTURE_MARKER = "skill/call/", "skill/jobkind/", "skill/fixture/marker"
SRC_JOB, SRC_EPI = "source/job/", "source/episode/"
LOCAL_STUB_ENDPOINT = None  # demos/tests only: a loopback stub model for local_call (calls are then labelled stub and still booked on the store's own lease)
_ALLOWED_OPS = {"decline.add", "keyword.add", "keyword.remove", "extension.add", "recovery.add", "param.set", "check.add"}


class SkillRefused(ValueError):
    """A controlled refusal (bad episode, bad contract, unknown skill)."""


class ExecutorUnavailable(RuntimeError):
    """The source workflow entrypoint is missing or refused: an infrastructure failure, never evidence against the skill."""


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def _sha(x): return hashlib.sha256((x if isinstance(x, bytes) else (x if isinstance(x, str) else _json(x)).encode("utf-8"))).hexdigest()
def _words(text): return [w for w in re.findall(r"[a-z][a-z0-9_]{2,}", str(text).lower()) if w not in STOP]
def _exts(files): return sorted({Path(f).suffix.lower() for f in files if Path(f).suffix})


def artifact_ref(value):
    """The content address put_artifact WOULD return for `value` (pure: nothing is written)."""
    return "artifacts/" + hashlib.sha256(_json(value).encode("utf-8")).hexdigest() + ".json"


class ReadOnlyStore:
    """Observation-only view of an EXISTING Store (P08): sqlite `mode=ro` + query_only, never creates the root/db/tables/WAL mode, never writes an artifact.
    A cleanly closed store (no -wal/-shm) opens `immutable=1` so not even sidecar files appear; a live store (sidecars present) opens plain `mode=ro` and reads through its WAL.
    Exposes the read half of Store: get, db (SELECT only), read_artifact (digest-verified), artifact_ref (pure)."""
    def __init__(self, root):
        self.root = Path(root.root if hasattr(root, "db") else root)
        path = self.root / "hive.sqlite3"
        if not path.is_file():
            raise FileNotFoundError(f"no store database at {path}")
        live = path.with_name(path.name + "-wal").exists() or path.with_name(path.name + "-shm").exists()
        self.db = sqlite3.connect(path.resolve().as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1"), uri=True, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA query_only=ON")
        self.artifacts = self.root / "artifacts"
    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default
    def keys(self, prefix):
        return [r[0] for r in self.db.execute("SELECT key FROM kv WHERE substr(key,1,?)=? ORDER BY key", (len(prefix), prefix))]
    def read_artifact(self, ref):
        if not isinstance(ref, str) or not re.fullmatch(r"artifacts/[0-9a-f]{64}\.json", ref):
            raise ValueError("invalid artifact reference")
        path = self.root / ref
        if path.is_symlink() or self.artifacts.is_symlink():
            raise ValueError("artifact symlink refused")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != path.stem:
            raise ValueError("artifact digest mismatch")
        return json.loads(data)
    artifact_ref = staticmethod(artifact_ref)
    def close(self): self.db.close()


class _S:
    def __init__(self, root, readonly=False): self.root, self.readonly = root, readonly
    def __enter__(self): self.s = ReadOnlyStore(self.root) if self.readonly else Store(self.root); return self.s
    def __exit__(self, *_): self.s.close()


# ---------------------------------------------------------------- provenance: what kind of data is this, and can the Store vouch for it?
def mark_fixture_store(store_root, label, note=None, retroactive=False):
    """Declare a store a fixture/demonstration store: every record in it that does not carry its own data_kind is then `fixture`. Append-only: older records are never edited
    (retroactive=True records that the label was added after data already existed, so the history shows it was once unlabelled)."""
    with _S(store_root) as s:
        with _txn(s):
            cur = s.get(FIXTURE_MARKER)
            if cur:
                return cur
            rec = {"fixture": True, "label": label, "note": note, "retroactive": bool(retroactive), "marked_at": _now()}
            s.set(FIXTURE_MARKER, rec)
            return rec


def data_kind(store_root, provenance=None, job_id=None, readonly=False):
    """real | fixture | stub | synthetic | bootstrap. An explicit provenance statement wins; then a per-job label (stub-model runs); then the store's fixture marker; else real."""
    pv = provenance or {}
    if pv.get("data_kind") in DATA_KINDS:
        return pv["data_kind"]
    for flag in ("bootstrap", "synthetic", "stub", "fixture"):
        if pv.get(flag):
            return flag
    with _S(store_root, readonly) as s:
        jk = s.get(K_JOBKIND + re.split(r"[!#]", str(job_id), maxsplit=1)[0]) if job_id else None
        if jk in DATA_KINDS:
            return jk
        return "fixture" if s.get(FIXTURE_MARKER) else "real"


def _visual_required(contract):
    """The runtime lane's own predicate when it exists (source_workflow.visual_required), else: the contract's artifacts.visual names a required check."""
    try:
        from . import source_workflow as SW
        if hasattr(SW, "visual_required"):
            return bool(SW.visual_required(contract))
    except ImportError:
        pass
    v = (contract or {}).get("visual")
    if isinstance(v, dict):
        return bool(v.get("required"))
    return str(((contract or {}).get("artifacts") or {}).get("visual", "")).strip().upper().startswith("REQUIRED")


def _visual_accepted(job, store=None):
    """The runtime lane's visual gate (source_workflow): job["visual"] = {"state": "AWAITING_CHECK", ...} until an accepted result receipt sets {"state": "PASSED", "passed": true, "receipt_ref", "receipt_sha256"}.
    Source regex/compile checks never satisfy it. When a store is given the receipt must also be readable (content digest verified)."""
    v = job.get("visual") or {}
    if v.get("passed") is not True or v.get("state") not in (None, "PASSED") or not v.get("receipt_ref"):
        return False
    if store is None:
        return True
    try:
        store.read_artifact(v["receipt_ref"])
        return True
    except Exception:
        return False


def _required_contract(s, j):
    """-> (contract, None) or (None, why). The shared prerequisite of EVERY grounded label (success, failure, trainer export, outcome reader): the job's immutable contract must be present, digest-verified
    and an object. Without requirement evidence a check receipt alone cannot vouch for what was asked, so nothing is labelled (no positive, no negative)."""
    try:
        c = s.read_artifact(j.get("contract_ref"))
    except Exception as e:
        return None, f"contract unreadable: {type(e).__name__}"
    return (c, None) if isinstance(c, dict) else (None, "contract is not an object")


def grounded_episode(store_root, job_id, readonly=False):
    """Does the Store itself vouch for this job's VERIFIED episode? -> {ok, state, why, episode, episode_ref}. Requires the source job record (DELIVERED/VERIFIED), its prepare/
    behaviour/deliver steps DONE, a check step whose every check PASSED, the readable immutable delivery evidence, the stored episode, and -- when the contract demands visual
    evidence -- an accepted visual check. A caller-supplied dict or status string is never evidence.
    readonly=True (P08): the SAME grounding decision from a ReadOnlyStore; episode_ref is then the pure content address (artifact_ref) and nothing is persisted."""
    base = re.split(r"[!#]", str(job_id), maxsplit=1)[0]
    with _S(store_root, readonly) as s:
        j = s.get(SRC_JOB + base)
        if not j:
            return {"ok": False, "state": "NO_JOB", "why": f"no source job record {base}"}
        c, why = _required_contract(s, j)
        if c is None:
            return {"ok": False, "state": "NO_CONTRACT", "why": why}
        awaiting = {"ok": False, "state": "AWAITING_CHECK", "why": "the contract requires visual evidence that no accepted visual check has provided"}
        if j.get("state") == "AWAITING_CHECK" or (j.get("state") == "DELIVERED" and _visual_required(c) and not _visual_accepted(j, s)):
            return awaiting
        st = j.get("steps") or {}
        done = lambda k: (st.get(k) or {}).get("state") == "DONE"
        beh = (st.get("behavior") or {}).get("receipt") or {}
        chk = _check_receipts(st)
        good = [r for r in chk if r.get("passed") is True and r.get("checks") and all(str(x.get("status", "")).upper() in ("PASS", "PASSED", "OK") for x in r["checks"])]
        if j.get("state") != "DELIVERED" or j.get("outcome") != "VERIFIED" or not (done("prepare") and done("deliver") and done("behavior") and beh.get("passed") is True and good):
            return {"ok": False, "state": "NOT_VERIFIED", "why": f"job is {j.get('state')}/{j.get('outcome')} without every passed step"}
        accepted_id = base + "#visual" if j.get("corrections") else base
        ep = s.get(SRC_EPI + accepted_id)
        if not isinstance(ep, dict) or ep.get("outcome") != "VERIFIED" or ep.get("job_id") != accepted_id:
            return {"ok": False, "state": "NO_EPISODE", "why": "no stored VERIFIED episode for the job"}
        evid = (j.get("artifact_refs") or {}).get("evidence_ref")
        try:
            ok_ev = s.read_artifact(evid).get("job_id") == base  # read_artifact verifies the content digest
        except Exception:
            ok_ev = False
        if not ok_ev:
            return {"ok": False, "state": "NO_EVIDENCE", "why": "delivery evidence missing or does not verify"}
        return {"ok": True, "state": "GROUNDED", "episode": ep, "episode_ref": artifact_ref(ep) if readonly else s.put_artifact(ep), "evidence_ref": evid, "visual_required": _visual_required(c)}


def _check_receipts(steps):
    """Receipts of the DONE check#N steps in numeric order."""
    ks = sorted((k for k in steps if k.startswith("check#") and k[6:].isdigit()), key=lambda k: int(k[6:]))
    return [steps[k]["receipt"] for k in ks if steps[k].get("state") == "DONE" and isinstance(steps[k].get("receipt"), dict)]


_NOT_SKILL_DIAG = {"TIMEOUT", "TOOL", "CHECKER", "ENV", "SPAWN"}


def grounded_failure(store_root, job_id, readonly=False):
    """A skill-relevant failure the Store can vouch for: a project check, behaviour assertion or filed visual review actually failed. Model, timeout, tool or checker problems are not."""
    base = str(job_id).split("!")[0]
    with _S(store_root, readonly) as s:
        j = s.get(SRC_JOB + base)
        if not j:
            return {"ok": False, "why": f"no source job record {base}"}
        c, why = _required_contract(s, j)
        if c is None:  # a failure is only a skill-relevant negative against a verified requirement
            return {"ok": False, "state": "NO_CONTRACT", "why": why}
        v = j.get("visual") or {}
        if j.get("state") == "FAILED" and v.get("state") == "FAILED" and v.get("passed") is False and v.get("receipt_ref"):
            try:
                receipt = s.read_artifact(v["receipt_ref"])
            except Exception:
                receipt = {}
            if receipt.get("kind") == "visual_receipt" and receipt.get("job_id") == base and receipt.get("result") == "fail":
                return {"ok": True, "kind": "WRONG_OUTPUT", "evidence_ref": v["receipt_ref"], "diagnostic": {"kind": "VISUAL", "summary": receipt.get("note"), "checks": receipt.get("checks")}}
        st = j.get("steps") or {}
        chk = _check_receipts(st)
        if chk and chk[-1].get("passed") is False:
            d = chk[-1].get("diagnostic") or {}
            if str(d.get("kind", "")).upper() in _NOT_SKILL_DIAG:
                return {"ok": False, "why": "the check failed for a tool/timeout reason: " + str(d.get("kind"))}
            return {"ok": True, "kind": "CHECK_FAILED", "diagnostic": d}
        beh = (st.get("behavior") or {}).get("receipt") or {}
        if beh.get("passed") is False:
            return {"ok": True, "kind": "WRONG_OUTPUT", "diagnostic": {"assertions": [a.get("detail") for a in beh.get("assertions", []) if not a.get("passed")][:3]}}
        return {"ok": False, "why": "no executed check or behaviour verdict"}


# ---------------------------------------------------------------- the ONE live-inference path for learning: m2_model.source_call (gateway + lease + accounting)
def _op_state(store_root, op_key, stub=False):
    """(lease, stored call record) for an operation key. Live calls are accounted in the CANONICAL store (resource_leases routes there); a stub call is fixture accounting on this store."""
    from . import resource_leases as RL
    lease = RL.operation(store_root, op_key, fixture=True if stub else None)
    with _S(store_root) as s:
        return lease, s.get(K_CALL + op_key)


def _put_call(store_root, op_key, rec):
    with _S(store_root) as s:
        s.set(K_CALL + op_key, rec)
    return rec


def _reconcile_unfinished(store_root, op_key, lease, stub=False):
    """An earlier attempt under this operation key left a lease but no stored result. Reconcile the accounting; NEVER dispatch again under the same key."""
    from . import resource_leases as RL
    RL.reconcile(store_root, fixture=True if stub else None)
    lease, _ = _op_state(store_root, op_key, stub)
    if lease["state"] == "RESERVED":
        return {"state": "INFLIGHT", "lease": lease["rid"], "content": "", "usage": {}}
    if lease["state"] == "UNKNOWN":  # owner died or the lease expired after a possible send: the full reservation is charged, never zero
        lease = RL.settle(store_root, lease["rid"], lease["in"], lease["out"], lease["timeout_s"], "unknown")
    return _put_call(store_root, op_key, {"state": "RECONCILED_NO_RESULT", "lease": lease["rid"], "charged": lease.get("settled_usage"), "outcome": lease.get("outcome"), "content": "", "usage": {}, "at": _now()})


def local_call(store_root, op_key, messages, role="curator", timeout_s=240, stub_endpoint=None, seed=2026112901):
    """One local-model call through the central gateway. m2_model.source_call owns the lease (reserve before, settle after, conservative charge on timeout/error/missing usage); this adds
    NO second lease. Honors the role's token limits (counted on the actual assembled messages, stored, never truncated). Idempotent per op_key: a settled result is returned from the
    store, an unfinished attempt is reconciled -- never re-dispatched. -> {state: DONE|FAILED|TOO_LARGE|INFLIGHT|RECONCILED_NO_RESULT, content, usage, lease, ...}. Raises
    resource_leases.Refused when the gate says no (nothing was sent)."""
    from . import m2_model as M2
    from . import resource_leases as RL
    if role not in ROLE_LIMITS:
        raise ValueError(f"unknown model role {role!r}")
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not 0 < timeout_s <= 1800:
        raise ValueError("timeout_s must be a finite number in (0, 1800]")
    in_limit, out_limit = ROLE_LIMITS[role]
    stub_endpoint = stub_endpoint or LOCAL_STUB_ENDPOINT
    stub = bool(stub_endpoint)
    lease, call = _op_state(store_root, op_key, stub)
    if lease and call and call.get("state") in ("DONE", "FAILED", "TOO_LARGE", "RECONCILED_NO_RESULT") and lease["state"] == "SETTLED":
        return dict(call, reused=True)
    if lease:
        return _reconcile_unfinished(store_root, op_key, lease, stub)
    est_in = len(json.dumps(messages, ensure_ascii=True).encode("utf-8")) // 3 + 1 + M2.PROMPT_TOKEN_MARGIN
    with _S(store_root) as s:
        mref = s.put_artifact({"kind": "learning_model_messages", "op_key": op_key, "role": role, "messages": messages})  # the exact assembled messages, stored before they are sent
    base = {"op_key": op_key, "role": role, "limits": {"in": in_limit, "out": out_limit, "timeout_s": timeout_s}, "messages_ref": mref, "est_in": est_in, "stub": bool(stub_endpoint),
            "data_kind": "stub" if stub_endpoint else "real", "at": _now()}
    if est_in > in_limit:
        return _put_call(store_root, op_key, dict(base, state="TOO_LARGE", content="", usage={}, why=f"assembled input ~{est_in} tokens is over the {role} limit {in_limit}; not sent, not truncated"))
    root = Path(getattr(store_root, "root", store_root))
    out_dir = root / "learning" / "model" / _sha(op_key)[:16]
    try:
        r = M2.source_call(store_root, out_dir, messages, op_key, seed, in_limit, out_limit, timeout_s, stub_endpoint=stub_endpoint)
    except RL.Refused:
        raise
    except M2.PromptTooLarge as e:
        return _put_call(store_root, op_key, dict(base, state="TOO_LARGE", content="", usage={}, why=str(e)[:200]))
    except BaseException as e:
        lease, _ = _op_state(store_root, op_key, stub)
        if lease and lease["state"] != "SETTLED":  # the gateway did not finish its settlement: charge the full reservation (an uncertain send is never booked as zero)
            RL.settle(store_root, lease["rid"], lease["in"], lease["out"], lease["timeout_s"], "unknown")
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        return _put_call(store_root, op_key, dict(base, state="FAILED", error=f"{type(e).__name__}: {str(e)[:160]}", lease=lease["rid"] if lease else None, content="", usage={}))
    ok = r["status"] == "ok"
    return _put_call(store_root, op_key, dict(base, state="DONE" if ok else "FAILED", content=r["content"] if ok else "", usage=r.get("usage") or {}, status=r["status"], finish=r.get("finish"), lease=r["lease"],
                                              active_s=r["active_s"], outcome=r["outcome"], est_in=r.get("est_in", est_in)))


def _call_usage(call):
    u = call.get("usage") or {}
    return {"in": int(u.get("prompt_tokens", call.get("est_in", 0)) or 0), "out": int(u.get("completion_tokens", 0) or 0)}


# ---------------------------------------------------------------- contracts (current validated parameters)
def validate_contract(contract):
    """-> (clean, problems). Accepts the source-workflow contract (repository {path, revision}) or the flat form (repository str, source_revision). Required: objective, repository,
    allowed_files (non-empty relative paths without '..'). `clean` is flat; the source contract's own fields (regions, behavior, checks, limits) ride along for execution."""
    bad = []
    if not isinstance(contract, dict):
        return None, ["contract must be an object"]
    repo = contract.get("repository")
    rev = contract.get("source_revision")
    if isinstance(repo, dict):
        repo, rev = repo.get("path"), rev or repo.get("revision")
    obj, files = contract.get("objective"), contract.get("allowed_files")
    if not isinstance(obj, str) or not obj.strip():
        bad.append("objective must be a non-empty string")
    if not isinstance(repo, str) or not repo.strip():
        bad.append("repository must be a non-empty string (or {path, revision})")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) and f and not Path(f).is_absolute() and ".." not in Path(f).parts for f in files):
        bad.append("allowed_files must be a non-empty list of relative paths without '..'")
    for k in ("source_group",):
        if k in contract and not isinstance(contract[k], str):
            bad.append(f"{k} must be a string")
    if "checks" in contract and not isinstance(contract["checks"], list):
        bad.append("checks must be a list")
    if bad:
        return None, bad
    clean = {"objective": obj, "repository": repo, "allowed_files": list(files), "source_revision": rev}
    for k in ("source_group", "checks", "regions", "behavior", "limits", "operation_key", "campaign_id", "workdir_root", "constraints", "ignore", "artifacts", "schema",
              "base_patch", "assets", "context_files", "visual", "after_jobs"):
        if k in contract:
            clean[k] = contract[k]
    return clean, []


# ---------------------------------------------------------------- B3: capture
def _check_names(checks):
    """Names of the checks an episode carries. A dict check counts only with a name; a bare string is its own name."""
    out = []
    for c in checks or []:
        out.append(c if isinstance(c, str) else str(c.get("name") or "") if isinstance(c, dict) else str(c))
    return [x for x in out if x]


def _skill_id(family, entry): return "sk-" + _sha(_json([family, entry]))[:12]


def _family(ep):
    base = Path(str(ep["repository"]).replace("\\", "/")).name
    toks = _words(ep["objective"])[:6]
    return ep.get("task_family") or "-".join(toks) or base


def _contract_of(store_root, ep):
    """The full source contract behind an episode (provenance.contract_ref), when it is in the Store: where the project's check specs and limits live."""
    ref = (ep.get("provenance") or {}).get("contract_ref")
    if not ref:
        return {}
    try:
        with _S(store_root) as s:
            c = s.read_artifact(ref)
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def _doc_from_episode(ep, ref, contract=None, kind="real", grounded=True):
    """The generalised skill: what is retained is the PROCEDURE (how to dispatch, what to accept, when to decline), not the patch."""
    kws = sorted({w for w in _words(ep["objective"])})[:10]
    ext = _exts(ep["allowed_files"])
    entry = {"kind": "source_job", "module": "hive.source_workflow", "create": "submit", "run": "run_job", "params": ["objective", "repository", "allowed_files", "source_revision"], "builds": "source-contract-v1 from the current parameters"}
    prov = ep.get("provenance") or {}
    return {
        "schema": SCHEMA, "kind": "executable_skill", "skill_id": _skill_id(_family(ep), entry["module"] + "." + entry["run"]), "version": 1, "parent_version": None,
        "status": "ACTIVE", "task_family": _family(ep),
        "input_schema": {"required": {"objective": "str", "repository": "str", "allowed_files": "list[relative path]"}, "optional": {"source_revision": "str", "source_group": "str", "checks": "list"}},
        "output_schema": {"state": "VERIFIED|FAILED|DECLINED|PARTIAL", "episode": "object with job_id/outcome/checks/artifact_refs", "job_id": "str"},
        "applicability": {"keywords": kws, "extensions": ext, "min_keyword_overlap": 0.34},
        "declines": [{"id": "no_files", "when": "allowed_files empty"}, {"id": "extension_outside_skill", "when": "no allowed file has an extension this skill was learned on"},
                     {"id": "objective_unrelated", "when": "keyword overlap below min_keyword_overlap"}],
        "entrypoint": entry, "checks": _check_names(ep.get("checks")), "check_specs": [c for c in (contract or {}).get("checks", []) if isinstance(c, dict)],
        "limits": (contract or {}).get("limits") or {},
        "required_versions": {"python": "%d.%d" % sys.version_info[:2], "source_workflow_api": 1, "tools": prov.get("tool_versions") or {"check_executables": sorted({str(c["argv"][0]) for c in (contract or {}).get("checks", []) if isinstance(c, dict) and c.get("argv")})}, "learned_on_source_revision": ep.get("source_revision")},
        "evidence": {"episode_refs": [ref], "artifact_refs": ep.get("artifact_refs") or []},
        "worked_example": {"objective": ep["objective"], "repository": ep["repository"], "allowed_files": list(ep["allowed_files"]), "source_revision": ep.get("source_revision"),
                           "outcome": "VERIFIED", "checks_passed": len(ep["checks"]), "artifact_refs": ep.get("artifact_refs") or [], "behavior_ids": [b.get("id") for b in (contract or {}).get("behavior", []) if isinstance(b, dict)]},
        "failure_recovery": [{"failure_class": "CHECK_FAILED", "action": "decline_this_contract_and_route_to_normal_executor"},
                             {"failure_class": "PREPARATION", "action": "refresh_prerequisites_then_one_retry"},
                             {"failure_class": "TIMEOUT", "action": "route_to_normal_executor_record_resource_use"}],
        "provenance": {"episode_job_id": ep["job_id"], "campaign_id": ep.get("campaign_id"), "source_group": ep.get("source_group"), "captured_at": _now(), "episode_ref": ref, "data_kind": kind, "grounded": grounded},
        "resource_use": ep.get("resource_usage") or {}, "rollback": {"to_version": None},
    }


def _episode_problems(ep, want=None):
    if not isinstance(ep, dict):
        return ["episode must be an object"]
    need = ["job_id", "objective", "repository", "allowed_files", "outcome"]
    bad = [f"missing {k}" for k in need if not ep.get(k)]
    if ep.get("outcome") not in OUTCOMES:
        bad.append("outcome must be one of " + "/".join(sorted(OUTCOMES)))
    if want and ep.get("outcome") not in want:
        bad.append(f"outcome {ep.get('outcome')} is not {'/'.join(sorted(want))}")
    if isinstance(ep.get("allowed_files"), list) and not ep["allowed_files"]:
        bad.append("allowed_files empty")
    return bad


def _used_skill(ep):
    pv = ep.get("provenance") or {}
    return pv.get("skill_id") or pv.get("invoked_skill") or ep.get("skill_id")


def capture_episode(store_root, episode):
    """A VERIFIED, grounded episode -> a new ACTIVE skill (v1), or extra evidence for the skill it already used/matches. Refuses anything not VERIFIED with checks and provenance."""
    bad = _episode_problems(episode, {"VERIFIED"})
    if not bad and not _check_names(episode.get("checks")):
        bad.append("a VERIFIED episode must carry the grounded checks it passed")
    if not bad and any(isinstance(c, dict) and str(c.get("status", "")).upper() not in ("PASS", "PASSED", "OK") for c in episode.get("checks") or []):
        bad.append("a VERIFIED episode needs every recorded check to have passed")
    if not bad and not (episode.get("provenance") and (episode.get("artifact_refs") or episode.get("source_revision"))):
        bad.append("a VERIFIED episode must carry provenance and artifact_refs or a source_revision")
    if not bad and (episode["provenance"] or {}).get("bootstrap"):
        bad.append("a bootstrap/exposed episode is never captured as verified work")
    if bad:
        return {"state": "REFUSED", "reasons": bad}
    kind = data_kind(store_root, episode.get("provenance"), episode["job_id"])
    g = grounded_episode(store_root, episode["job_id"])
    if g["ok"]:
        episode = g["episode"]  # the Store's own immutable record is the truth, not the caller's dict
        kind = data_kind(store_root, episode.get("provenance"), episode["job_id"])
    elif not (g["state"] == "NO_JOB" and kind in ("fixture", "synthetic")):  # only explicitly non-real data may be captured without a source job record
        return {"state": "REFUSED", "reasons": [g["why"]], "grounding": g["state"]}
    with _S(store_root) as s:
        with _txn(s):
            if s.get(K_EPI + episode["job_id"]):
                return {"state": "ALREADY_CAPTURED", **s.get(K_EPI + episode["job_id"])}
            ref = s.put_artifact({"kind": "skill_episode", "data_kind": kind, "grounded": g["ok"], **{k: episode[k] for k in sorted(episode)}})
            used = _used_skill(episode)
            doc = _doc_from_episode(episode, ref, _contract_of(store_root, episode), kind, g["ok"])
            sid = used if used and s.get(K_REC + used) else doc["skill_id"]
            rec = s.get(K_REC + sid)
            if rec:
                rec["evidence"].append({"episode_ref": ref, "job_id": episode["job_id"], "source_group": episode.get("source_group"), "at": _now(), "via_skill": bool(used), "data_kind": kind, "grounded": g["ok"]})
                if used:
                    rec["stats"]["verified"] += 1
                s.set(K_REC + sid, rec)
                out = {"state": "EVIDENCE_ADDED", "skill_id": sid, "version": rec["active_version"], "episode_ref": ref}
            else:
                dref = s.put_artifact(doc)
                s.set(K_REC + sid, {"skill_id": sid, "active_version": 1, "versions": {"1": dref}, "candidates": [], "history": [{"event": "captured", "version": 1, "at": _now(), "episode_ref": ref}],
                                    "data_kind": kind, "evidence": [{"episode_ref": ref, "job_id": episode["job_id"], "source_group": episode.get("source_group"), "at": _now(), "via_skill": False, "data_kind": kind, "grounded": g["ok"]}],
                                    "stats": {"verified": 1, "failed": 0, "declined": 0}})
                out = {"state": "CAPTURED", "skill_id": sid, "version": 1, "skill_ref": dref, "episode_ref": ref}
            s.set(K_EPI + episode["job_id"], {k: out[k] for k in ("skill_id", "episode_ref")} | {"data_kind": kind, "grounded": g["ok"]})
            out.update(data_kind=kind, grounded=g["ok"])
        return out


def get_skill(store_root, skill_id, version=None, readonly=False):
    with _S(store_root, readonly) as s:
        rec = s.get(K_REC + skill_id)
        if not rec:
            raise SkillRefused("unknown skill " + skill_id)
        v = str(version or rec["active_version"])
        ref = rec["versions"].get(v) or next((c["ref"] for c in rec["candidates"] if str(c["version"]) == v), None)
        if not ref:
            raise SkillRefused(f"unknown version {v} of {skill_id}")
        return dict(s.read_artifact(ref)), rec


def list_skills(store_root):
    with _S(store_root) as s:
        return [r[0][len(K_REC):] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (K_REC + "%",)).fetchall()]


# ---------------------------------------------------------------- B3: retrieve / applicability (deterministic prior; the ranker only shadows it)
def applicability(doc, contract):
    """-> {applicable, score, features, decline}. Pure function of (skill version, validated contract)."""
    a, words, files = doc["applicability"], set(_words(contract["objective"])), contract["allowed_files"]
    kws = set(a["keywords"])
    overlap = len(words & kws) / len(kws) if kws else 0.0
    ext = _exts(files)
    ext_match = (len(set(ext) & set(a["extensions"])) / len(ext)) if ext else 0.0
    repo_match = 1.0 if Path(contract["repository"].replace("\\", "/")).name == Path(doc["worked_example"]["repository"].replace("\\", "/")).name else 0.0
    score = round(0.5 * overlap + 0.25 * ext_match + 0.25 * repo_match, 4)
    decline = None
    extra = [d for d in doc["declines"] if d.get("keywords") or d.get("extensions")]
    if not files:
        decline = "no_files"
    elif ext and not (set(ext) & set(a["extensions"])) and a["extensions"]:
        decline = "extension_outside_skill"
    elif overlap < a["min_keyword_overlap"]:
        decline = "objective_unrelated"
    else:
        for d in extra:  # declines learned from failures (B5): every named keyword/extension must be present
            if (not d.get("keywords") or set(d["keywords"]) <= words) and (not d.get("extensions") or set(d["extensions"]) <= set(ext)):
                decline = d["id"]; break
    feats = {"prior_score": score, "kw_overlap": round(overlap, 4), "ext_match": round(ext_match, 4), "repo_match": repo_match, "n_files": len(files), "n_checks": len(doc["checks"])}
    return {"applicable": decline is None, "score": score, "features": feats, "decline": decline}


def prerequisites(doc, contract):
    """At most MAX_PREREQS checks: contract valid (done by caller), tool versions, the source tree is present. -> [{name, ok, detail}]"""
    req, out = doc["required_versions"], []
    py = "%d.%d" % sys.version_info[:2]
    out.append({"name": "python_version", "ok": py == req["python"], "detail": f"have {py}, learned on {req['python']}"})
    try:
        import importlib.util
        has = importlib.util.find_spec(EXECUTOR_MODULE) is not None
    except (ImportError, ValueError):
        has = False
    out.append({"name": "source_executor_present", "ok": has, "detail": EXECUTOR_MODULE + (" importable" if has else " missing")})
    repo = Path(contract["repository"])
    if repo.is_dir():
        missing = [f for f in contract["allowed_files"] if not (repo / f).exists()]
        out.append({"name": "source_tree_present", "ok": not missing, "detail": "all allowed files exist" if not missing else "missing: " + ", ".join(missing[:3])})
    else:
        out.append({"name": "source_tree_present", "ok": True, "detail": "repository is not a local directory; the executor resolves it"})
    return out[:MAX_PREREQS]


def retrieve_skills(store_root, contract, limit=3):
    """Up to min(limit, 3) READY skills (applicable and prerequisites met), best first, as a list of dicts with skill_id/version/score/prerequisites/shadow. An empty list means
    'decline: use the normal executor'. retrieve_report has the declines and reasons."""
    return [c for c in retrieve_report(store_root, contract, limit)["candidates"] if c["ready"]]


def retrieve_report(store_root, contract, limit=3):
    """Up to min(limit, 3) skills ranked by the deterministic prior. Declined skills are listed with their reason (so the caller routes to the normal executor); the optional
    learned ranker is attached as a SHADOW score and never changes the decision."""
    clean, bad = validate_contract(contract)
    if bad:
        return {"state": "INVALID_CONTRACT", "problems": bad, "candidates": [], "route": "normal_executor"}
    limit = max(1, min(int(limit), MAX_CANDIDATES))
    rows = []
    for sid in list_skills(store_root):
        doc, rec = get_skill(store_root, sid)
        if rec.get("retired"):
            continue
        ap = applicability(doc, clean)
        rows.append((ap["score"], sid, doc, rec, ap))
    rows.sort(key=lambda r: (-r[0], r[1]))
    out = []
    for score, sid, doc, rec, ap in rows[:limit]:
        pre = prerequisites(doc, clean)
        ok = ap["applicable"] and all(p["ok"] for p in pre)
        row = {"skill_id": sid, "version": doc["version"], "score": score, "applicable": ap["applicable"], "decline": ap["decline"], "prerequisites": pre, "ready": ok, "features": ap["features"]}
        row["shadow"] = _shadow(store_root, doc, rec, clean, ap, pre)
        out.append(row)
    ready = [r for r in out if r["ready"]]
    return {"state": "CANDIDATES" if ready else "DECLINED", "candidates": out, "considered": len(rows), "route": None if ready else "normal_executor"}


def _shadow(store_root, doc, rec, clean, ap, pre):
    try:
        from . import skill_specialist as SS
        return SS.shadow_decide(store_root, doc, rec, clean, ap, pre)
    except Exception as e:  # the shadow never blocks retrieval
        return {"status": "UNAVAILABLE", "reason": f"{type(e).__name__}: {str(e)[:120]}"}


# ---------------------------------------------------------------- B3: execute
def _dispatch_source(store_root, spec):
    """Submit the source contract to the source workflow and run it (the same executor the normal path uses). -> (job_id, {state, outcome, episode})."""
    try:
        from . import source_workflow as SW
        submit, run = getattr(SW, "submit"), getattr(SW, "run_job")
    except (ImportError, AttributeError) as e:
        raise ExecutorUnavailable(f"source_workflow.submit/run_job unavailable: {type(e).__name__}: {e}") from None
    stub = spec.pop("_stub_endpoint", None)
    try:
        j = submit(store_root, spec)
    except ValueError as e:  # the contract is not a runnable source contract (e.g. no regions): nothing ran, nothing is learned from it
        raise ExecutorUnavailable("source contract refused: " + str(e)[:200]) from None
    if stub:  # a stub-model run is labelled before it runs: its episodes can never count as campaign work
        with _S(store_root) as s:
            s.set(K_JOBKIND + j["job_id"], "stub")
    j = run(store_root, j["job_id"], stub_endpoint=stub)
    ep = None
    try:
        with _S(store_root) as s:
            accepted_id = j.get("episode_id") or j["job_id"]
            ep = s.get(SW.EPI + accepted_id) if j.get("state") == "DELIVERED" and j.get("outcome") == "VERIFIED" else None
            if ep is None and j.get("state") not in ("AWAITING_CHECK", "PAUSED"):
                row = s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY rowid DESC LIMIT 1", (SW.EPI + j["job_id"] + "!%",)).fetchone()
                ep = s.get(row[0]) if row else None
    except Exception:
        pass
    return j["job_id"], {"state": j.get("state"), "outcome": j.get("outcome"), "episode": ep, "job": j}


def _episode_of(store_root, job_id, res):
    ep = res.get("episode") if isinstance(res, dict) else None
    return ep if isinstance(ep, dict) else None


def _source_contract(doc, clean, skill_id):
    """The source-workflow contract for THIS run: current objective/repository/files/regions/behavior from the caller, the skill's retained check specs and limits where the caller gave none."""
    c = {"schema": "hive-source-contract-v1", "objective": clean["objective"], "source_group": clean.get("source_group") or "skill-run",
         "repository": {"path": clean["repository"], "revision": clean.get("source_revision") or ""}, "allowed_files": clean["allowed_files"], "regions": clean.get("regions") or [],
         "behavior": clean.get("behavior") or [], "checks": clean.get("checks") or doc.get("check_specs") or [], "limits": clean.get("limits") or doc.get("limits") or {}}
    for k in ("workdir_root", "constraints", "ignore", "artifacts", "campaign_id", "base_patch", "assets", "context_files", "visual", "after_jobs"):
        if k in clean:
            c[k] = clean[k]
    c["invoked_skill_id"] = skill_id
    return c


def execute_skill(store_root, skill_id, contract, dispatch=None):
    """Validate -> prerequisite check -> decline (routes to the normal executor) or dispatch a source job built from the CURRENT contract. The invocation is persisted BEFORE dispatch
    (a crash leaves a visible DISPATCHING record) and finished after. The source workflow captures/records its own episode; this only links it. `dispatch` is a test seam with the
    signature of _dispatch_source."""
    clean, bad = validate_contract(contract)
    if bad:
        return {"state": "INVALID_CONTRACT", "problems": bad, "route": "normal_executor"}
    doc, rec = get_skill(store_root, skill_id)
    ap, pre = applicability(doc, clean), prerequisites(doc, clean)
    inv_id = clean.get("operation_key") or uuid.uuid4().hex
    base = {"inv_id": inv_id, "skill_id": skill_id, "version": doc["version"], "contract_sha": _sha(clean), "source_group": clean.get("source_group"), "features": ap["features"], "at": _now(),
            "prereq_ok": all(p["ok"] for p in pre), "applicable": ap["applicable"], "decline": ap["decline"], "stats": dict(rec["stats"]),
            "shadow": _shadow(store_root, doc, rec, clean, ap, pre)}
    stub = contract.get("_stub_endpoint")
    base["data_kind"] = "stub" if stub else "synthetic" if dispatch else data_kind(store_root, None, None)
    base["basis"] = {"contract_extensions": _exts(clean["allowed_files"]), "skill_extensions": list(doc["applicability"]["extensions"])}
    spec = _source_contract(doc, clean, skill_id)
    missing = None if dispatch else next(iter(_source_problems(spec)), None)
    with _S(store_root) as s:
        with _txn(s):
            prev = s.get(K_INV + inv_id)
            if prev and prev.get("state") not in (None, "DISPATCHING"):
                return dict(prev, replay=True)
            _shadow_receipt(s, inv_id, base)
            if not ap["applicable"]:
                r = dict(base, state="DECLINED", failure_class="DECLINED", route="normal_executor", reason=ap["decline"])
                s.set(K_INV + inv_id, r)
                _bump(s, skill_id, "declined")
                return r
            if not base["prereq_ok"]:
                r = dict(base, state="PREREQ_FAILED", failure_class="PREPARATION", route="normal_executor", reason=[p for p in pre if not p["ok"]][0]["detail"])
                s.set(K_INV + inv_id, r)
                return r
            if missing:
                r = dict(base, state="NEEDS_INPUT", route="normal_executor", reason="the current contract lacks what a source job needs: " + missing)
                s.set(K_INV + inv_id, r)
                return r
            s.set(K_INV + inv_id, dict(base, state="DISPATCHING"))
    stub = contract.get("_stub_endpoint")
    if stub:
        spec["_stub_endpoint"] = stub
    try:
        job_id, res = (dispatch or _dispatch_source)(store_root, spec)
    except ExecutorUnavailable as e:
        r = dict(base, state="EXECUTOR_UNAVAILABLE", failure_class="TOOL", route="normal_executor", reason=str(e)[:240])
        with _S(store_root) as s:
            s.set(K_INV + inv_id, r)
        return r
    ep = _episode_of(store_root, job_id, res)
    if dispatch is None:  # production: only the Store's own records decide; the returned dict is a pointer, never evidence
        g = grounded_episode(store_root, job_id)
        gf = {"ok": False} if g["ok"] else grounded_failure(store_root, job_id)
        if g["ok"]:
            ep = g["episode"]
        verified, grounded, awaiting, episode_ref = g["ok"], g["ok"] or gf["ok"], g["state"] == "AWAITING_CHECK", g.get("episode_ref")
    else:  # test seam: the caller's word only; recorded as synthetic and never promotable
        verified, grounded, awaiting, episode_ref = (ep or {}).get("outcome") == "VERIFIED", False, False, None
    fc = None if verified or awaiting else _classify(store_root, ep or {"job_id": job_id, "outcome": res.get("outcome") or res.get("state")}, res.get("job"))[0] if (ep or res.get("state") not in (None, "DELIVERED")) else None
    if dispatch is None and not verified and not awaiting and fc in SKILL_FAULT and not grounded:
        fc = "MODEL"  # no check/behaviour verdict the Store can vouch for: never blame the skill
    r = dict(base, state="VERIFIED" if verified else "AWAITING_CHECK" if awaiting else "FAILED" if res.get("state") in ("FAILED", "BLOCKED", "PREPARATION_REPAIRABLE", "NEEDS_RECONCILIATION")
             else "UNVERIFIED" if dispatch is None and res.get("state") == "DELIVERED" else str(res.get("state") or "UNKNOWN"),
             job_id=job_id, failure_class=fc, resource_usage=(ep or {}).get("resource_usage"), episode_job_id=(ep or {}).get("job_id"), grounded=grounded, episode_ref=episode_ref,
             data_kind=base["data_kind"] if base["data_kind"] != "real" else data_kind(store_root, (ep or {}).get("provenance"), job_id))
    with _S(store_root) as s:
        s.set(K_INV + inv_id, r)
    if awaiting:
        r["capture"] = {"state": "AWAITING_CHECK", "why": g["why"]}
    elif ep and verified and not _captured(store_root, ep["job_id"]):
        r["capture"] = capture_episode(store_root, dict(ep, provenance=dict(ep.get("provenance") or {}, **({"data_kind": r["data_kind"]} if r["data_kind"] != "real" else {}))))
    elif ep and not verified and not _captured(store_root, ep["job_id"]):
        r["capture"] = record_failure(store_root, dict(ep, provenance=dict(ep.get("provenance") or {}, skill_id=skill_id, **({"data_kind": r["data_kind"]} if r["data_kind"] != "real" else {}))))
    elif ep:  # the source workflow already handed the episode to the learning lane
        with _S(store_root) as s:
            r["capture"] = dict(s.get(K_EPI + ep["job_id"]) or {}, state="RECORDED_BY_SOURCE_WORKFLOW")
    with _S(store_root) as s:
        s.set(K_INV + inv_id, r)
    return r


def _shadow_receipt(s, inv_id, base):
    """Persist the shadow decision actually taken beside the authoritative prior for this invocation (post-training receipts), once per invocation."""
    sh = base.get("shadow") or {}
    if sh.get("status") != "SHADOW" or s.get(K_SHADOW + inv_id):
        return
    s.set(K_SHADOW + inv_id, {"inv_id": inv_id, "skill_id": base["skill_id"], "version": base["version"], "checkpoint": sh.get("checkpoint"), "dataset_version": sh.get("dataset_version"),
                              "ranker_p": sh["ranker_p"], "ranker_decision": sh["ranker_decision"], "prior_decision": sh["prior_decision"], "final": sh["final"], "agrees": sh["agrees"],
                              "authoritative": "deterministic_prior", "data_kind": base.get("data_kind"), "at": _now()})


def _captured(store_root, job_id):
    with _S(store_root) as s:
        return bool(s.get(K_EPI + job_id))


def _source_problems(spec):
    try:
        from . import source_workflow as SW
        return SW.contract_problems(spec)
    except Exception:
        return []


def _classify(store_root, ep, job=None):
    """-> (failure_class, diagnostics, remaining_failures) for a source-workflow failure episode. Honest unknowns: a failure whose cause cannot be read stays class None."""
    if ep.get("failure_class"):
        fc, dg = ep["failure_class"], ep.get("diagnostics")
        if fc == "WRONG_OUTPUT" and not any(str(k).startswith("check#") for k in (ep.get("provenance") or {}).get("steps") or {}):
            fc = "MODEL"  # no project check ever ran: the model's reply was unusable, which says nothing about the skill
        return fc, dg, ep.get("remaining_failures") or ([dg] if isinstance(dg, str) and dg else [])
    out = ep.get("outcome")
    if out == "PREPARATION_REPAIRABLE":
        return "PREPARATION", None, []
    if out == "NEEDS_RECONCILIATION":
        return "TOOL", None, []
    if job is None:
        try:
            from . import source_workflow as SW
            job = SW.get_job(store_root, ep["job_id"])
        except Exception:
            job = None
    steps = (job or {}).get("steps") or {}
    blk = (job or {}).get("blocker") or {}
    if out == "BLOCKED":
        kind = str(blk.get("kind") or "").lower()
        return ("TIMEOUT" if kind in ("resource", "timeout") or "timeout" in str(blk.get("reason", "")).lower() else "TOOL"), {"blocker": blk}, []
    checks = sorted((k for k in steps if k.startswith("check#")), key=lambda k: int(k.split("#")[1]))
    last = steps[checks[-1]]["receipt"] if checks and steps[checks[-1]].get("receipt") else None
    if last and last.get("passed") is False:
        d = last.get("diagnostic") or {}
        return "CHECK_FAILED", d, [d.get("summary")] if d.get("summary") else []
    beh = (steps.get("behavior") or {}).get("receipt") or {}
    if beh.get("passed") is False:
        bad = [a["detail"] for a in beh.get("assertions", []) if not a.get("passed")]
        return "WRONG_OUTPUT", {"kind": "BEHAVIOR", "summary": "; ".join(bad)[:300]}, bad[:3]
    if out == "FAILED":
        return "MODEL", {"summary": str(blk.get("reason") or "no verified change")[:300]}, []  # the model produced nothing usable: not evidence about the skill
    return None, None, []


def _bump(s, skill_id, key):
    rec = s.get(K_REC + skill_id)
    if rec:
        rec["stats"][key] = rec["stats"].get(key, 0) + 1
        s.set(K_REC + skill_id, rec)


# ---------------------------------------------------------------- B5: failure -> bounded improvement job
def record_failure(store_root, episode):
    """A FAILED / DECLINED / PARTIAL episode. Infrastructure failures (timeout, preparation, checker, tool) never become skill improvements. A skill fault queues exactly one bounded
    `skill_improvement` job (enqueue_once per episode+skill) carrying the achieved behaviour, remaining failures and diagnostics. Unattached failures are recorded as capture gaps."""
    episode = dict(episode)
    if episode.get("outcome") in SOURCE_FAILURE_STATES:
        episode["source_outcome"], episode["outcome"] = episode["outcome"], "FAILED"
    bad = _episode_problems(episode, {"FAILED", "DECLINED", "PARTIAL"})
    if bad:
        return {"state": "REFUSED", "reasons": bad}
    fc, diag, remaining = _classify(store_root, dict(episode, outcome=episode.get("source_outcome") or episode["outcome"]))
    fc = fc or ("PARTIAL" if episode["outcome"] == "PARTIAL" else None)
    kind = data_kind(store_root, episode.get("provenance"), episode["job_id"])
    gf = grounded_failure(store_root, episode["job_id"])
    if episode["outcome"] == "FAILED" and fc in SKILL_FAULT and not gf["ok"] and kind == "real":
        fc = "MODEL"  # no executed check/behaviour verdict the Store can vouch for (model reply, timeout, checker or missing job): never skill evidence
    episode["data_kind"], episode["grounded_failure"] = kind, bool(gf["ok"])
    episode.setdefault("diagnostics", diag)
    if not episode.get("remaining_failures"):
        episode["remaining_failures"] = remaining
    episode["failure_class"] = fc
    sid = _used_skill(episode)
    with _S(store_root) as s:
        ref = s.put_artifact({"kind": "skill_failure_episode", **{k: episode[k] for k in sorted(episode)}})
        s.set(K_EPI + episode["job_id"], {"skill_id": sid, "episode_ref": ref, "outcome": episode["outcome"], "failure_class": fc, "data_kind": kind, "grounded": bool(gf["ok"])})
        if sid and s.get(K_REC + sid):
            _bump(s, sid, "failed" if episode["outcome"] != "DECLINED" else "declined")
        if fc in INFRA:
            return {"state": "INFRASTRUCTURE_FAILURE", "failure_class": fc, "episode_ref": ref, "improvement": None,
                    "next_action": "fix the executor/environment and re-run; this is not evidence about the skill"}
        if not sid or not s.get(K_REC + sid):
            group = episode.get("source_group") or "-"
            with _txn(s):
                g = s.get(K_GAP + group) or {"source_group": group, "episodes": []}
                if episode["job_id"] not in g["episodes"]:
                    g["episodes"].append(episode["job_id"]); s.set(K_GAP + group, g)
            return {"state": "GAP_RECORDED", "episode_ref": ref, "improvement": None, "source_group": group}
        rec = s.get(K_REC + sid)
        imp_id = "imp-" + _sha([sid, rec["active_version"], episode["job_id"]])[:14]
        spec = {"kind": "skill_improvement", "improvement_id": imp_id, "skill_id": sid}
        job_id = s.enqueue_once("skill-improve:" + imp_id, spec)
        if not s.get(K_IMP + imp_id):
            s.set(K_IMP + imp_id, {"imp_id": imp_id, "skill_id": sid, "parent_version": rec["active_version"], "status": "QUEUED", "job_id": job_id, "episode_ref": ref, "failure_class": fc,
                                   "bounds": {"max_ops": MAX_DELTA_OPS, "max_attempts": 2, "in_tokens": ROLE_LIMITS["curator"][0], "out_tokens": ROLE_LIMITS["curator"][1], "timeout_s": 240}, "data_kind": kind,
                                   "achieved_behavior": episode.get("achieved"), "remaining_failures": [_clip(x, 300) for x in (episode.get("remaining_failures") or [])[:6]], "diagnostics": _clip(episode.get("diagnostics"), 1500),
                                   "resource_delta": {}, "candidate": None, "continuation": {"next_action": "run_improvement"}, "queued_at": _now()})
        return {"state": "IMPROVEMENT_QUEUED", "improvement_id": imp_id, "job_id": job_id, "episode_ref": ref}


def _clip(x, n):
    """Explicitly marked bound on free text that goes into a derivative prompt (the marker is part of what is counted and sent; nothing is cut after counting)."""
    s = x if isinstance(x, str) else json.dumps(x, sort_keys=True, default=str)
    return x if len(s) <= n else {"text": s[:n], "truncated_from_chars": len(s)}


def _delta_prompt(doc, imp, ep):
    brief = {"skill": {k: doc[k] for k in ("task_family", "applicability", "declines", "checks", "failure_recovery")},
             "failure": {"class": imp["failure_class"], "diagnostics": _clip(imp["diagnostics"], 700), "remaining_failures": [_clip(x, 200) for x in (imp["remaining_failures"] or [])[:4]],
                         "achieved": _clip(imp["achieved_behavior"], 300), "objective": _clip(ep.get("objective"), 300), "allowed_files": (ep.get("allowed_files") or [])[:6],
                         "words_the_skill_never_saw": sorted(set(_words(ep.get("objective", ""))) - set(doc["applicability"]["keywords"]))[:4]}}
    return [{"role": "system", "content": "You make the SMALLEST possible repair to an executable-skill record. Reply with JSON only: {\"ops\":[...]}, at most %d ops, each one of "
                                          "{\"op\":\"decline.add\",\"id\":str,\"keywords\":[str],\"extensions\":[str]} | {\"op\":\"keyword.add\"|\"keyword.remove\",\"value\":str} | "
                                          "{\"op\":\"extension.add\",\"value\":\".ext\"} | {\"op\":\"recovery.add\",\"failure_class\":str,\"action\":str}. "
                                          "Never rewrite the skill, entrypoint or checks. Keep what already works; touch only what the failure shows. When a check failed on a contract the skill was not learned on, the usual "
                                          "repair is ONE decline.add whose keywords come from words_the_skill_never_saw; never add the failing contract words as applicable keywords." % MAX_DELTA_OPS},
            {"role": "user", "content": json.dumps(brief, sort_keys=True)}]


def _parse_ops(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return []
    try:
        ops = json.loads(m.group(0)).get("ops")
    except ValueError:
        return []
    return [o for o in (ops if isinstance(ops, list) else []) if isinstance(o, dict) and o.get("op") in _ALLOWED_OPS][:MAX_DELTA_OPS]


def _diagnostic_ops(doc, imp, ep):
    """Deterministic narrowing from the episode itself (no model): a skill fault becomes ONE decline built from what distinguishes the failing contract from what the skill learned on:
    objective words the skill never saw, else the file extensions of the failing contract."""
    words = set(_words(ep.get("objective", "")))
    novel = sorted(words - set(doc["applicability"]["keywords"]))[:3]
    feat = (imp.get("diagnostics") or {}).get("contract_features") if isinstance(imp.get("diagnostics"), dict) else None
    if isinstance(feat, dict):  # an explicit feature set recorded by the caller wins
        kws, ext = sorted(set(feat.get("keywords") or [])), sorted(set(feat.get("extensions") or []))
    else:
        kws, ext = novel, ([] if novel else _exts(ep.get("allowed_files") or []))
    if not kws and not ext:
        return []
    return [{"op": "decline.add", "id": "learned_" + _sha([kws, ext])[:8], "keywords": kws, "extensions": ext}]


def _apply_ops(doc, ops, imp_id):
    new = json.loads(_json(doc))
    for o in ops:
        kind = o["op"]
        if kind == "decline.add":
            new["declines"].append({"id": str(o.get("id") or "learned")[:40], "keywords": [str(x).lower() for x in (o.get("keywords") or [])][:6], "extensions": [str(x).lower() for x in (o.get("extensions") or [])][:4], "learned_from": imp_id})
        elif kind == "keyword.add" and o.get("value"):
            new["applicability"]["keywords"] = sorted(set(new["applicability"]["keywords"]) | {str(o["value"]).lower()})
        elif kind == "keyword.remove":
            new["applicability"]["keywords"] = [k for k in new["applicability"]["keywords"] if k != str(o.get("value")).lower()]
        elif kind == "extension.add" and str(o.get("value", "")).startswith("."):
            new["applicability"]["extensions"] = sorted(set(new["applicability"]["extensions"]) | {o["value"].lower()})
        elif kind == "recovery.add" and o.get("action"):
            new["failure_recovery"].append({"failure_class": str(o.get("failure_class") or "CHECK_FAILED")[:24], "action": str(o["action"])[:120]})
    return new


def _charged(store_root, op_key, stub=False):
    """What the central lease booked for this operation key (tokens + active seconds), or zeros when nothing was reserved."""
    lease, _ = _op_state(store_root, op_key, stub)
    u = (lease or {}).get("settled_usage") or {}
    return {"in": int(u.get("in", 0)), "out": int(u.get("out", 0)), "active_s": float(u.get("active_s", 0.0)), "lease": (lease or {}).get("rid")}


def run_improvement(store_root, imp_id, propose=None, lease=None, owner="maintenance"):
    """ONE bounded improvement unit. Claims the queued job, generates a narrow delta, and stores it as a CANDIDATE version separate from the qualified active one. Never promotes.
    Live inference goes through `local_call` (m2_model.source_call: gateway + the central lease/accounting; curator limits 3072 in / 1024 out); a deterministic diagnostic delta is
    the labelled fallback. `propose`(messages, timeout) -> (text, {in,out}) is a TEST SEAM that stands in for the gateway; only then is `lease` = (reserve, settle) used, and
    settlement errors are never swallowed."""
    with _S(store_root) as s:
        imp = s.get(K_IMP + imp_id)
        if not imp:
            raise SkillRefused("unknown improvement " + imp_id)
        if imp["status"] not in ("QUEUED", "RETRY_READY"):
            return imp
        if imp["status"] == "RETRY_READY":  # a lease-blocked unit re-enters the one queue
            s.transition(imp["job_id"], "QUEUED", {"resumed": True})
        job = s.claim(owner, imp["job_id"])
        if job is None:
            return dict(imp, note="job not claimable (already running/finished)")
        gen = job["generation"]
        s.transition(imp["job_id"], "VERIFYING", {"stage": "delta"}, owner, gen)
        doc, rec = get_skill(store_root, imp["skill_id"], imp["parent_version"])
        ep = s.read_artifact(imp["episode_ref"])
        b = imp["bounds"]
    from . import resource_leases as RL
    msgs = _delta_prompt(doc, imp, ep)
    usage, ops, gen_by, err, extra = {"in": 0, "out": 0}, [], None, None, {}
    op_key = "skill-improve:" + imp_id
    blocked = lambda why, on="resource_lease": _finish_imp(store_root, imp_id, owner, gen, status="RETRY_READY", note=why, delta=None, usage=usage,
                                                          cont={"next_action": "wait for a new resource lease, then run_improvement", "blocked_on": on})
    if propose is None:
        try:
            call = local_call(store_root, op_key, msgs, "curator", b["timeout_s"])
        except RL.Refused as e:  # nothing was sent: the job goes back to the queue with the reason
            return blocked(f"{type(e).__name__}: {str(e)[:200]}")
        if call["state"] == "INFLIGHT":
            return blocked("the model call for this operation is still in flight")
        usage = {k: v for k, v in _charged(store_root, op_key, call.get("stub")).items() if k in ("in", "out")}
        extra = {"lease": call.get("lease"), "call_state": call["state"], "data_kind": call.get("data_kind"), "messages_ref": call.get("messages_ref"), "est_in": call.get("est_in"),
                 "accounting": "fixture (stub endpoint, this store)" if call.get("stub") else "canonical"}
        if call["state"] == "DONE":
            ops, gen_by = _parse_ops(call["content"]), LOCAL_MODEL + (" (stub)" if call.get("stub") else "")
        else:
            err = f"{call['state']}: {call.get('why') or call.get('error') or call.get('outcome') or ''}"[:200]
    else:
        reserve, settle = lease or _lease_fns()
        t0, outcome = time.time(), "ok"
        try:
            resv = reserve(store_root, op_key, b["in_tokens"], b["out_tokens"], b["timeout_s"])
        except Exception as e:  # lease refused: nothing ran
            return blocked(f"{type(e).__name__}: {str(e)[:200]}")
        try:
            text, usage = propose(msgs, b["timeout_s"])
            ops, gen_by = _parse_ops(text), LOCAL_MODEL
        except Exception as e:
            err, outcome, usage = f"{type(e).__name__}: {str(e)[:160]}", "unknown", {"in": b["in_tokens"], "out": b["out_tokens"]}  # an uncertain send is charged in full
        try:
            settle(store_root, resv.get("rid") or resv.get("reservation_id") if isinstance(resv, dict) else resv, usage["in"], usage["out"], round(time.time() - t0, 2), outcome)
        except Exception as e:
            _finish_imp(store_root, imp_id, owner, gen, status="NEEDS_RECONCILIATION", note=f"settlement failed: {type(e).__name__}: {str(e)[:160]}", delta=None, usage=usage,
                        cont={"next_action": "reconcile the lease with resource_leases.reconcile/settle", "blocked_on": "resource_lease"})
            raise
    if not ops:
        ops = _diagnostic_ops(doc, imp, ep)
        gen_by = "deterministic_diagnostic" if ops else gen_by
    if not ops:
        return _finish_imp(store_root, imp_id, owner, gen, status="NO_DELTA", note=err or "no valid narrow delta produced", delta=None, usage=usage, extra=extra,
                           cont={"next_action": "needs diagnostics with contract_features or a larger lease", "blocked_on": "input"})
    cand = _apply_ops(doc, ops, imp_id)
    return _finish_imp(store_root, imp_id, owner, gen, status="CANDIDATE", note=err, delta={"ops": ops, "generator": gen_by}, usage=usage, cand=cand, extra=extra,
                       cont={"next_action": "verify_candidate (re-run the failed contract and prior verified contracts through the source workflow)", "blocked_on": "check"})


def _finish_imp(store_root, imp_id, owner, gen, status, note, delta, usage, cont, cand=None, extra=None):
    with _S(store_root) as s:
        with _txn(s):
            imp = s.get(K_IMP + imp_id)
            imp.update(status=status, note=note, delta=delta, continuation=cont, resource_delta={"in_tokens": usage["in"], "out_tokens": usage["out"], **(extra or {})}, finished_at=_now())
            if cand:
                rec = s.get(K_REC + imp["skill_id"])
                v = max(int(k) for k in list(rec["versions"]) + [c["version"] for c in rec["candidates"]]) + 1
                cand.update(version=v, parent_version=imp["parent_version"], status="CANDIDATE", rollback={"to_version": imp["parent_version"]}, improvement_id=imp_id,
                            delta=delta, qualified=False)
                cref = s.put_artifact(cand)
                rec["candidates"].append({"version": v, "ref": cref, "imp_id": imp_id, "at": _now()})
                s.set(K_REC + imp["skill_id"], rec)
                imp["candidate"] = {"version": v, "ref": cref}
            s.set(K_IMP + imp_id, imp)
        job_state = {"CANDIDATE": "BLOCKED", "NO_DELTA": "REJECTED", "RETRY_READY": "RETRY_READY", "NEEDS_RECONCILIATION": "BLOCKED"}[status]
        s.transition(imp["job_id"], "REVIEWING", {"status": status}, owner, gen)
        s.finish(imp["job_id"], job_state, {"improvement_id": imp_id, "status": status}, owner, gen)
        return imp


def _lease_fns():
    from . import resource_leases as RL
    return RL.reserve, RL.settle


# ---------------------------------------------------------------- B5: independent verification and promotion (never automatic)
def verify_candidate(store_root, imp_id, dispatch=None, regression_limit=3):
    """Re-run grounded work with the CANDIDATE: the motivating contract plus up to `regression_limit` earlier verified contracts of the same skill. Records achieved behaviour and
    remaining failures. The candidate is promotable only when the motivating contract now verifies and nothing regressed, and the checks list is unchanged (a checker change is its
    own independently versioned decision)."""
    with _S(store_root) as s:
        imp = s.get(K_IMP + imp_id)
        if not imp or not imp.get("candidate"):
            raise SkillRefused("no candidate for " + imp_id)
        ep0 = s.read_artifact(imp["episode_ref"])
        prior = [s.read_artifact(e["episode_ref"]) for e in s.get(K_REC + imp["skill_id"])["evidence"]][-regression_limit:]
    cand = json.loads(_json(get_skill(store_root, imp["skill_id"], imp["candidate"]["version"])[0]))
    parent = get_skill(store_root, imp["skill_id"], imp["parent_version"])[0]
    results = []
    for name, ep in [("motivating", ep0)] + [("regression", p) for p in prior if p.get("job_id") != ep0.get("job_id")]:
        con = {"objective": ep["objective"], "repository": ep["repository"], "allowed_files": ep["allowed_files"], "source_revision": ep.get("source_revision"), "source_group": ep.get("source_group"),
               "operation_key": f"verify-{imp_id}-{name}-{_sha(ep['job_id'])[:6]}"}
        clean, _ = validate_contract(con)
        ap = applicability(cand, clean) if clean else {"applicable": False, "decline": "invalid"}
        if not ap["applicable"] and name == "motivating":  # a skill fault is repaired by no longer taking the contract it fails: the normal executor handles it
            results.append({"case": name, "result": "DECLINED_AS_INTENDED", "decline": ap["decline"]}); continue
        if not ap["applicable"]:
            results.append({"case": name, "result": "REGRESSED", "why": "candidate declines a contract the parent verified: " + str(ap["decline"])}); continue
        try:
            orig = _contract_of(store_root, ep)  # the episode's own full contract (regions, behavior) re-run with the candidate's retained checks: a verification, not a replay of its patch
            spec = json.loads(_json(orig)) if orig else _source_contract(cand, clean, imp["skill_id"])
            spec.update(invoked_skill_id=imp["skill_id"], invoked_skill_version=cand["version"], verification_of=con["operation_key"])
            if cand.get("check_specs"):
                spec["checks"] = cand["check_specs"]
            if dispatch is None and LOCAL_STUB_ENDPOINT:
                spec["_stub_endpoint"] = LOCAL_STUB_ENDPOINT
            vjob, res = (dispatch or _dispatch_source)(store_root, spec)
            vep = res.get("episode") if isinstance(res, dict) else None
            if isinstance(vep, dict) and vep.get("job_id"):  # a verification re-run is evidence about the candidate, never a new skill failure to improve from
                with _S(store_root) as s:
                    s.set(K_EPI + vep["job_id"], {"skill_id": imp["skill_id"], "verification_of": imp_id})
            if dispatch is None:  # production: the Store's own job record decides (never the returned dict), incl. the visual gate
                g = grounded_episode(store_root, vjob)
                if g["ok"]:
                    results.append({"case": name, "result": "PASS", "outcome": "VERIFIED", "grounded": True, "episode_ref": g["episode_ref"], "job_id": vjob})
                elif g["state"] == "AWAITING_CHECK":
                    results.append({"case": name, "result": "AWAITING_CHECK", "why": g["why"], "job_id": vjob})
                elif grounded_failure(store_root, vjob)["ok"]:
                    results.append({"case": name, "result": "FAIL", "outcome": "CHECK_FAILED", "grounded": True, "job_id": vjob})
                else:  # model/timeout/tool/checker trouble says nothing about the candidate
                    results.append({"case": name, "result": "NOT_RUN", "why": "no executed check verdict: " + g["why"], "job_id": vjob})
            else:
                outcome = (res.get("episode") or {}).get("outcome") or res.get("state")
                results.append({"case": name, "result": "PASS" if outcome == "VERIFIED" else "FAIL", "outcome": outcome, "grounded": False, "data_kind": "synthetic"})
        except ExecutorUnavailable as e:
            results.append({"case": name, "result": "NOT_RUN", "why": str(e)[:160]})
    ran = [r for r in results if r["result"] in ("PASS", "FAIL", "REGRESSED", "DECLINED_AS_INTENDED")]
    mot = next((r for r in results if r["case"] == "motivating"), {})
    reg = [r for r in results if r["case"] == "regression" and r["result"] in ("FAIL", "REGRESSED")]
    checker_changed = cand["checks"] != parent["checks"]
    if any(r["result"] in ("NOT_RUN", "AWAITING_CHECK") for r in results):
        status, why = "AWAITING_CHECK", "; ".join(sorted({str(r.get("why"))[:120] for r in results if r["result"] in ("NOT_RUN", "AWAITING_CHECK")})) or "nothing was verified"
    elif checker_changed:
        status, why = "AWAITING_CHECK", "the candidate changes the checks: that is an independent checker version, not a skill repair"
    elif mot.get("result") in ("PASS", "DECLINED_AS_INTENDED") and not reg:
        status, why = "VERIFIED", "motivating contract handled and no earlier verified contract regressed"
    else:
        status, why = "REJECTED", "motivating=%s, regressions=%d" % (mot.get("result"), len(reg))
    with _S(store_root) as s:
        with _txn(s):
            imp = s.get(K_IMP + imp_id)
            imp.update(verification={"status": status, "why": why, "results": results, "checker_changed": checker_changed, "at": _now(),
                                     "grounded": all(r.get("grounded") for r in results if r["result"] == "PASS") and any(r["result"] == "PASS" for r in results),
                                     "data_kind": "synthetic" if dispatch else "stub" if LOCAL_STUB_ENDPOINT else data_kind(store_root)},
                       achieved_behavior={"passed": [r["case"] for r in results if r["result"] in ("PASS", "DECLINED_AS_INTENDED")]},
                       remaining_failures=[r for r in results if r["result"] not in ("PASS", "DECLINED_AS_INTENDED", "NOT_RUN")],
                       status="VERIFIED" if status == "VERIFIED" else imp["status"] if status == "AWAITING_CHECK" else "REJECTED",
                       continuation={"next_action": "promote_candidate" if status == "VERIFIED" else "run the check when the executor is available" if status == "AWAITING_CHECK" else "narrow again from this candidate's remaining_failures"})
            s.set(K_IMP + imp_id, imp)
    return imp["verification"] | {"improvement_id": imp_id, "ran": len(ran)}


def promote_candidate(store_root, imp_id, allow_synthetic=False):
    """Make a VERIFIED candidate the active version; the parent stays as the rollback target. Refuses unless verify_candidate recorded status VERIFIED on the Store's own grounded
    job records (no auto-promotion; a verification that rested on a caller-supplied dispatcher needs the explicit allow_synthetic=True, which tests use)."""
    with _S(store_root) as s:
        with _txn(s):
            imp = s.get(K_IMP + imp_id)
            if not imp or (imp.get("verification") or {}).get("status") != "VERIFIED":
                raise SkillRefused("candidate is not VERIFIED: no promotion")
            if not imp["verification"].get("grounded") and not allow_synthetic:
                raise SkillRefused("the verification is not grounded in accepted source-job records: no promotion")
            rec = s.get(K_REC + imp["skill_id"])
            c = imp["candidate"]
            rec["versions"][str(c["version"])] = c["ref"]
            rec["candidates"] = [x for x in rec["candidates"] if x["version"] != c["version"]]
            rec["history"].append({"event": "promoted", "version": c["version"], "parent": rec["active_version"], "improvement_id": imp_id, "at": _now()})
            rec["active_version"] = c["version"]
            s.set(K_REC + imp["skill_id"], rec)
            imp["status"] = "PROMOTED"; s.set(K_IMP + imp_id, imp)
    return {"skill_id": imp["skill_id"], "active_version": c["version"], "rollback_to": imp["parent_version"]}


def rollback_skill(store_root, skill_id):
    with _S(store_root) as s:
        with _txn(s):
            rec = s.get(K_REC + skill_id)
            doc = s.read_artifact(rec["versions"][str(rec["active_version"])])
            to = (doc.get("rollback") or {}).get("to_version")
            if not to:
                raise SkillRefused("active version has no rollback target")
            rec["history"].append({"event": "rolled_back", "from": rec["active_version"], "version": to, "at": _now()})
            rec["active_version"] = to
            s.set(K_REC + skill_id, rec)
    return {"skill_id": skill_id, "active_version": to}


def improvements(store_root, status=None):
    with _S(store_root) as s:
        rows = [s.get(r[0]) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (K_IMP + "%",)).fetchall()]
    return [r for r in rows if not status or r["status"] in (status if isinstance(status, (set, tuple, list)) else {status})]


# ---------------------------------------------------------------- B5: capability-candidate continuation (the promising extractor repair)
DISC = "operator/discovery/"


def _hunks(base, cand):
    import difflib
    a, b = base.splitlines(keepends=True), cand.splitlines(keepends=True)
    return a, b, [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"]


def _revert(a, b, hunks, drop):
    """The candidate with hunk `drop` put back to the parent's text (every other hunk kept)."""
    out, pos = [], 0
    for n, (i1, i2, j1, j2) in enumerate(hunks):
        out += b[pos:j1]
        out += a[i1:i2] if n == drop else b[j1:j2]
        pos = j2
    return "".join(out + b[pos:])


CAP_CONTINUATION = {
    "next_action": "for each variant in delta.suspect_order call discovery.open_improvement(store, cap_id, objective, continuation={'experiment_id': <this experiment>, 'candidate_ref': <variant ref>}) "
                   "(the variant is an UNVERIFIED seed hash-bound to the current admitted parent; improve.base_body stays the admitted incumbent for honest regression checks), then run the normal "
                   "public-dev + withheld qualification pipeline; a variant is admissible only if it keeps 9/9 dev, regresses 0 and still gains. Nothing about the variants' quality is verified until then.",
    "api": "hive.discovery.open_improvement(..., continuation={'experiment_id', 'candidate_ref'})", "blocked_on": "check"}


def refresh_continuation(store_root, exp_id):
    """Bring a continuation record written before the discovery hook existed up to the supported API: new next_action, per-variant `continuation` args. Keeps the old text in
    continuation_history; touches nothing else (no model call, no discovery change, still AWAITING_CHECK, not promoted)."""
    with _S(store_root) as s:
        with _txn(s):
            r = s.get(K_IMP + "cap-" + exp_id)
            if not r or r.get("kind") != "capability_continuation":
                raise SkillRefused("no capability continuation for " + str(exp_id))
            if r["continuation"].get("api") == CAP_CONTINUATION["api"]:
                return r
            r.setdefault("continuation_history", []).append({"replaced_at": _now(), "continuation": r["continuation"]})
            r["continuation"] = dict(CAP_CONTINUATION)
            for v in r["delta"]["variants"]:
                v["continuation"] = {"experiment_id": exp_id, "candidate_ref": v["ref"]}
            s.set(K_IMP + "cap-" + exp_id, r)
            return r


def open_capability_continuation(store_root, exp_id, propose=None, lease=None, owner="maintenance"):
    """Keep a capability candidate that nearly worked and narrow what remains of its problem, instead of regenerating the original. Reads the experiment record (operator side, no
    withheld case contents), verifies the candidate against its recorded hash, diffs it against the admitted parent (a handful of hunks), and builds narrow variants: the candidate
    with ONE hunk reverted to the parent. The local model (under a lease) only RANKS which hunks are the likely cause of the recorded regressions. The candidate stays separate from
    the active version; nothing is promoted; variants await the sandboxed evaluator (AWAITING_CHECK). Idempotent per experiment."""
    with _S(store_root) as s:
        exp = s.get(DISC + exp_id)
        if not exp or not (exp.get("frozen") or {}).get("improve") or not (exp.get("best") or {}).get("body"):
            raise SkillRefused("experiment has no improvement candidate: " + str(exp_id))
        imp = exp["frozen"]["improve"]
        key = "cap-" + exp_id
        if s.get(K_IMP + key):
            return s.get(K_IMP + key)
        cand, base = exp["best"]["body"], imp["base_body"]
        if _sha(cand.encode("utf-8")) != exp["best"]["sha256"] or _sha(base.encode("utf-8")) != imp["base_impl_sha256"]:
            raise SkillRefused("candidate/parent body does not match its recorded hash: not trusted")
        q = ((exp.get("qualification_eval") or {}).get("attempts") or [{}])[-1]
        rec = s.get("maintenance/improvement/" + exp_id) or {}
        a, b, hunks = _hunks(base, cand)
        cref = s.put_artifact({"kind": "capability_candidate", "cap_id": imp["cap_id"], "exp_id": exp_id, "sha256": exp["best"]["sha256"], "body": cand, "parent_impl_sha256": imp["base_impl_sha256"]})
        variants = []
        for n in range(len(hunks)):
            body = _revert(a, b, hunks, n)
            try:
                compile(body, "<variant>", "exec"); ok = True
            except SyntaxError:
                ok = False
            variants.append({"id": f"revert-hunk-{n}", "reverts_hunk": n, "sha256": _sha(body.encode("utf-8")), "compiles": ok, "ref": s.put_artifact({"kind": "capability_variant", "body": body, "of": exp["best"]["sha256"], "reverts_hunk": n}),
                             "continuation": None,
                             "lines": [hunks[n][0], hunks[n][1], hunks[n][2], hunks[n][3]]})
        remaining = ([{"kind": "regressed_vs_parent", "n": q.get("regressed"), "note": "cases the parent passed that the candidate fails (withheld; not disclosed)"}] if q.get("regressed") else []) + \
                    ([{"kind": "still_failing", "n": q["n"] - q["candidate_pass"], "note": "withheld cases neither version passes"}] if q.get("n") is not None else [])
        record = {"imp_id": key, "kind": "capability_continuation", "skill_id": imp["cap_id"], "parent_version": imp["base_version"], "status": "RUNNING", "candidate": {"ref": cref, "sha256": exp["best"]["sha256"], "qualified": False},
                  "achieved_behavior": {"public_dev": exp["best"].get("dev_pass"), "qualification": {k: q.get(k) for k in ("previous_pass", "candidate_pass", "gained", "regressed", "n", "met")}},
                  "remaining_failures": remaining,
                  "diagnostics": {"experiment_state": exp.get("state"), "stopped_because": exp.get("reason"), "admission": (rec.get("admission_receipt") or {}).get("reason"),
                                  "reading": "the run ended on a budget, not on a quality verdict; the qualification gate rejected the candidate only because it regressed cases the parent passed"},
                  "resource_delta": exp.get("ledger") or {}, "delta": {"hunks": [{"n": n, "parent_lines": [h[0], h[1]], "candidate_lines": [h[2], h[3]]} for n, h in enumerate(hunks)], "variants": variants, "generator": "difflib hunk-revert"},
                  "bounds": {"in_tokens": ROLE_LIMITS["curator"][0], "out_tokens": ROLE_LIMITS["curator"][1], "timeout_s": 120}, "continuation": {}, "queued_at": _now(), "not_promoted": True,
                  "data_kind": data_kind(store_root)}
        record["job_id"] = s.enqueue_once("cap-continuation:" + exp_id, {"kind": "skill_improvement", "improvement_id": key, "skill_id": imp["cap_id"]})
        s.set(K_IMP + key, record)
    gen = ranked = None
    usage, extra, op_key = {"in": 0, "out": 0}, {}, "cap-continuation:" + key
    body = json.dumps({"hunks": [{"n": n, "parent": "".join(a[h[0]:h[1]]), "candidate": "".join(b[h[2]:h[3]])} for n, h in enumerate(hunks)], "regressed_hidden_cases": q.get("regressed"), "gained_hidden_cases": q.get("gained")})
    msgs = [{"role": "system", "content": 'Reply JSON only: {"suspect_order":[hunk numbers, most likely cause of the regressions first]}. Hunks changed a working parent; some regressed cases the parent passed.'},
            {"role": "user", "content": body}]
    size_order = lambda: sorted(range(len(hunks)), key=lambda n: (hunks[n][1] - hunks[n][0]) + (hunks[n][3] - hunks[n][2]))
    try:
        if propose is None:  # the central gateway owns the lease; the whole assembled prompt is counted against the curator limit and is never cut
            call = local_call(store_root, op_key, msgs, "curator", record["bounds"]["timeout_s"])
            usage = {k: v for k, v in _charged(store_root, op_key, call.get("stub")).items() if k in ("in", "out")}
            extra = {"lease": call.get("lease"), "call_state": call["state"], "data_kind": call.get("data_kind"), "messages_ref": call.get("messages_ref"),
                     "accounting": "fixture (stub endpoint, this store)" if call.get("stub") else "canonical"}
            if call["state"] != "DONE":
                raise RuntimeError(f"{call['state']}: {call.get('why') or call.get('error') or call.get('outcome') or 'no result'}")
            text, gen = call["content"], LOCAL_MODEL + (" (stub)" if call.get("stub") else "")
        else:  # test seam standing in for the gateway
            reserve, settle = lease or _lease_fns()
            resv, t0 = reserve(store_root, op_key, record["bounds"]["in_tokens"], record["bounds"]["out_tokens"], record["bounds"]["timeout_s"]), time.time()
            rid = resv.get("rid") or resv.get("reservation_id") if isinstance(resv, dict) else resv
            try:
                text, usage = propose(msgs, record["bounds"]["timeout_s"])
            except BaseException:
                settle(store_root, rid, record["bounds"]["in_tokens"], record["bounds"]["out_tokens"], round(time.time() - t0, 2), "unknown")  # uncertain: charged in full
                raise
            settle(store_root, rid, usage["in"], usage["out"], round(time.time() - t0, 2), "ok")
            gen = LOCAL_MODEL
        m = re.search(r"\{.*\}", text or "", re.S)
        order = [int(x) for x in (json.loads(m.group(0)).get("suspect_order") if m else []) if isinstance(x, int) and 0 <= x < len(hunks)]
        ranked = list(dict.fromkeys(order + list(range(len(hunks)))))
    except Exception as e:
        record["note"] = f"ranking by the local model unavailable ({type(e).__name__}: {str(e)[:120]}); hunks ordered smallest first"
        ranked, gen = size_order(), "deterministic_size_order"
    with _S(store_root) as s:
        with _txn(s):
            r = s.get(K_IMP + key)
            r["delta"]["suspect_order"], r["delta"]["ranked_by"] = ranked, gen
            r["note"] = record.get("note")
            r["resource_delta"] = dict(r["resource_delta"], continuation_in_tokens=usage.get("in", 0), continuation_out_tokens=usage.get("out", 0), **extra)
            for v in r["delta"]["variants"]:  # the supported hook: the variant is carried as an UNVERIFIED seed; the admitted incumbent stays the regression baseline
                v["continuation"] = {"experiment_id": exp_id, "candidate_ref": v["ref"]}
            r.update(status="AWAITING_CHECK", finished_at=_now(), continuation=dict(CAP_CONTINUATION))
            s.set(K_IMP + key, r)
        job = s.claim(owner, r["job_id"])
        if job:
            s.transition(r["job_id"], "VERIFYING", {"stage": "narrow"}, owner, job["generation"])
            s.transition(r["job_id"], "REVIEWING", {"status": "AWAITING_CHECK"}, owner, job["generation"])
            s.finish(r["job_id"], "BLOCKED", {"improvement_id": key, "status": "AWAITING_CHECK"}, owner, job["generation"])
    return r
