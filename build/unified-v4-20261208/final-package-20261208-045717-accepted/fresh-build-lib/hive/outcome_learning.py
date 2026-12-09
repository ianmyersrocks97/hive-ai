"""P08: READ-ONLY grounded outcome collection and readiness inspection.

collect(root, task_ids, annotations=None) -> JSON document `hive-grounded-outcomes-v1`; readiness_snapshot(root) -> `hive-readiness-snapshot-v1`.
Both observe the canonical Store through executable_skills.ReadOnlyStore (sqlite mode=ro, query_only; never creates the root/db/tables/WAL, never puts an artifact, no model/native
call, no control). Label definitions are NOT re-derived here: success/failure grounding is executable_skills.grounded_episode/grounded_failure (readonly=True) and the dataset/readiness
is skill_specialist.export_dataset/readiness (readonly=True) -- the same code the trainer uses, with the same thresholds.

Rules the document keeps: unknown stays null WITH a reason (no fake zeros); every assigned attempt (failed, rejected, superseded, incomplete) stays; infrastructure failures are outcomes but never
skill-applicability negatives; unchosen alternatives are UNKNOWN (never run); caller annotations are provenance-labelled metadata and never certify an outcome/label or separate shared lineage;
related inputs/ancestry/declared groups merge transitively into one split group and conflicting declarations fail closed; refs and output files are hash-checked independently."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
import re
from pathlib import Path

from . import executable_skills as ES
from . import skill_specialist as SS

SCHEMA = "hive-grounded-outcomes-v1"
# Task-input class: the canonical Store only identifies the EXECUTION store/job kind (executable_skills.data_kind). Whether the task input/data is natural is NOT recorded anywhere, so it is
# UNKNOWN unless a hash-backed declaration RESTRICTS it. A declaration can only narrow scope (never certify natural/real, never upgrade).
RESTRICTED_TASK_CLASSES = ("controlled_fixture", "synthetic", "controlled")
UNKNOWN_TASK_CLASS = "unknown_task_class"
UNKNOWN_COVERAGE_KEY = "unknown"  # coverage-count key for records whose task class is unknown (the per-record value stays null + reason)
READINESS_SCHEMA = "hive-readiness-snapshot-v1"
_ID = re.compile(r"\bsj-[0-9a-f]{12}\b")
_REF = re.compile(r"artifacts/[0-9a-f]{64}\.json")
_HEX = re.compile(r"[0-9a-f]{64}")
_STEP = re.compile(r"([A-Za-z_]+)#(\d+)$")
_PROTECTED = ("holdout", "evaluation-reservation", "evaluator", "reserved")  # never opened: held evaluator inputs / reserved answers
MAX_FILE_HASH_BYTES = 64 << 20
ANNOTATION_FIELDS = {"task_family", "split_group", "version_refs", "note", "task_evidence_class"}
EVIDENCE_CLASS = {"real": "real", "fixture": "controlled_fixture", "stub": "stub", "synthetic": "synthetic", "bootstrap": "bootstrap"}
_EFFORT = ("calls", "in", "out", "active_s")
_ALTERNATIVES = {"outcome": "UNKNOWN", "reason": "only the executed route/model/skill is observed; the unchosen alternatives were never run, so counterfactual outcomes are unknown (not negative)"}


def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
def _sha(x): return hashlib.sha256(_canon(x).encode("utf-8")).hexdigest()
def _known(v, source): return {"value": v, "source": source}
def _unknown(reason): return {"value": None, "unknown_reason": reason}
def _val(v, source, reason): return _known(v, source) if v not in (None, "", [], {}) else _unknown(reason)
def _base(task_id): return re.split(r"[!#]", str(task_id), maxsplit=1)[0]
def _norm(p): return os.path.normcase(os.path.normpath(str(p))) if p else None


def _class_fields(kind):
    """execution_data_kind identifies the execution store/job (real/fixture/stub...); it is NOT whether the task input is natural. Until a backed restriction narrows it, the task class is unknown
    and `evidence_class` is only ever a non-real execution class or unknown_task_class (never an unqualified 'real')."""
    return {"execution_data_kind": {"value": kind, "scope": "identifies the execution store/job kind (executable_skills.data_kind), not the natural origin of the task input/data"}, "data_kind": kind,
            "task_evidence_class": _unknown("no bound declaration of the task input/data class is recorded for this task (canonical jobs do not carry one)"),
            "evidence_class": EVIDENCE_CLASS.get(kind, kind) if kind != "real" else UNKNOWN_TASK_CLASS}


def _restrict(rec, value, decl):
    """Narrow only: a backed declaration may mark a task controlled/synthetic/fixture; it can never certify natural or upgrade an execution-store class."""
    rec["task_evidence_class"] = {"value": value, "source": "hash-backed restriction declaration", "restricts_only": True, "declaration": decl}
    if rec["execution_data_kind"]["value"] == "real": rec["evidence_class"] = value


class _Ctx:
    """One read-only observation session: the store view plus lazily parsed jsonl ledgers and native-invocation index."""
    def __init__(self, root):
        self.root = Path(root.root if hasattr(root, "db") else root)
        self.s = ES.ReadOnlyStore(self.root)
        self.dedup = {"usage_rows": 0, "usage_observations": 0, "invocations": 0}
        self.conflicts = []
        self._rows = self._obs = self._native = self._skill_inv = None

    def close(self): self.s.close()

    # ---- independent hash checks (the Store's own helpers are not trusted to report WHY something failed)
    def artifact(self, ref, role, bearing, sink, required=False):
        """required=True records an absent ref explicitly (status `absent`) instead of letting it vanish from the evidence list."""
        st, doc = "invalid", None
        if isinstance(ref, str) and _REF.fullmatch(ref):
            p = self.root / ref
            try:
                if p.is_symlink(): st = "refused_symlink"
                elif not p.is_file(): st = "missing"
                else:
                    data = p.read_bytes()
                    if hashlib.sha256(data).hexdigest() != p.stem: st = "tampered"
                    else: st, doc = "ok", json.loads(data)
            except (OSError, ValueError):
                st = "unreadable"
        elif ref is None:
            st = "absent"
        if ref is not None or required:
            sink.append({"role": role, "ref": ref, "status": st, "outcome_bearing": bool(bearing)})
        if st == "ok" and required and not isinstance(doc, dict): st, doc, sink[-1]["status"] = "invalid", None, "invalid"  # a required record must be an object
        return doc, st

    def file(self, path, sha, role, bearing, sink):
        low, norm = str(path).lower().replace("\\", "/"), None
        if any(m in low for m in _PROTECTED): st = "not_opened_protected_path"
        else:
            try:
                p = Path(path)
                if not p.is_file(): st = "missing"
                elif sha is None: st = "present_unhashed"
                elif p.stat().st_size > MAX_FILE_HASH_BYTES: st = "not_checked_too_large"
                else:
                    data, want = p.read_bytes(), str(sha).lower()
                    if hashlib.sha256(data).hexdigest() == want: st = "ok"
                    elif b"\r\n" in data and hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() == want: st, norm = "ok", "crlf_to_lf"  # text written on Windows, hashed as logical text
                    else: st = "tampered"
            except OSError:
                st = "unreadable"
        sink.append(dict({"role": role, "path": str(path), "expected_sha256": sha, "status": st, "outcome_bearing": bool(bearing)}, **({"hash_basis": norm} if norm else {})))
        return st

    # ---- ledgers, deduplicated by identity: identical repeats count once; same identity with different content is a conflict, never summed
    def _jsonl(self, name):
        p = self.root / name
        out = []
        if p.is_file():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try: out.append(json.loads(line))
                except ValueError: out.append({"_malformed": True})
        return out

    def usage_rows(self, task_id):
        if self._rows is None:
            self._rows, seen = {}, {}
            for r in self._jsonl("workorder-usage.jsonl"):
                if not isinstance(r, dict) or "task_id" not in r: continue
                ident = r.get("observation_ref") or _sha({k: v for k, v in r.items() if k not in ("seq", "prev_sha256")})
                body = {k: v for k, v in r.items() if k not in ("seq", "prev_sha256")}
                if ident in seen:
                    if seen[ident] == body: self.dedup["usage_rows"] += 1
                    else: self.conflicts.append({"kind": "usage_row_identity_conflict", "identity": ident})
                    continue
                seen[ident] = body
                self._rows.setdefault(r["task_id"], []).append(r)
        return self._rows.get(task_id, [])

    def observations(self, invocation_id):
        if self._obs is None:
            self._obs, seen = {}, {}
            for r in self._jsonl("usage-ledger.jsonl"):
                o = r.get("observation") if isinstance(r, dict) else None
                if not isinstance(o, dict): continue
                ident = o.get("observation_id") or _sha(o)
                if ident in seen:
                    if seen[ident] == o: self.dedup["usage_observations"] += 1
                    else: self.conflicts.append({"kind": "usage_observation_identity_conflict", "identity": ident})
                    continue
                seen[ident] = o
                self._obs.setdefault(o.get("invocation_id"), []).append(o)
        return self._obs.get(invocation_id, [])

    def native(self, task_id):
        if self._native is None:
            self._native, seen = {}, {}
            for prefix, kind in (("harness/inv/", "native_harness"), ("body/inv/", "body_adapter")):
                for k in self.s.keys(prefix):
                    r = self.s.get(k)
                    if not isinstance(r, dict): continue
                    iid = r.get("invocation_id") or k.rsplit("/", 1)[-1]
                    jk = r.get("job_key")
                    tid = r.get("task_id") or (_base(str(jk).rsplit("/", 1)[-1]) if jk else str(r.get("operation_id") or "").split("/")[0])
                    n = {"kind": kind, "invocation_id": iid, "task_id": tid, "operation_id": r.get("operation_id"), "state": r.get("state") or r.get("outcome"), "route": r.get("route"),
                         "provider": (r.get("host_request") or {}).get("provider"), "execution_owner": r.get("execution_owner"), "requirement_revision": r.get("requirement_revision"),
                         "request_ref": r.get("request_ref"), "result_ref": r.get("result_ref"), "result_status": r.get("result_status"), "digest": _sha(r)}
                    if iid in seen:
                        if seen[iid]["digest"] == n["digest"]: self.dedup["invocations"] += 1
                        else: self.conflicts.append({"kind": "invocation_identity_conflict", "identity": iid})
                        continue
                    seen[iid] = n
                    self._native.setdefault(tid, []).append(n)
        return self._native.get(task_id, [])

    def skill_invocations(self, task_id):
        if self._skill_inv is None:
            self._skill_inv = {}
            for k in self.s.keys(ES.K_INV):
                r = self.s.get(k)
                if isinstance(r, dict) and r.get("job_id"): self._skill_inv.setdefault(_base(r["job_id"]), []).append(r)
        return self._skill_inv.get(task_id, [])


# ---------------------------------------------------------------- usage per attempt
def _lease_usage(ctx, rid, source):
    l = ctx.s.get("resources/lease/" + str(rid)) if rid else None
    if not isinstance(l, dict): return {"status": "unknown", "reason": f"lease {rid} is not in the Store"}, None
    if l.get("state") != "SETTLED" or not isinstance(l.get("settled_usage"), dict):
        return {"status": "unknown", "reason": f"lease {rid} is {l.get('state')}: usage not settled (the reservation is not a measurement)", "lease": rid}, l
    u = l["settled_usage"]
    return {"status": "known", "calls": 1, "in": u.get("in"), "out": u.get("out"), "active_s": u.get("active_s"), "source": source, "lease": rid, "outcome": l.get("outcome")}, l


def _obs_usage(ctx, invocation_id):
    obs = ctx.observations(invocation_id)
    if not obs: return {"status": "unknown", "reason": "no usage observation was recorded for this native invocation"}
    o = obs[0]
    if o.get("added_to_gateway"): return {"status": "included_in_gateway", "reason": "already counted by the gateway lease; not added twice", "observation_id": o.get("observation_id")}
    f = o.get("fields") or {}
    if o.get("mode") != "per_request" or not isinstance(f.get("input_total"), int) or not isinstance(f.get("output_total", f.get("output")), int):
        return {"status": "unknown", "reason": "native usage unknown/not per-request: " + ",".join(o.get("issues") or ["fields_absent"]), "observation_id": o.get("observation_id")}
    return {"status": "known", "calls": 1, "in": f["input_total"], "out": f.get("output_total", f.get("output")), "active_s": None, "source": "usage-ledger observation " + str(o.get("observation_id")), "native": True}


def _effort(items):
    """Sum only what was measured. A field with no measured attempt is null (never 0); unknown attempts stay visible as lower-bound evidence."""
    model = [u for u in items if u["status"] not in ("not_model_step", "included_in_gateway", "counted_via_native_invocation")]
    out = {"model_attempts": len(model), "unknown_attempts": sum(1 for u in model if u["status"] != "known"),
           "included_in_gateway": sum(1 for u in items if u["status"] == "included_in_gateway")}
    for f in _EFFORT:
        vals = [u[f] for u in model if u["status"] == "known" and isinstance(u.get(f), (int, float))]
        miss = sum(1 for u in model if not (u["status"] == "known" and isinstance(u.get(f), (int, float))))
        out[f] = {"value": round(sum(vals), 6) if vals else None, "known_attempts": len(vals), "unknown_attempts": miss}
    out["complete"] = bool(model) and out["unknown_attempts"] == 0 and all(out[f]["unknown_attempts"] == 0 for f in _EFFORT)
    return out


# ---------------------------------------------------------------- source jobs
def _step_outcome(kind, rc):
    rc = rc or {}
    if kind == "apply": return "rejected" if rc.get("rejected") else "applied"
    if kind == "check":
        return "passed" if rc.get("passed") is True else "failed:" + str((rc.get("diagnostic") or {}).get("kind") or "unknown") if rc.get("passed") is False else "unknown"
    if kind == "behavior": return "passed" if rc.get("passed") is True else "failed" if rc.get("passed") is False else "unknown"
    if kind == "propose": return "finish:" + str(rc.get("finish"))
    return "done"


def _step(ctx, name, st, superseded, refs, extra=None, native_ops=()):
    m = _STEP.match(name)
    kind, n = (m.group(1), int(m.group(2))) if m else (name, None)
    rc = st.get("receipt") if isinstance(st.get("receipt"), dict) else {}
    usage = {"status": "not_model_step"}
    lease = None
    if kind == "propose" or rc.get("lease"):
        rid = rc.get("lease") or ctx.s.get("resources/ops/" + str(st.get("op_key")))
        if not rid and name in native_ops and not superseded: usage = {"status": "counted_via_native_invocation", "reason": "this step ran as a native invocation whose own usage entry is counted once"}
        else: usage, lease = _lease_usage(ctx, rid, f"gateway lease via {st.get('op_key')}")
    for c in rc.get("checks") or []:
        if isinstance(c, dict) and c.get("log"): ctx.file(c["log"], c.get("log_sha256"), f"check_log:{c.get('name')}", False, refs)
    for r in ("packet_ref", "reply_ref"):
        if rc.get(r): ctx.artifact(rc[r], f"{kind}:{r}", False, refs)
    if kind == "deliver":
        for r in ("evidence_ref", "manifest_ref"):
            if rc.get(r): ctx.artifact(rc[r], "deliver:" + r, r == "evidence_ref", refs)
        if rc.get("patch"): ctx.file(rc["patch"], rc.get("patch_sha256"), "deliver:patch", False, refs)
    out = {"name": name, "kind": kind, "attempt": n, "op_key": st.get("op_key"), "state": st.get("state"), "tries": st.get("tries"), "superseded": superseded,
           "outcome": _step_outcome(kind, rc), "receipt_sha256": _sha(rc) if rc else None, "usage": usage,
           "tool_seconds": round(sum(c.get("duration_s") or 0 for c in rc.get("checks") or [] if isinstance(c, dict)), 3) if rc.get("checks") else None}
    if lease: out["lease_reserved"] = {"in": lease.get("in"), "out": lease.get("out"), "timeout_s": lease.get("timeout_s"), "category": lease.get("category"), "fixture": lease.get("fixture")}
    if packet := rc.get("packet_sha256"): out["packet_sha256"] = packet
    if extra: out.update(extra)
    return out


def _content_hash(v):
    v = str(v).lower() if isinstance(v, str) else None
    return v if v and _HEX.fullmatch(v) else None


def _input_fingerprints(j, contract):
    """-> (provenance, content_hashes). `provenance` keeps repo/path/name for display; lineage links use ONLY `content_hashes` (sha256 of the input bytes, plus a stacked base patch), so the same
    bytes copied to another repository, path or filename -- or arriving through a work order's input_manifest -- are one source."""
    repo = str((contract.get("repository") or {}).get("path") or "").replace("\\", "/").lower()
    fps, hashes, steps = set(), set(), j.get("steps") or {}
    prep = (steps.get("prepare") or {}).get("receipt") or {}
    for f, v in (prep.get("files") or {}).items() if isinstance(prep.get("files"), dict) else []:
        sha = v if isinstance(v, str) else (v or {}).get("sha256") if isinstance(v, dict) else None
        if sha: fps.add(f"in:{repo}:{f}:{sha}")
        if _content_hash(sha): hashes.add(_content_hash(sha))
    if _content_hash(prep.get("base_patch")): hashes.add(_content_hash(prep["base_patch"]))
    firsts = {}
    for name in sorted((k for k in steps if k.startswith("apply#")), key=lambda k: int(k[6:])):
        for f, v in (((steps[name].get("planned") or {}).get("pre")) or {}).items(): firsts.setdefault(f, v)
        for f, v in (((steps[name].get("receipt") or {}).get("files")) or {}).items():
            if isinstance(v, dict) and v.get("pre"): firsts.setdefault(f, v["pre"])
    fps |= {f"in:{repo}:{f}:{sha}" for f, sha in firsts.items()}
    hashes |= {h for h in map(_content_hash, firsts.values()) if h}
    return sorted(fps), sorted(hashes)


def _ancestors(tid, j, contract):
    anc = set(contract.get("after_jobs") or [])
    bp = contract.get("base_patch")
    if isinstance(bp, dict) and bp.get("from_job"): anc.add(bp["from_job"])
    anc |= set(_ID.findall(str(contract.get("objective") or "") + " " + str(j.get("objective") or "")))
    return sorted(a for a in anc if a != tid and isinstance(a, str))


def _source_tool_checker(contract, contract_ok, j):
    """Source-job version identities, only where the canonical records expose them. Names are returned separately and are never presented as versions.
    tool: an executable inside the checked-out tree (`{work}/...`) is pinned by the prepare receipt's pinned revision/tree/baseline; any other executable has no recorded hash -> null + reason.
    checker: the verified contract artifact digest plus digests of its check and behavior definitions (argv/env/timeouts/patterns); unverified contract -> null + reason."""
    checks = [c for c in contract.get("checks") or [] if isinstance(c, dict)]
    names = {"tool_names": sorted({str(c["argv"][0]) for c in checks if c.get("argv")}), "checker_names": [c.get("name") for c in checks]}
    prep = ((j.get("steps") or {}).get("prepare") or {}).get("receipt") or {}
    pin = {k: prep.get(k) for k in ("revision", "tree", "baseline_sha256", "base_patch") if prep.get(k)}
    in_tree = sorted(n for n in names["tool_names"] if n.replace("\\", "/").startswith("{work}/"))
    outside = sorted(set(names["tool_names"]) - set(in_tree))
    tool = _known({"in_tree_tools": in_tree, "pinned_by": pin, "unpinned_executables": outside}, "prepare receipt (recorded pinned revision/tree; not re-derived here)") if in_tree and pin else         _unknown("the contract artifact is absent or did not verify, so its check tools are unknown" if not contract_ok else
                 "no executable/code/descriptor pin is recorded for the check tools" + (f" (unpinned executables: {outside})" if outside else "") if checks else "the contract declares no check tools")
    chk = _known({"contract_sha256": contract_ok, "checks_sha256": _sha(checks), "behavior_sha256": _sha(contract["behavior"]) if contract.get("behavior") else None}, "verified contract digest + its check/behavior definitions")         if contract_ok and checks else _unknown("the contract artifact is absent or did not verify, so its check definitions are not a pinned identity" if not contract_ok else "no checks in the contract")
    return names, tool, chk


def _source_outcome(ctx, tid, j, ep, invoked, refs):
    root = ctx.root
    bearing_bad = [r for r in refs if r["outcome_bearing"] and r["status"] not in ("ok", "absent")]
    absent = [r for r in refs if r["outcome_bearing"] and r["status"] == "absent"]
    ge = ES.grounded_episode(root, tid, readonly=True)
    gf = {"ok": False} if ge["ok"] else ES.grounded_failure(root, tid, readonly=True)
    state, oc = j.get("state"), j.get("outcome")
    skill_label, why = None, "no skill was invoked for this job" if not invoked else "no grounded verdict"
    if bearing_bad:
        cls, basis = "evidence_unverified", "outcome-bearing evidence is " + ",".join(sorted({r["status"] for r in bearing_bad})) + ": " + ",".join(r["role"] for r in bearing_bad)
        why = basis
    elif absent:  # no contract/requirement evidence: nothing can be labelled, and the Store's own NO_CONTRACT fall-through must not turn it into a grounded failure
        cls, basis = "unresolved", "required evidence is absent from the record: " + ",".join(r["role"] for r in absent) + f" (job state {state}/{oc}); incomplete, not a verdict"
        why = "no contract/requirement evidence: no skill-applicability label"
    elif ge["ok"]:
        cls, basis = "verified", "grounded_episode: source job, passed steps/checks, readable delivery evidence" + (" and accepted visual check" if ge.get("visual_required") else "")
        skill_label, why = (1, "grounded verified execution") if invoked else (None, why)
    elif ge.get("state") == "AWAITING_CHECK":
        cls, basis, why = "awaiting_check", ge["why"], "unresolved: required check not yet accepted"
    elif gf.get("ok"):
        cls, basis = "failed_with_grounded_cause", f"grounded_failure {gf['kind']}"
        if invoked and gf["kind"] in ES.SKILL_FAULT: skill_label, why = 0, "executed skill fault a check/behaviour/visual receipt vouches for"
        else: why = "failure is not a skill fault" if invoked else why
    else:
        try: fc = ES._classify(root, ep or {"job_id": tid, "outcome": oc or state}, j)[0]
        except Exception: fc = None
        if state in ES.SOURCE_FAILURE_STATES or oc in ES.SOURCE_FAILURE_STATES or fc in ES.INFRA:
            cls, basis, why = "infrastructure_failure", f"{state}/{oc} failure_class={fc}: the run did not test the skill", "infrastructure failure is never a skill-applicability negative"
        elif state in ("QUEUED", "RUNNING", "AWAITING_CHECK"): cls, basis = "unfinished", f"job is {state}"
        else: cls, basis = "unresolved", ge.get("why") or gf.get("why") or "no grounded verdict"
    return {"class": cls, "basis": basis, "job_state": state, "job_outcome": oc, "skill_applicability_label": skill_label, "label_note": why, "grounding": {"episode": ge.get("state"), "failure": gf.get("kind")}}, ge


def _source_record(ctx, tid, ann):
    s = ctx.s
    j = s.get(ES.SRC_JOB + tid)
    if not isinstance(j, dict): return None, "no source job record " + tid
    refs = []
    contract, _ = ctx.artifact(j.get("contract_ref"), "contract", True, refs, required=True)
    contract = contract if isinstance(contract, dict) else {}
    for r in ("evidence_ref", "manifest_ref"):
        if (j.get("artifact_refs") or {}).get(r): ctx.artifact(j["artifact_refs"][r], "job:" + r, r == "evidence_ref", refs)
    vis = (j.get("visual") or {}).get("receipt_ref") or ((j.get("episode") or {}).get("provenance") or {}).get("visual_receipt", {}).get("ref")
    if vis: ctx.artifact(vis, "visual_receipt", True, refs)
    ep = j.get("episode") if isinstance(j.get("episode"), dict) else {}
    prov = ep.get("provenance") or {}
    invoked = (j.get("skills") or {}).get("invoked")
    nops = {str(n["operation_id"]).rsplit("/", 1)[-1] for n in ctx.native(tid) if n.get("operation_id") and n["state"] != "SUPERSEDED"}
    steps = [_step(ctx, n, st, False, refs, native_ops=nops) for n, st in sorted((j.get("steps") or {}).items(), key=lambda kv: (int((_STEP.match(kv[0]) or [0, 0, 0])[2] or 0), kv[0]))]
    steps += [_step(ctx, x["name"], x["step"], True, refs, {"superseded_reason": x.get("reason"), "superseded_at": x.get("at")}) for x in j.get("superseded_steps") or []]
    attempts = {}
    for st in steps:
        if st["attempt"] is not None: attempts.setdefault(st["attempt"], []).append(st)
    attempt_list = [{"attempt": n, "steps": v, "superseded_steps": sum(1 for x in v if x["superseded"]),
                     "rejected": any(x["kind"] == "apply" and x["outcome"] == "rejected" for x in v), "ended_in": next((x["outcome"] for x in reversed(v) if x["kind"] == "check"), None)}
                    for n, v in sorted(attempts.items())]
    episodes = [{"episode_key": k, "outcome": (s.get(k) or {}).get("outcome"), "failure_class": (s.get(k) or {}).get("failure_class")} for k in s.keys(ES.SRC_EPI + tid) if _base(k[len(ES.SRC_EPI):]) == tid]
    corrections = [{"kind": (s.get(k) or {}).get("kind"), "by": (s.get(k) or {}).get("by"), "at": (s.get(k) or {}).get("at")} for k in s.keys("source/correction/" + tid)]
    native = []
    for n in ctx.native(tid):
        ctx.artifact(n["request_ref"], "native:request", False, refs); ctx.artifact(n["result_ref"], "native:result", False, refs)
        native.append(dict(n, superseded=n["state"] == "SUPERSEDED", usage=_obs_usage(ctx, n["invocation_id"])))
    outcome, ge = _source_outcome(ctx, tid, j, ep, invoked, refs)
    kind = ES.data_kind(ctx.root, prov, tid, readonly=True)
    inv_rows = ctx.skill_invocations(tid)
    fam = ann.get("task_family")
    family = _known(prov.get("task_family") or ep.get("task_family"), "episode") if (prov.get("task_family") or ep.get("task_family")) else _unknown("no task_family recorded on the episode")
    if family["value"] is None and invoked:
        try: family = _known(ES.get_skill(ctx.root, invoked, readonly=True)[0].get("task_family"), f"skill {invoked}")
        except Exception: pass
    if family["value"] is None and ep.get("repository") and ep.get("objective"): family = _known(ES._family(ep), "derived from the episode objective (skill family rule)")
    model = prov.get("model")
    leases = sorted({u["lease"] for st in steps for u in [st["usage"]] if u.get("lease")})
    all_usage = [st["usage"] for st in steps] + [n["usage"] for n in native]
    eff = _effort(all_usage)
    rep = j.get("usage")
    eff["reported_by_job"] = rep if isinstance(rep, dict) else None
    sums = {f: eff[f]["value"] for f in _EFFORT}
    eff["consistent_with_job_report"] = None if not (eff["complete"] and isinstance(rep, dict)) else all(abs((sums[f] or 0) - (rep.get(f) or 0)) < 1e-6 for f in _EFFORT)
    cok = Path(j["contract_ref"]).stem if j.get("contract_ref") and any(r["role"] == "contract" and r["status"] == "ok" for r in refs) else None
    tn, tool_v, checker_v = _source_tool_checker(contract, cok, j)
    rec = {
        "task_id": tid, "task_kind": "source_job", "task_family": family,
        "requirement": {"identity": _val(Path(j["contract_ref"]).stem if j.get("contract_ref") and any(r["role"] == "contract" and r["status"] == "ok" for r in refs) else None, "contract artifact digest", "contract unreadable or digest does not verify"),
                        "contract_ref": j.get("contract_ref"), "revision": _val(j.get("requirement_revision"), "job record", "record predates requirement revisions")},
        "lineage_raw": dict(zip(("input_fingerprints", "input_content_hashes"), _input_fingerprints(j, contract)), declared_split_group=j.get("source_group") or contract.get("source_group"),
                            ancestors=_ancestors(tid, j, contract), campaign_id=j.get("campaign_id")),
        **_class_fields(kind),
        "actual_runtime": {"route": _val(", ".join(sorted({n["route"] for n in native if n.get("route")})) or ("local gateway (m2_model.source_call)" if leases else None), "attempt leases/native invocations", "no lease or native invocation recorded"),
                           "model": _val(model, "episode.provenance.model", "model identity is not recorded for this job"), "providers": sorted({n["provider"] for n in native if n.get("provider")}) or None,
                           "workflow": _val(prov.get("workflow"), "episode.provenance.workflow", "not recorded")},
        "versions": {"prompt": _val(sorted({st["packet_sha256"] for st in steps if st.get("packet_sha256")}), "packet receipts (content digests)", "no packet receipt"),
                     "workflow": _val(prov.get("workflow"), "episode.provenance.workflow", "no workflow version identity is recorded (name only where present)"),
                     "retrieval": _val({"skills": j.get("skills"), "invocations": [{"inv_id": r.get("inv_id"), "skill_version": r.get("version"), "prior_score": (r.get("features") or {}).get("prior_score")} for r in inv_rows]}, "job.skills + skill invocations", "no retrieval recorded"),
                     "tool": tool_v, "tool_names": _val(tn["tool_names"], "contract.checks argv[0] (names only; not a version)", "no check tools in the contract"),
                     "checker": checker_v, "checker_names": _val(tn["checker_names"], "contract.checks names (names only; not a version)", "no checks in the contract"),
                     "skill": _val({"skill_id": invoked, "versions": sorted({r.get("version") for r in inv_rows if r.get("version") is not None})} if invoked else None, "job.skills + skill invocation", "no skill invoked")},
        "machine_demand": _demand(ctx, leases),
        "operating_conditions": {"lease_categories": sorted({st["lease_reserved"]["category"] for st in steps if st.get("lease_reserved") and st["lease_reserved"].get("category")}) or None,
                                 "fixture_lease": None if not any(st.get("lease_reserved") for st in steps) else any(bool(st["lease_reserved"].get("fixture")) for st in steps if st.get("lease_reserved")),
                                 "background": j.get("background"), "machine_load": _unknown("no machine-load/thermal/queue telemetry is attached to the task record")},
        "attempts": attempt_list, "job_steps": [st for st in steps if st["attempt"] is None], "native_invocations": native, "episodes": episodes, "corrections": corrections, "skill_invocations": [{"inv_id": r.get("inv_id"), "recorded_state": r.get("state"), "resolved_from": "canonical source job receipts, not this row"} for r in inv_rows],
        "outcome": outcome, "total_effort": eff, "refs": refs, "unchosen_alternatives": _ALTERNATIVES,
    }
    return rec, None


def _demand(ctx, leases):
    ls = [ctx.s.get("resources/lease/" + r) for r in leases]
    ls = [l for l in ls if isinstance(l, dict)]
    if not ls: return _unknown("no lease records for this task")
    return _known({"reserved_in": sum(l.get("in") or 0 for l in ls), "reserved_out": sum(l.get("out") or 0 for l in ls), "max_timeout_s": max(l.get("timeout_s") or 0 for l in ls), "leases": len(ls)}, "gateway leases (reservations, not measurements)")


# ---------------------------------------------------------------- work-order task total effort
_TOL = 0.005  # seconds: job active_s is a float sum of 3-decimal measurements
_REPORT = (("model_calls", "calls"), ("input_tokens", "in"), ("output_tokens", "out"), ("active_s", "active_s"))


def _pairs(rows, kind):
    """Multiset of (input, output) token pairs from an independent log; rows with no usable measurement are counted separately (a request that cannot be reconciled)."""
    got, bad = Counter(), 0
    for r in rows:
        if not isinstance(r, dict) or r.get("kind") == "reservation": continue
        u = r.get("usage") if kind == "model_calls" else r
        a, b = (u or {}).get("prompt_tokens" if kind == "model_calls" else "fresh_input_tokens"), (u or {}).get("completion_tokens" if kind == "model_calls" else "output_tokens")
        if isinstance(a, int) and isinstance(b, int) and (kind == "model_calls" or r.get("measured") is True): got[(a, b)] += 1
        else: bad += 1
    return got, bad


def _corroborate(ctx, tid, lease_pairs, comparable):
    """Independent logs beside the work order (output/workorders/<id>/model): model_calls.jsonl (one row per request) and usage-ledger.jsonl (measured rows). They corroborate, never add: the
    lease is the identity of a call, so a request seen in the lease, the composition record and these logs is one call. Absent logs -> unavailable (not a conflict)."""
    d, out = ctx.root / "output" / "workorders" / tid / "model", {}
    for name, kind in (("model_calls.jsonl", "model_calls"), ("usage-ledger.jsonl", "ledger")):
        p = d / name
        if not p.is_file(): out[kind] = {"status": "unavailable", "reason": f"{name} not present for this task"}; continue
        rows = []
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try: rows.append(json.loads(line))
            except ValueError: rows.append(None)
        got, bad = _pairs(rows, kind)
        if not comparable: out[kind] = {"status": "not_compared", "reason": "some composition call has no settled lease measurement", "measured_rows": sum(got.values()), "unusable_rows": bad}
        else: out[kind] = {"status": "match" if got == lease_pairs and not bad else "mismatch", "measured_rows": sum(got.values()), "unusable_rows": bad, "lease_calls": sum(lease_pairs.values())}
    return out


def _composition_items(ctx, tid, j, refs):
    """Model calls made by composition (choose/check/research decisions). Identity = the settled lease: composition.calls[*].lease and resources/ops/<id>:composition:* -> lease are the same call and
    count ONCE; a composition op that composition.calls does not list (prior generation, interrupted) is kept as an extra component, never dropped. Every settled lease counts, including
    invalid_response/truncated ones that consumed tokens. A reservation is not a measurement: unsettled leases stay unknown."""
    comp = j.get("composition") if isinstance(j.get("composition"), dict) else {}
    calls = comp.get("calls") if isinstance(comp.get("calls"), dict) else {}
    items, seen, conflicts, dups = [], {}, [], 0
    for key, c in sorted(calls.items()):
        if not isinstance(c, dict): items.append({"status": "unknown", "reason": f"composition call {key} is not a record", "call": key}); continue
        for r in ("request_ref", "raw_ref", "reply_ref"):
            if c.get(r): ctx.artifact(c[r], f"composition:{key[:48]}:{r}", False, refs)
        rid = c.get("lease") or ctx.s.get(f"resources/ops/{tid}:composition:{key}:{c.get('generation', 0)}")
        if rid in seen: dups += 1; continue  # one lease referenced twice is one call
        if not rid: items.append({"status": "unknown", "reason": f"composition call {key} ({c.get('state')}) records no lease: its usage was never measured", "call": key, "call_state": c.get("state")}); continue
        u, _ = _lease_usage(ctx, rid, f"composition call {key[:48]} via lease")
        it = dict(u, call=key, call_state=c.get("state"), via="composition.calls")
        cu = c.get("usage") if isinstance(c.get("usage"), dict) else None
        if u["status"] == "known" and cu and (cu.get("prompt_tokens"), cu.get("completion_tokens")) != (u["in"], u["out"]):
            conflicts.append({"kind": "call_usage_differs_from_lease", "call": key, "lease": rid, "call_usage": [cu.get("prompt_tokens"), cu.get("completion_tokens")], "lease_usage": [u["in"], u["out"]]})
        seen[rid] = it; items.append(it)
    for k in ctx.s.keys(f"resources/ops/{tid}:composition:"):
        rid = ctx.s.get(k)
        if isinstance(rid, str) and rid in seen: dups += 1; continue
        if isinstance(rid, str):
            u, _ = _lease_usage(ctx, rid, "composition op lease not listed in composition.calls")
            it = dict(u, call=k.split(":composition:", 1)[-1], call_state=None, via="resources/ops only"); seen[rid] = it; items.append(it)
            conflicts.append({"kind": "composition_op_not_in_calls", "op": k, "lease": rid})
    lp = Counter((it["in"], it["out"]) for it in items if it["status"] == "known")
    comparable = bool(items) and all(it["status"] == "known" for it in items)
    return items, {"calls": len(items), "dedup_same_lease": dups, "conflicts": conflicts, "corroboration": _corroborate(ctx, tid, lp, comparable) if items else {"status": "no_composition_calls"}}, comp


def _workorder_effort(ctx, tid, j, usage_items, native_usage, refs):
    """Task total for a work order = tool-step rows + composition gateway calls (+ native). It is reconciled against the job's own reported aggregate, which is kept as an UPPER aggregate and never
    added: components that do not reproduce the aggregate are listed as missing coverage and the total is NOT complete. Native usage that is unknown stays unknown whatever the job reports."""
    citems, cmeta, comp = _composition_items(ctx, tid, j, refs)
    eff = _effort(usage_items + citems + native_usage)
    rep = j.get("usage") if isinstance(j.get("usage"), dict) and j.get("usage") else None
    miss, recon = [], {}
    if rep is None: miss.append({"field": "all", "reason": "the job records no aggregate usage to reconcile against: completeness cannot be established"})
    for rf, f in _REPORT:
        g, unk, r = eff[f]["value"], eff[f]["unknown_attempts"], (rep or {}).get(rf)
        if rep is None or not isinstance(r, (int, float)): recon[f] = {"grounded": g, "reported_by_job": r, "status": "no_job_report"}; continue
        tol = _TOL if f == "active_s" else 0
        st = "lower_bound_unknown_components" if unk else "match" if abs((g or 0) - r) <= tol else "grounded_below_reported" if (g or 0) < r else "grounded_above_reported"
        recon[f] = {"grounded": g, "reported_by_job": r, "status": st, **({"unattributed": round(r - (g or 0), 6)} if st == "grounded_below_reported" else {})}
        if st != "match": miss.append({"field": f, "status": st, "grounded": g, "reported_by_job": r, "reason": "components do not reproduce the job's reported total" + ("; the remainder is not individually recorded" if st == "grounded_below_reported" else "")})
    cu = comp.get("usage") if isinstance(comp.get("usage"), dict) else {}
    if cu.get("source_reads"): miss.append({"field": "source_reads", "count": cu["source_reads"], "reason": "elapsed time of composition source reads feeds the job's active_s but is not itemised per read"})
    if isinstance((rep or {}).get("cached_tokens"), (int, float)) and rep["cached_tokens"] > sum(u.get("cached_read") or 0 for u in usage_items if isinstance(u, dict)): miss.append({"field": "cached_tokens", "reason": "reported cached tokens exceed the individually recorded cache reads"})
    for c in cmeta["conflicts"]: miss.append({"field": "composition", "reason": c["kind"], "detail": c})
    for k, v in cmeta.get("corroboration", {}).items():
        if isinstance(v, dict) and v.get("status") == "mismatch": miss.append({"field": "composition", "reason": f"independent {k} log does not reproduce the lease measurements", "detail": v})
    eff["complete"] = bool(eff["complete"]) and not miss
    eff["components"] = {"tool_step_rows": len(usage_items), "composition_gateway_calls": cmeta["calls"], "native_invocations": len(native_usage), "composition": cmeta,
                         "composition_calls": [{k: v for k, v in it.items() if k != "source"} for it in citems]}
    eff["reported_by_job"] = j.get("usage")
    eff["upper_aggregates"] = {"job_usage": j.get("usage"), "composition_usage": cu or None, "note": "retained beside the grounded components for comparison; never added to them"}
    eff["reconciliation"], eff["missing_coverage"] = recon, miss
    return eff


# ---------------------------------------------------------------- work orders
def _accepted_proof(tid, si, ai, step, a, obs, pkt):
    """What the canonical schema actually records for an ACCEPTED attempt: an immutable observation artifact {artifact, ok, facts} whose `artifact` is the step's accepted output (a member of the
    step's output_manifest), the content-addressed packet {packet.attempt, packet.artifact, compiled.task_id}, and the attempt/step operation id. `missing` = the schema field is absent (incomplete
    record -> unresolved, never a failure); `mismatched` = present but not binding to this attempt (foreign/tampered -> evidence_unverified). Unreadable/tampered refs are reported by the ref check."""
    miss, bad, acc = [], [], step.get("accepted")
    man = step.get("output_manifest")
    if not acc: miss.append("step records no accepted output path")
    if not isinstance(man, dict) or not man: miss.append("step records no output manifest")
    elif acc and os.path.basename(str(acc)) not in man: bad.append("accepted output is not in the output manifest")
    if not a.get("observation_ref"): miss.append("accepted attempt records no observation_ref")
    elif isinstance(obs, dict):
        if obs.get("ok") is not True: bad.append("accepted observation is not ok")
        if acc and _norm(obs.get("artifact")) != _norm(acc): bad.append("observation names a different output than the step's accepted output")
        if a.get("observation") is not None and a["observation"] != obs: bad.append("record's embedded observation differs from the immutable observation artifact")
    elif obs is not None: bad.append("observation artifact is not an object")
    if a.get("artifact") and acc and _norm(a["artifact"]) != _norm(acc): bad.append("attempt artifact is not the step's accepted output")
    if a.get("operation_id") and step.get("operation_id") and a["operation_id"] != step["operation_id"]: bad.append("attempt operation id differs from the step's")
    if not a.get("packet_ref"): miss.append("accepted attempt records no packet_ref")
    elif isinstance(pkt, dict):
        p, c = pkt.get("packet") if isinstance(pkt.get("packet"), dict) else {}, pkt.get("compiled") if isinstance(pkt.get("compiled"), dict) else {}
        if p.get("attempt") != ai + 1: bad.append("packet is for a different attempt")
        if acc and _norm(p.get("artifact")) != _norm(acc): bad.append("packet is for a different output")
        if c.get("task_id") != tid: bad.append("packet belongs to a different task")
    elif pkt is not None: bad.append("packet artifact is not an object")
    return {"step": si + 1, "attempt": ai + 1, "observation_ref": a.get("observation_ref"), "packet_ref": a.get("packet_ref"), "missing": miss, "mismatched": bad,
            "verified": not miss and not bad and isinstance(obs, dict) and isinstance(pkt, dict)}


def _tool_identity(ctx, j, definition, refs):
    """Pinned tool identity where the canonical records expose it: the job's tool projection (descriptor/semantics/source pins) and the definition registry pins for registry capabilities.
    Capabilities with nothing pinned are listed by name only and flagged unpinned; a checker identity (verify argv + its pins) is reported only where one is exposed."""
    caps = sorted({st.get("capability") for st in j.get("steps") or [] if st.get("capability")})
    tools = j.get("tools") if isinstance(j.get("tools"), dict) else {}
    proj = ctx.artifact(tools["projection_ref"], "tools:projection", False, refs)[0] if tools.get("projection_ref") else None
    descs = proj.get("descriptors") if isinstance(proj, dict) and isinstance(proj.get("descriptors"), dict) else {}
    reg = definition.get("registry") if isinstance(definition.get("registry"), dict) else {}
    rcaps, pins = reg.get("capabilities") or {}, reg.get("pins") or {}
    ident, checker, unpinned = {}, {}, []
    for cap in caps:
        e, d, rc = {}, descs.get(cap), rcaps.get(cap)
        if isinstance(d, dict):
            e.update({k: d.get(k) for k in ("descriptor_sha256", "semantics_sha256", "source") if d.get(k)}, **({"source_pins": d["source_pins"]} if d.get("source_pins") else {}))
            if d.get("verify"): checker[cap] = {"verify": d["verify"], "source": "tool projection descriptor"}
        if isinstance(rc, dict):
            argv = [x for v in (rc.get("actions") or {}).values() if isinstance(v, list) for x in v] + [x for x in rc.get("verify") or []]
            pinned = {x: pins[x] for x in dict.fromkeys(argv) if x in pins}
            if pinned: e["registry_pins"] = pinned
            if rc.get("verify"): checker[cap] = {"verify": rc["verify"], "pinned": {x: pins[x] for x in rc["verify"] if x in pins}, "source": "definition registry"}
        if e: ident[cap] = e
        else: unpinned.append(cap)
    tool = _known({"pinned": ident, "unpinned_capabilities": unpinned, "snapshot_revision": tools.get("snapshot_revision"), "projection_ref": tools.get("projection_ref")}, "job tool projection descriptors + definition registry pins") \
        if ident else _unknown("no descriptor/code/source pins are recorded for this job (it predates tool projection and its definition registry pins nothing for these capabilities)")
    chk = _known(checker, "descriptor/registry verify declaration") if checker else _unknown("no verifier identity is exposed: work orders record the accepted observation per attempt, and these capabilities declare no verify command")
    return caps, tool, chk


def _workorder_record(ctx, tid, ann):
    s = ctx.s
    j = s.get("workorder/job/" + tid)
    if not isinstance(j, dict): return None, "no work order record " + tid
    refs = []
    definition, _ = ctx.artifact(j.get("definition_ref"), "definition", True, refs, required=True)
    definition = definition if isinstance(definition, dict) else {}
    order = definition.get("order") or {}
    rows = ctx.usage_rows(tid)
    atts, usage_items, proofs = [], [], []
    for si, step in enumerate(j.get("steps") or []):
        accepted_dir = Path(str(step.get("accepted") or "")).parent if step.get("accepted") else None
        for ai, a in enumerate(step.get("attempts") or []):
            accepted_attempt, docs = a.get("state") == "ACCEPTED", {}
            for r in ("body_ref", "observation_ref", "packet_ref"):  # an accepted attempt's observation and packet are outcome-bearing: acceptance cannot be vouched for without them
                if a.get(r): docs[r], _ = ctx.artifact(a[r], f"step{si + 1}:{r}", accepted_attempt and r != "body_ref", refs)
            if accepted_attempt: proofs.append(_accepted_proof(tid, si, ai, step, a, docs.get("observation_ref"), docs.get("packet_ref")))
            row = next((r for r in rows if r.get("step") == si and r.get("attempt") == ai + 1), None)
            if row is None: u = {"status": "unknown", "reason": "no usage row for this step/attempt"}
            else: u = {"status": "known", "calls": row.get("model_calls"), "in": row.get("fresh_input_tokens"), "out": row.get("output_tokens"), "active_s": row.get("active_s"), "source": "workorder-usage.jsonl",
                       "cached_read": row.get("cached_read_tokens"), "cache_write": row.get("cache_write_tokens"), "interrupted": row.get("interrupted"), "model": row.get("model")}
            usage_items.append(u)
            atts.append({"step": si + 1, "capability": step.get("capability"), "attempt": ai + 1, "state": a.get("state"), "action": a.get("action"), "reserved_s": a.get("reserved_s"),
                         "observation_ok": (a.get("observation") or {}).get("ok"), "accepted": a.get("state") == "ACCEPTED", "usage": u})
        if step.get("accepted") and accepted_dir:
            for fname, sha in (step.get("output_manifest") or {}).items(): ctx.file(accepted_dir / fname, sha, f"step{si + 1}:output:{fname}", True, refs)
    native = []
    for n in ctx.native(tid):
        ctx.artifact(n["request_ref"], "native:request", False, refs); ctx.artifact(n["result_ref"], "native:result", False, refs)
        native.append(dict(n, superseded=n["state"] == "SUPERSEDED", usage=_obs_usage(ctx, n["invocation_id"]) if n["kind"] == "native_harness" else {"status": "not_model_step"}))
    caps, tool, chk = _tool_identity(ctx, j, definition, refs)
    bad = [r for r in refs if r["outcome_bearing"] and r["status"] not in ("ok", "absent")]
    absent = [r for r in refs if r["outcome_bearing"] and r["status"] == "absent"]
    state = j.get("state")
    all_steps_accepted = bool(j.get("steps")) and all(any(a.get("state") == "ACCEPTED" for a in (st.get("attempts") or [])) for st in j["steps"])
    mismatched, missing = [p for p in proofs if p["mismatched"]], [p for p in proofs if p["missing"]]
    proven = all_steps_accepted and all(any(p["step"] == si + 1 and p["verified"] for p in proofs) for si in range(len(j["steps"])))
    if bad: cls, basis = "evidence_unverified", "outcome-bearing evidence is " + ",".join(sorted({r["status"] for r in bad}))
    elif absent: cls, basis = "unresolved", "required evidence is absent from the record: " + ",".join(r["role"] for r in absent) + f" (work order state {state}); no requirement identity, incomplete not a verdict"
    elif mismatched: cls, basis = "evidence_unverified", "accepted observation/packet/output does not bind to this attempt: " + "; ".join(sorted({m for p in mismatched for m in p["mismatched"]}))
    elif state == "VERIFIED" and all_steps_accepted and missing:
        cls, basis = "unresolved", "VERIFIED state but required acceptance proof is absent (historical/incomplete record, not a failure): " + "; ".join(sorted({m for p in missing for m in p["missing"]}))
    elif state == "VERIFIED" and proven: cls, basis = "verified_work_order", "every step has an ACCEPTED attempt whose immutable ok observation and packet bind to it, and its output files match the recorded manifest hashes"
    elif state == "VERIFIED": cls, basis = "unresolved", "VERIFIED state without an accepted attempt in every step"
    elif state == "BLOCKED": cls, basis = "blocked", "blocked work order: " + str(j.get("blocker"))[:200]
    else: cls, basis = "unfinished", f"work order is {state}"
    wkind = ES.data_kind(ctx.root, None, None, readonly=True)
    models = sorted({u["model"] for u in usage_items if u.get("model")})
    comp = j.get("composition") or {}
    inputs = sorted(f"in:{k}:{v}" for k, v in (definition.get("input_manifest") or {}).items())
    rev = j.get("requirement_revision") or next((n["requirement_revision"] for n in native if n.get("requirement_revision")), None)
    rec = {
        "task_id": tid, "task_kind": "work_order",
        "task_family": _val(comp.get("family"), "composition.family", "no composition family recorded"),
        "requirement": {"identity": _val(Path(j["definition_ref"]).stem if j.get("definition_ref") and any(r["role"] == "definition" and r["status"] == "ok" for r in refs) else None, "definition artifact digest", "definition unreadable or digest does not verify"),
                        "definition_ref": j.get("definition_ref"), "revision": _val(rev, "job/native invocation record", "no requirement revision recorded")},
        "lineage_raw": {"declared_split_group": None, "ancestors": sorted(set(_ID.findall(str(j.get("goal") or "")))), "input_fingerprints": inputs, "campaign_id": None,
                        "input_content_hashes": sorted({h for h in map(_content_hash, (definition.get("input_manifest") or {}).values()) if h})},
        **_class_fields(wkind),
        "actual_runtime": {"route": _val(", ".join(sorted({n["route"] for n in native if n.get("route")})) or None, "native invocations", "no native route recorded (local tool execution)"),
                           "model": _val(models, "workorder-usage.jsonl rows", "no usage rows"), "declared_backend": _val((order.get("composition") or {}).get("backend"), "order.composition.backend (declared, not observed)", "none declared"),
                           "providers": sorted({n["provider"] for n in native if n.get("provider")}) or None, "workflow": _val((order.get("steps") or None) and [x.get("capability") for x in order["steps"]], "order.steps", "not recorded")},
        "versions": {"prompt": _val(sorted({a for st in j.get("steps") or [] for at in st.get("attempts") or [] for a in [at.get("packet_ref")] if a}), "step packet artifacts (content addressed)", "no packet recorded"),
                     "workflow": _val(j.get("definition_ref"), "definition artifact digest", "no definition"), "retrieval": _val({"reuse": comp.get("reuse"), "used_procedure": comp.get("used_procedure"), "retrieved": comp.get("retrieved")}, "job.composition", "no retrieval recorded"),
                     "tool": tool, "tool_capabilities": _val(caps, "step capabilities (names only; not a version)", "none"), "checker": chk},
        "machine_demand": _val({"reserved_s": sum(a["reserved_s"] or 0 for a in atts)} if atts else None, "attempt reservations", "no attempts"),
        "operating_conditions": {"lease": j.get("lease"), "machine_load": _unknown("no machine-load/thermal/queue telemetry is attached to the task record")},
        "attempts": [{"attempt": a["attempt"], "step": a["step"], "steps": [a], "rejected": not a["accepted"], "superseded_steps": 0, "ended_in": a["state"]} for a in atts],
        "native_invocations": native, "episodes": [], "corrections": [], "skill_invocations": [],
        "outcome": {"class": cls, "basis": basis, "job_state": state, "job_outcome": None, "skill_applicability_label": None, "label_note": "work orders carry no skill-applicability label; infrastructure/blocked results are outcomes only; an incomplete historical record is unresolved, never a negative", "grounding": {},
                    "acceptance_proof": {"accepted_attempts": len(proofs), "verified": sum(1 for p in proofs if p["verified"]), "proofs": proofs}},
        "total_effort": _workorder_effort(ctx, tid, j, usage_items, [n["usage"] for n in native], refs), "refs": refs, "unchosen_alternatives": _ALTERNATIVES,
    }
    return rec, None


# ---------------------------------------------------------------- lineage / split groups (shared, transitive, fail-closed)
class _UF:
    def __init__(self): self.p = {}
    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]; x = self.p[x]
        return x
    def union(self, a, b): self.p[self.find(a)] = self.find(b)


def assign_groups(records, annotations=None):
    """Mutates each record with `source_lineage`. -> (split_groups, conflicts). Links: the task, every known ancestor job id (collected or not), every immutable input fingerprint, every declared group
    name (source_group and provenance-labelled annotations). Components are merged transitively. One component with several distinct declared names is a CONFLICT: its group becomes
    `conflict-<hash>` and nothing is silently separated."""
    annotations = annotations or {}
    uf = _UF()
    names_of = {}
    for r in records:
        t, raw = r["task_id"], r["lineage_raw"]
        uf.find(t)
        for a in raw["ancestors"]: uf.union(t, a)
        for h in raw["input_content_hashes"]: uf.union(t, "sha:" + h)  # content identity only: never the path/repo/filename
        declared = [n for n in (raw["declared_split_group"], (annotations.get(t) or {}).get("split_group")) if n]
        names_of[t] = declared
        for n in declared: uf.union(t, "grp:" + n)
    comp = {}
    for r in records: comp.setdefault(uf.find(r["task_id"]), []).append(r)
    groups, conflicts = {}, []
    for members in comp.values():
        tids = sorted(m["task_id"] for m in members)
        names = sorted({n for m in members for n in names_of[m["task_id"]]})
        if len(names) == 1: g = names[0]
        elif not names: g = "lineage-" + _sha(tids)[:12]
        else:
            g = "conflict-" + _sha(names)[:12]
            conflicts.append({"split_group": g, "declared_groups": names, "members": tids, "reason": "lineage links these tasks but their declared groups differ; they stay together (fail closed)"})
        groups[g] = tids
        for m in members:
            raw = m["lineage_raw"]
            ann = annotations.get(m["task_id"]) or {}
            m["source_lineage"] = {"split_group": g, "conflict": len(names) > 1, "declared_split_group": raw["declared_split_group"], "annotation_split_group": ann.get("split_group"),
                                   "ancestors": raw["ancestors"], "input_fingerprints": raw["input_fingerprints"], "input_content_hashes": raw["input_content_hashes"], "group_members": tids,
                                   "basis": "transitive merge of task, ancestor job ids, input CONTENT hashes (path/repo/filename provenance does not separate copies) and declared group names; family alone is not independence"}
            del m["lineage_raw"]
    return groups, conflicts


def check_split_leakage(doc, assignment):
    """assignment: task_id -> split name. Fails if any split group (or conflict) spans two splits, or a collected task has no split. Callers cannot choose a different group."""
    by_group, unassigned = {}, []
    for r in doc["records"]:
        sp = assignment.get(r["task_id"])
        if sp is None: unassigned.append(r["task_id"]); continue
        by_group.setdefault(r["source_lineage"]["split_group"], {}).setdefault(sp, []).append(r["task_id"])
    leaks = [{"split_group": g, "splits": sorted(v), "tasks": {k: sorted(t) for k, t in v.items()}} for g, v in sorted(by_group.items()) if len(v) > 1]
    return {"ok": not leaks and not unassigned and not doc["conflicts"], "leaks": leaks, "unassigned": unassigned, "conflicts": doc["conflicts"]}


# ---------------------------------------------------------------- annotations
def _declaration(ctx, tid, value, prov):
    """-> (declaration, None) or (None, reason). A task-class restriction needs a hash-verified JSON declaration (provenance.ref = canonical artifact, or provenance.path + sha256) that itself names
    this task and this class. It can only RESTRICT scope; natural/real are never accepted from a caller."""
    if value not in RESTRICTED_TASK_CLASSES:
        return None, f"task_evidence_class may only restrict scope to {list(RESTRICTED_TASK_CLASSES)}; callers cannot certify a task as natural/real or upgrade it"
    sink, ref, path, want = [], prov.get("ref"), prov.get("path"), prov.get("sha256")
    doc = None
    if ref: doc, st = ctx.artifact(ref, "task_class_declaration", False, sink)
    elif path and want:
        st = ctx.file(path, want, "task_class_declaration", False, sink)
        if st == "ok":
            try: doc = json.loads(Path(path).read_bytes())
            except (OSError, ValueError): st = "unreadable"
    else: return None, "restriction needs provenance.ref (canonical artifact) or provenance.path with sha256: an unbacked claim is not a declaration"
    if st != "ok" or not isinstance(doc, dict): return None, f"declaration is {st}: the restriction is not hash-backed"
    if doc.get("task_evidence_class") != value or not (doc.get("task_id") == tid or tid in (doc.get("task_ids") or [])):
        return None, "the hash-verified declaration does not name this task and this class"
    return {"ref": ref, "path": path, "sha256": want or Path(ref).stem, "status": "ok", "source": prov.get("source")}, None


def _annotations(ctx, annotations, found):
    accepted, rejected, decls = {}, [], {}
    for tid, a in sorted((annotations or {}).items()):
        if tid not in found: rejected.append({"task_id": tid, "reason": "not a collected task"}); continue
        prov = a.get("provenance") if isinstance(a, dict) else None
        if not (isinstance(prov, dict) and isinstance(prov.get("source"), str) and prov["source"].strip()):
            rejected.append({"task_id": tid, "reason": "annotation needs provenance {source: ...}"}); continue
        keep = {k: v for k, v in a.items() if k in ANNOTATION_FIELDS and v not in (None, "", {})}
        for k in a:
            if k not in ANNOTATION_FIELDS and k != "provenance":
                rejected.append({"task_id": tid, "field": k, "reason": "caller annotations are declared metadata only; they cannot certify an outcome or label"})
        if "task_evidence_class" in keep:
            decl, why = _declaration(ctx, tid, keep["task_evidence_class"], prov)
            if decl: decls[tid] = decl
            else: del keep["task_evidence_class"]; rejected.append({"task_id": tid, "field": "task_evidence_class", "reason": why})
        if keep: accepted[tid] = dict(keep, provenance=prov)
    return accepted, rejected, decls


# ---------------------------------------------------------------- public API
def collect(root, task_ids, annotations=None):
    """Read-only. -> hive-grounded-outcomes-v1 document (deterministic for unchanged evidence)."""
    ctx = _Ctx(root)
    try:
        records, exclusions = [], []
        for tid in sorted({_base(t) for t in task_ids}):
            if tid.startswith("sj-"): rec, why = _source_record(ctx, tid, (annotations or {}).get(tid) or {})
            elif tid.startswith(("wo-", "sq-")): rec, why = _workorder_record(ctx, tid, {})
            else: rec, why = None, "unsupported task id (expected sj-*, wo-* or sq-*)"
            if rec: records.append(rec)
            else: exclusions.append({"task_id": tid, "why": why})
        accepted, rejected, decls = _annotations(ctx, annotations, {r["task_id"] for r in records})
        groups, conflicts = assign_groups(records, accepted)
        for r in records:
            if r["task_id"] in decls: _restrict(r, accepted[r["task_id"]]["task_evidence_class"], decls[r["task_id"]])
            if r["task_id"] in accepted:
                a = accepted[r["task_id"]]
                r["declared_annotation"] = {"origin": "caller_annotation", "certifies_label": False, "provenance": a["provenance"], **{k: v for k, v in a.items() if k != "provenance"}}
        by_class, labels = {}, {"positive": 0, "negative": 0, "unknown": 0}
        for r in records:
            by_class[r["outcome"]["class"]] = by_class.get(r["outcome"]["class"], 0) + 1
            lab = r["outcome"]["skill_applicability_label"]
            labels["positive" if lab == 1 else "negative" if lab == 0 else "unknown"] += 1
        bad_refs = sum(1 for r in records for x in r["refs"] if x["status"] in ("tampered", "missing", "invalid", "unreadable", "refused_symlink", "absent"))
        doc = {"schema": SCHEMA, "root": str(ctx.root), "read_only": {"store_mode": "sqlite mode=ro, query_only", "writes": 0, "artifacts_put": 0, "model_calls": 0, "native_execution": 0},
               "requested": sorted({_base(t) for t in task_ids}), "records": records, "exclusions": exclusions, "annotation_rejections": rejected, "split_groups": groups, "conflicts": conflicts + ctx.conflicts,
               "unchosen_alternatives": _ALTERNATIVES,
               "coverage": {"requested": len(set(_base(t) for t in task_ids)), "collected": len(records), "excluded": len(exclusions), "by_outcome_class": by_class, "skill_applicability_labels": labels,
                            "evidence_classes": dict(sorted({c: sum(1 for r in records if r["evidence_class"] == c) for c in {r["evidence_class"] for r in records}}.items())),
                            "task_evidence_classes": dict(sorted(Counter(r["task_evidence_class"]["value"] or UNKNOWN_COVERAGE_KEY for r in records).items())),  # string keys only: a None key cannot be sorted/serialised with str keys
                            "execution_data_kinds": dict(sorted({c: sum(1 for r in records if r["data_kind"] == c) for c in {r["data_kind"] for r in records}}.items())),
                            "refs_checked": sum(len(r["refs"]) for r in records), "refs_failed_or_missing": bad_refs, "split_groups": len(groups),
                            "attempts": sum(len(r["attempts"]) for r in records), "superseded_steps": sum(a["superseded_steps"] for r in records for a in r["attempts"]),
                            "composition_gateway_calls_measured": sum(1 for r in records for c in (r["total_effort"].get("components") or {}).get("composition_calls", []) if c.get("status") == "known"),
                            "effort_complete_records": sum(1 for r in records if r["total_effort"]["complete"]), "effort_incomplete_records": sum(1 for r in records if not r["total_effort"]["complete"]),
                            "dedup": dict(ctx.dedup)},
               "limitations": ["task_evidence_class is UNKNOWN for every canonical job unless a hash-backed declaration restricts it (controlled/synthetic/fixture); execution_data_kind=real only identifies the execution store, so no job is certified as natural task data",
                               "task_family and version identities are reported only where the record exposes them; null carries a reason", "native token/cache usage is unknown unless a per-request observation exists",
                               "lineage merging is conservative: tasks sharing an immutable input hash or ancestry are one group", "actual model identity of native harness work is unknown unless recorded"]}
        doc["document_sha256"] = _sha({k: v for k, v in doc.items() if k != "document_sha256"})
        return doc
    finally:
        ctx.close()


def readiness_snapshot(root):
    """True read-only readiness/dataset inspection: the SAME export_dataset/readiness/status code as the trainer (unchanged thresholds), resolved through ReadOnlyStore, so invocation rows that
    still say AWAITING_CHECK are resolved from canonical source receipts. No Store/WAL initialisation, no artifact put, no checkpoint decision."""
    ds = SS.export_dataset(root, readonly=True)
    st = SS.status(root, readonly=True)
    rd = st["readiness"]
    ck, ref = SS.load_ranker(root, readonly=True)
    s = ES.ReadOnlyStore(root)
    try:
        job_ids = sorted({_base(i["job_id"]) for i in (s.get(k) for k in s.keys(ES.K_INV)) if isinstance(i, dict) and i.get("job_id")})
    finally:
        s.close()
    lineage = collect(root, job_ids) if job_ids else None
    eff_groups = sorted({r["source_lineage"]["split_group"] for r in lineage["records"] if r["outcome"]["skill_applicability_label"] is not None}) if lineage else []
    state = "TRAINED" if ck else "COLLECTING_DATA"
    return {"schema": READINESS_SCHEMA, "state": state, "ready": bool(rd["ready"]), "dataset_version": ds["version"],
            "counts": {k: rd[k] for k in ("n", "positives", "negatives", "groups", "real", "bootstrap")}, "by_kind": rd["by_kind"], "thresholds": {k: SS.CONFIG[k] for k in ("min_total", "min_pos", "min_neg", "min_groups", "min_real")},
            "gaps": rd["gaps"], "excluded": ds["excluded_counts"], "desired_work": [] if rd["ready"] else SS.desired_work(root, rd),
            "checkpoint": {"ref": ref, "trained_on": st["trained_on"], "stale": st["stale"], "evidence_class": st["evidence_class"], "campaign_qualified": st["campaign_qualified"]},
            "lineage_check": {"labelled_groups_after_lineage_merge": eff_groups, "count": len(eff_groups), "declared_groups": rd["groups"], "conflicts": lineage["conflicts"] if lineage else [], "note": "readiness thresholds above are unchanged; this only shows whether shared lineage would merge declared groups"},
            "read_only": {"store_mode": "sqlite mode=ro, query_only", "store_initialized": False, "artifacts_put": 0, "episode_refs": "computed content addresses (artifact_ref); not persisted", "proof_compatible": True,
                          "note": "no training, no checkpoint, no policy decision; unsupported readiness stays COLLECTING_DATA"}}
