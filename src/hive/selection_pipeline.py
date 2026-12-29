"""P08 typed selection / comparison / activation adapter over EXISTING mechanisms (no new DB, queue, runtime or policy authority).

Candidates  = non-executable lineage genomes (lineage.register_metadata) under a per-requirement P0 root or a compatible predecessor.
Comparison  = an immutable frozen spec artifact + one RunStates run (ADMITTED frozen -> RUNNING evidence -> ... -> ACCEPTED decided).
Evidence    = immutable report + check artifacts appended to kv `selection/outcomes/<cid>`; nothing is ever dropped (failures,
              unknown and unfinished attempts stay retained and counted). Natural checks need STRUCTURED external receipts that name
              the exact frozen output identity, candidate, case and evaluator (no hash scanning).
Pins        = evaluator entrypoint + declared dependency manifest (code/case/config/data, hashed bytes only) and exposed task-input
              artifacts are re-verified at freeze, ingest, evaluate and activation.
Activation  = Checkpoints (shared checkpoint pipeline). Production promote still needs a PROMOTE review_gate verdict (n>=24 etc.);
              promote_fixture works only in a labelled isolated fixture store. Revert = Checkpoints.rollback_compatible.
A candidate record grants no execution authority: its body is {"metadata": ...}; whoever runs a method does so through its own
admitted path and submits bound evidence here.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from pathlib import Path

from . import lineage as L
from .checkpoint_manager import Checkpoints, SELECTION_KIND
from .run_state import RunStates
from .storage import Store, _json

KINDS = frozenset({"procedure", "route_policy", "artifact_method", "model_adapter"})
OUTPUT_TYPES = frozenset({"code", "media", "research", "scalar", "label"})
SPLITS = frozenset({"evaluation", "retention"})
STATUSES = frozenset({"COMPLETED", "UNKNOWN", "UNFINISHED", "FAILED_INFRA"})
SCOPES = {"code": {"whole_result", "integrated_recheck"}, "media": {"whole_result", "integrated_recheck"},
          "research": {"source_reconciliation"}, "scalar": {"scalar"}, "label": {"label"}}
EVIDENCE_CLASSES = frozenset({"natural", "controlled_fixture"})
RETENTION_MODES = frozenset({"independent", "same_source_mechanism"})
DEP_ROLES = frozenset({"code", "case", "config", "data"})
OUTPUT_ID_FIELDS = ("output_sha256", "stage_zip_sha256")  # structured receipt fields naming the evaluated output
_HEX64 = re.compile(r"[0-9a-f]{64}")
P0_EVALUATOR = "0" * 64  # P0 roots are identity placeholders, never evaluated


class SelectionError(ValueError):
    pass


def _sha(b): return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()
def _req_sha(requirement): return _sha(_json(requirement))
def _need(cond, msg):
    if not cond: raise SelectionError(msg)


def _readable(store, ref, what):
    try: return store.read_artifact(ref)  # re-hashes the bytes: immutable or refused
    except (ValueError, OSError) as e: raise SelectionError(f"{what} {ref!r} is not an intact immutable artifact: {e}")


def _file_sha(path):
    try: return _sha(Path(path).read_bytes())
    except OSError as e: raise SelectionError(f"evaluator code moved or unreadable: {e}")


def _with_ancestors(store, refs):
    """refs plus the non-P0 lineage ancestors of any genome among them (related copies/variants share these)."""
    out = set(refs)
    for r in list(out):
        if isinstance(r, str) and store.get("lineage/genome/" + r) is not None: out |= set(L.shared_ancestors(store, r))
    return out


def _pin_problems(store, spec):
    """Re-verify every frozen immutable pin: evaluator entrypoint, declared dependency manifest, exposed task-input artifacts.
    Only file BYTES are hashed; dependency content is never parsed, returned or recorded."""
    ev, bad = spec["evaluator"], []
    if ev.get("path"):
        try:
            if _file_sha(ev["path"]) != ev["sha256"]: bad.append("evaluator code tampered since freeze")
        except SelectionError as e: bad.append(str(e))
    for d in ev.get("dependencies") or ():
        try: got = _sha(Path(d["path"]).read_bytes())
        except OSError: bad.append(f"evaluator {d['role']} dependency {d['path']} missing or moved since freeze"); continue
        if got != d["sha256"]: bad.append(f"evaluator {d['role']} dependency {d['path']} changed since freeze")
    for r in spec.get("exposed_task_inputs") or ():
        try: store.read_artifact(r)
        except (ValueError, OSError): bad.append(f"exposed task input pin {r} is not intact")
    if spec.get("candidate_kind") == "model_adapter":
        from . import model_registry as MR
        for candidate in spec["candidates"]:
            try:
                meta = L.metadata_of(store, candidate)
                MR.verify_candidate(_readable(store, meta["candidate_ref"], "adapter candidate"))
            except (ValueError, KeyError, TypeError, OSError) as e:
                bad.append(f"adapter candidate {candidate} no longer verifies: {e}")
    if any("recipe_case_refs" in L.metadata_of(store, h) for h in spec["candidates"]):
        from . import pantheon_selection_bridge as B
        try:
            B.validate_chronology(store, spec)
        except (ValueError, KeyError, OSError) as e:
            bad.append("executed recipe-case pins: " + str(e))
    return bad


# ---------------------------------------------------------------- candidates
def p0_root(store, requirement):
    req = _req_sha(requirement)
    return L.register(store, "identity", [], {}, P0_EVALUATOR, {"root": "P0", "requirement_sha256": req})


def register_candidate(store, *, kind, requirement, candidate_ref, output_refs, method_lineage, source_refs, applicability,
                       predictions, author, predecessor=None, recipe_case_refs=None):
    """Typed, non-executable candidate. Returns its genome hash (idempotent for identical fields)."""
    _need(kind in KINDS, f"kind must be one of {sorted(KINDS)}")
    _need(isinstance(requirement, dict) and requirement.get("id") and requirement.get("revision"), "requirement needs id and revision")
    _need(isinstance(author, str) and author.strip(), "author identity required")
    _readable(store, candidate_ref, "candidate")
    _need(isinstance(output_refs, list), "output_refs must be a list")
    for r in output_refs: _readable(store, r, "output")
    _need(isinstance(method_lineage, list) and method_lineage, "method_lineage must be a non-empty list (separate from source refs)")
    _need(isinstance(source_refs, list), "source_refs must be a list")
    _need(isinstance(applicability, dict) and isinstance(applicability.get("preconditions"), list) and applicability["preconditions"],
          "applicability.preconditions must be a non-empty list")
    _need(isinstance(predictions, list) and predictions and all(isinstance(p, dict) and p.get("claim") for p in predictions),
          "preregistered distinguishing predictions required (list of {claim, ...})")
    req = _req_sha(requirement)
    if predecessor is None:
        parent = p0_root(store, requirement)
    else:
        prev = L.metadata_of(store, predecessor)
        _need(prev["requirement_sha256"] == req and prev["kind"] == kind, "predecessor is not compatible (requirement/kind differ)")
        parent = predecessor
    meta = {"kind": kind, "requirement": requirement, "requirement_sha256": req, "candidate_ref": candidate_ref,
            "output_refs": sorted(output_refs), "method_lineage": method_lineage, "source_refs": sorted(set(source_refs)),
            "applicability": applicability, "predictions": predictions, "author": author.strip(), "predecessor": predecessor}
    if recipe_case_refs is not None:
        # Executable procedures freeze recipe/case/job identities BEFORE effects;
        # outputs are authenticated later, never fabricated as frozen answers.
        from . import pantheon_selection_bridge as B
        B.validate_registration(store, meta, recipe_case_refs)
        meta["recipe_case_refs"] = sorted(recipe_case_refs)
    return L.register_metadata(store, meta, [parent], P0_EVALUATOR, {"family": "p08-selection", "kind": kind})


# ---------------------------------------------------------------- freeze
def freeze(store, *, requirement, candidates, incumbent, evaluator, cases, operating_conditions, retention, output_type, author,
           evidence_class="natural", unit=None, direction=None, label_rule=None, min_groups=1, independent_checkers=(),
           retention_mode="independent", exposed_inputs=()):
    """Freeze everything BEFORE outcomes. Returns comparison id (sha of the frozen spec).
    retention_mode "independent" (default) = strict transitive source split between evaluation and retention cases (dataset holdout).
    "same_source_mechanism" = retention cases deliberately share the evaluation source (mechanism retention, e.g. interactions on one
    clip); it is labelled independent_dataset_holdout=False, never fakes groups, and can never feed a production activation.
    exposed_inputs = intact Store artifact refs (immutable pins) of PUBLIC task inputs that candidates and cases both legitimately know
    (the one clip/recipe a mechanism runs on). Only for evidence_class "controlled_fixture" + "same_source_mechanism". The pins stay in
    case lineage (one honest transitive component) and only these exact refs are exempt from candidate-source leakage. Per-case
    hidden_refs (oracle/expected-answer lineage) can never be exposed and still refuse any candidate overlap.
    evaluator.dependencies = [{path, role in DEP_ROLES, sha256}] pins every imported module/case/config file the entrypoint relies on;
    it needs a verified entrypoint path and yields evaluator.manifest_sha256 (content-only) that natural receipts must attest."""
    req = _req_sha(requirement)
    _need(retention_mode in RETENTION_MODES, f"retention_mode must be one of {sorted(RETENTION_MODES)}")
    _need(output_type in OUTPUT_TYPES, f"output_type must be one of {sorted(OUTPUT_TYPES)}")
    _need(evidence_class in EVIDENCE_CLASSES, f"evidence_class must be one of {sorted(EVIDENCE_CLASSES)}")
    cands = sorted(set(candidates))
    _need(len(cands) >= 2, "a comparison needs at least two candidates")
    _need(incumbent is None or incumbent in cands, "incumbent must be one of the candidates")
    metas = {h: L.metadata_of(store, h) for h in cands}
    _need(all(m["requirement_sha256"] == req for m in metas.values()), "all candidates must bind the same canonical requirement")
    _need(len({m["kind"] for m in metas.values()}) == 1, "candidates of different kinds cannot be blended in one comparison")
    for h, m in metas.items():
        if h != incumbent: _need(m["predictions"], f"{h} has no preregistered predictions")
    authors = {m["author"].casefold() for m in metas.values()} | {author.strip().casefold()}
    ev = dict(evaluator)
    _need(all(isinstance(ev.get(k), str) and ev[k].strip() for k in ("identity", "version", "sha256")), "evaluator identity, version, sha256 required")
    _need(ev["identity"].casefold() not in authors, "evaluator must be independent of candidate authors and the comparison author")
    if ev.get("path"):
        _need(_file_sha(ev["path"]) == ev["sha256"], "evaluator code does not match its declared sha256")
        ev["path"] = str(Path(ev["path"]).resolve())
    deps = ev.pop("dependencies", None)
    _need(deps is not None or "manifest_sha256" not in ev, "a caller-supplied evaluator manifest_sha256 is unverifiable without dependencies")
    if deps is not None:
        _need(ev.get("path") and isinstance(deps, list) and deps, "evaluator dependencies need a verified entrypoint path and a non-empty list")
        pins = []
        for d in deps:
            _need(isinstance(d, dict) and d.get("path") and d.get("role") in DEP_ROLES and isinstance(d.get("sha256"), str)
                  and _HEX64.fullmatch(d["sha256"]), f"each evaluator dependency needs path, role in {sorted(DEP_ROLES)} and lowercase sha256")
            try: got = _sha(Path(d["path"]).read_bytes())
            except OSError as e: raise SelectionError(f"evaluator dependency {d['path']} missing or unreadable: {e}")
            _need(got == d["sha256"], f"evaluator dependency {d['path']} does not match its declared sha256")
            pins.append({"path": str(Path(d["path"]).resolve()), "role": d["role"], "sha256": got})
        _need(len({x["path"] for x in pins}) == len(pins) and ev["path"] not in {x["path"] for x in pins}, "duplicate evaluator dependency path")
        ev["dependencies"] = sorted(pins, key=lambda x: x["path"])
        manifest = _sha(_json({"entrypoint": ev["sha256"], "dependencies": sorted([x["role"], x["sha256"]] for x in pins)}))
        _need(ev.get("manifest_sha256", manifest) == manifest, "evaluator manifest_sha256 does not match the pinned dependencies")
        ev["manifest_sha256"] = manifest
    checkers = sorted({ev["identity"], *independent_checkers})
    _need(not any(c.casefold() in authors for c in checkers), "independent checkers must not be candidate/comparison authors")
    _need(isinstance(cases, list) and cases, "cases required")
    ids = [c.get("case_id") for c in cases]
    _need(len(ids) == len(set(ids)) and all(ids), "case ids must be unique and non-empty")
    _need(all(c.get("split") in SPLITS and c.get("group") for c in cases), f"every case needs group and split in {sorted(SPLITS)}")
    _need(all(isinstance(c.get(k) or [], list) for c in cases for k in ("refs", "hidden_refs")), "case refs and hidden_refs must be lists")
    _need(any(c["split"] == "evaluation" for c in cases), "at least one evaluation case required")
    ret_ids = sorted(c["case_id"] for c in cases if c["split"] == "retention")
    _need(isinstance(retention, dict) and retention.get("holder") == ev["identity"], "retention cases must be held by the independent evaluator")
    _need(sorted(retention.get("case_ids") or []) == ret_ids and ret_ids, "retention contract must list exactly the retention split cases (>=1)")
    exposed = sorted(set(exposed_inputs or ()))
    if exposed:
        _need(evidence_class == "controlled_fixture" and retention_mode == "same_source_mechanism",
              "exposed task inputs are allowed only in controlled_fixture same_source_mechanism comparisons (never natural evidence)")
        for r in exposed: _readable(store, r, "exposed task input pin")
        hidden = _with_ancestors(store, [r for c in cases for r in c.get("hidden_refs") or []]) & set(exposed)
        _need(not hidden, f"hidden oracle/answer lineage cannot be declared an exposed task input: {sorted(hidden)[:3]}")
        _need(set(exposed) <= {r for c in cases for r in c.get("refs") or []}, "every exposed task input must be a declared case input ref")
    items = [{"id": c["case_id"], "split": c["split"],
              "refs": [*(c.get("refs") or []), *(c.get("hidden_refs") or []), "group:" + c["group"]]} for c in cases]
    comp, conflicts, refs_of = L.split_conflicts(items, store)
    if retention_mode == "independent":
        _need(not conflicts, "source-split leakage between cases: " + "; ".join(conflicts))
    case_refs = set().union(*refs_of.values())
    for h, m in metas.items():  # exposed pins stay in case lineage; only those exact refs are exempt here
        leak = sorted((_with_ancestors(store, m["source_refs"]) & case_refs) - set(exposed))
        _need(not leak, f"source-split leakage: candidate {h[:12]} was built from evaluated case lineage {leak[:3]}")
    if output_type == "scalar":
        _need(isinstance(unit, str) and unit and direction in ("higher", "lower"), "scalar comparison needs a unit and direction")
    if output_type == "label":
        _need(isinstance(label_rule, dict) and label_rule.get("eligible") is True and label_rule.get("calibration_ref"),
              "labels need a calibrated eligible rule")
        _readable(store, label_rule["calibration_ref"], "label calibration")
    _need(type(min_groups) is int and min_groups >= 1, "min_groups must be a positive int")
    n_eval = len({comp[c["case_id"]] for c in cases if c["split"] == "evaluation"})
    _need(min_groups <= n_eval, f"min_groups={min_groups} exceeds the {n_eval} independent (transitive) evaluation component(s)")
    spec = {"kind": "selection_comparison", "requirement": requirement, "requirement_sha256": req, "candidates": cands,
            "candidate_kind": next(iter(metas.values()))["kind"], "authors": {h: m["author"] for h, m in metas.items()},
            "incumbent": incumbent, "evaluator": ev, "checkers": checkers, "author": author.strip(),
            "cases": [{"case_id": c["case_id"], "group": c["group"], "split": c["split"], "refs": sorted(c.get("refs") or []),
                       "hidden_refs": sorted(c.get("hidden_refs") or []), "component": comp[c["case_id"]]}
                      for c in sorted(cases, key=lambda c: c["case_id"])],
            "operating_conditions": operating_conditions, "retention": {"holder": ev["identity"], "case_ids": ret_ids},
            "output_type": output_type, "unit": unit, "direction": direction, "label_rule": label_rule, "min_groups": min_groups,
            "evidence_class": evidence_class, "retention_mode": retention_mode,
            "independent_dataset_holdout": retention_mode == "independent", "same_source_conflicts": conflicts,
            "exposed_task_inputs": exposed}
    typed = any("recipe_case_refs" in m for m in metas.values())
    if typed:
        from . import pantheon_selection_bridge as B
        B.validate_freeze(store, spec)
    ref = store.put_artifact(spec)
    cid = ref[len("artifacts/"):-len(".json")]
    if store.get("selection/comparison/" + cid) is None:
        store.set("selection/comparison/" + cid, ref)
        RunStates(store).transition(cid, "ADMITTED", "freeze", {"frozen_ref": ref})
    if typed:
        B.seal_comparison(store, cid)
    return cid


def frozen(store, cid):
    ref = store.get("selection/comparison/" + cid)
    _need(ref is not None, f"unknown comparison {cid}")
    spec = _readable(store, ref, "frozen comparison")
    _need(ref == f"artifacts/{cid}.json" and spec.get("kind") == "selection_comparison", "frozen comparison binding broken")
    return spec, ref


# ---------------------------------------------------------------- evidence
def make_check(store, *, comparison, candidate, case_id, output_ref, evaluator_sha256, checker, independence_key, scope, output_type,
               verdict=None, value=None, unit=None, reconciled_sources=(), receipt_refs=(), integrated_ref=None, note=None):
    """Write one immutable check artifact (the checker's own record). Returns its ref."""
    rec = {"kind": "selection_check", "comparison": comparison, "candidate": candidate, "case_id": case_id, "output_ref": output_ref,
           "evaluator_sha256": evaluator_sha256, "checker": checker, "independence_key": independence_key, "scope": scope,
           "output_type": output_type, "verdict": verdict, "value": value, "unit": unit, "reconciled_sources": list(reconciled_sources),
           "receipt_refs": list(receipt_refs), "integrated_ref": integrated_ref, "note": note}
    for r in rec["receipt_refs"]: _readable(store, r, "external receipt")
    return store.put_artifact(rec)


def _outcome_refs(store, cid): return list(store.get("selection/outcomes/" + cid, []))


def _counts(spec, c):
    return c["checker"] in spec["checkers"] and c["checker"].casefold() != spec["authors"][c["candidate"]].casefold()


def _receipt_problem(store, spec, c):
    """Natural evidence: a qualifying check must cite >=1 intact immutable STRUCTURED external receipt with
    evaluator_sha256 == frozen evaluator (and evaluator_manifest_sha256 == frozen manifest when dependencies are pinned),
    candidate + case_id == the check's, comparison absent or == the check's, verdict absent or == the check's, and at least one of
    output_sha256 (== the exact frozen output artifact digest) / stage_zip_sha256 (== the output artifact's explicit top-level
    valid stage_zip_sha256 field); every named key must be an identity the output really has, carry a valid 64-hex digest and match
    exactly (a null or malformed value refuses even beside a correct one). Nothing is derived by scanning hashes; shared source/requirement digests
    identify no output. Who wrote the receipt stays the coordinator's evaluator-role trust boundary."""
    if "recipe_case_refs" in L.metadata_of(store, c["candidate"]):
        from . import pantheon_selection_bridge as B
        try:
            B.validate_check(store, spec, c)
        except (ValueError, KeyError, OSError) as exc:
            return "executed recipe-case evidence: " + str(exc)
        return None
    if spec["evidence_class"] != "natural": return None
    refs = c.get("receipt_refs") or []
    if not refs: return "natural check cites no immutable external receipt"
    ev = spec["evaluator"]
    try: out = store.read_artifact(c["output_ref"])
    except (ValueError, OSError) as e: return f"evaluated output not intact: {e}"
    ids = {"output_sha256": c["output_ref"][len("artifacts/"):-len(".json")]}
    stage = out.get("stage_zip_sha256") if isinstance(out, dict) else None
    if isinstance(stage, str) and _HEX64.fullmatch(stage): ids["stage_zip_sha256"] = stage
    for r in refs:
        try: rec = store.read_artifact(r)
        except (ValueError, OSError) as e: return f"receipt {r} not intact: {e}"
        if not isinstance(rec, dict): return f"receipt {r} is not a structured record"
        if rec.get("evaluator_sha256") != ev["sha256"]: return f"receipt {r} does not bind the frozen evaluator sha256"
        if ev.get("manifest_sha256") and rec.get("evaluator_manifest_sha256") != ev["manifest_sha256"]:
            return f"receipt {r} does not attest the frozen evaluator dependency manifest"
        named = [k for k in OUTPUT_ID_FIELDS if k in rec]
        if not named: return f"receipt {r} does not name the evaluated output identity (output_sha256 or stage_zip_sha256)"
        for k in named:  # no null/default/type fallback: every named key must be a known identity, a valid digest and exact
            if k not in ids: return f"receipt {r} names {k} but the evaluated output has no such explicit identity"
            if not (isinstance(rec[k], str) and _HEX64.fullmatch(rec[k])): return f"receipt {r} {k} is not a valid lowercase sha256 digest"
            if rec[k] != ids[k]: return f"receipt {r} names a different output identity than the evaluated output"
        if (rec.get("candidate"), rec.get("case_id")) != (c["candidate"], c["case_id"]): return f"receipt {r} is bound to another candidate/case"
        if rec.get("comparison", c["comparison"]) != c["comparison"]: return f"receipt {r} is bound to another comparison"
        if c.get("verdict") is not None and rec.get("verdict", c["verdict"]) != c["verdict"]: return f"receipt {r} verdict differs from the check"
    return None


def ingest(store, cid, report):
    """Validate one evaluator report against the frozen bindings; retain it immutably. Returns the report ref."""
    spec, fref = frozen(store, cid)
    _need(isinstance(report, dict), "report must be a mapping")
    _need(report.get("comparison") == cid and report.get("frozen_ref") == fref, "stale or foreign report: frozen binding differs")
    rs = RunStates(store)
    state = rs.resume(cid)["state"]
    _need(state in ("ADMITTED", "RUNNING"), f"comparison is {state}; evidence is closed")
    cand, case_id = report.get("candidate"), report.get("case_id")
    _need(cand in spec["candidates"], "report names a candidate outside the frozen comparison")
    case = next((c for c in spec["cases"] if c["case_id"] == case_id), None)
    _need(case is not None, "report names a case outside the frozen assignment")
    ev = report.get("evaluator") or {}
    fev = spec["evaluator"]
    _need((ev.get("identity"), ev.get("version"), ev.get("sha256")) == (fev["identity"], fev["version"], fev["sha256"]), "evaluator swap: identity/version/sha differ from frozen")
    bad = _pin_problems(store, spec)
    _need(not bad, "frozen pins no longer verify: " + "; ".join(bad))
    status, attempt = report.get("status"), report.get("attempt")
    _need(status in STATUSES, f"status must be one of {sorted(STATUSES)}")
    _need(type(attempt) is int and attempt >= 1, "attempt must be a positive int")
    eff = report.get("effort")
    _need(eff is None or (isinstance(eff, dict) and all(isinstance(eff.get(k), (int, float)) and not isinstance(eff.get(k), bool)
                                                        and math.isfinite(eff[k]) and eff[k] >= 0 for k in ("calls", "wall_s"))), "effort must be null or {calls, wall_s} >= 0")
    if "recipe_case_refs" in L.metadata_of(store, cand):
        from . import pantheon_selection_bridge as B
        B.validate_report(store, spec, report)
    if status == "COMPLETED":
        _need(report.get("output_ref"), "completed report must bind the exact output artifact")
        _readable(store, report["output_ref"], "output")
        meta = L.metadata_of(store, cand)
        if "recipe_case_refs" in meta:
            from . import pantheon_selection_bridge as B
            B.validate_output(store, spec, cand, case_id, report["output_ref"])
        else:
            _need(report["output_ref"] in meta["output_refs"], "evaluated output is not one of the candidate's frozen output identities")
        checks = report.get("check_refs") or []
        _need(checks, "completed report needs immutable check refs (a status flag alone proves nothing)")
        for ref in checks:
            c = _readable(store, ref, "check")
            _need(c.get("kind") == "selection_check", "check ref is not a selection check")
            _need((c["comparison"], c["candidate"], c["case_id"], c["output_ref"], c["evaluator_sha256"]) ==
                  (cid, cand, case_id, report["output_ref"], fev["sha256"]), "check is bound to another comparison/candidate/case/output/evaluator")
            _need(c.get("output_type") == spec["output_type"], "artifact blending: check output type differs from the frozen output type")
            if spec["output_type"] == "scalar":
                _need(c.get("unit") == spec["unit"], f"incompatible units: {c.get('unit')!r} vs frozen {spec['unit']!r}")
                _need(isinstance(c.get("value"), (int, float)) and not isinstance(c["value"], bool) and math.isfinite(c["value"]), "scalar check needs a finite value")
            else:
                _need(c.get("verdict") in ("PASS", "FAIL"), "check verdict must be PASS or FAIL")
            if _counts(spec, c):
                problem = _receipt_problem(store, spec, c)
                _need(problem is None, f"independent check refused: {problem}")
    rec = {"kind": "selection_report", **{k: report.get(k) for k in ("comparison", "frozen_ref", "candidate", "case_id", "attempt", "evaluator",
                                                                     "status", "output_ref", "check_refs", "effort", "detail")}}
    rec["check_refs"] = sorted(rec["check_refs"] or [])
    refs = _outcome_refs(store, cid)
    same = [(r, p) for r, p in ((r, store.read_artifact(r)) for r in refs) if p["candidate"] == cand and p["case_id"] == case_id]
    dup = [r for r, p in same if p["attempt"] == attempt]
    if dup:
        _need(store.read_artifact(dup[0]) == rec, "attempt already recorded with different content")
        return dup[0]
    _need(len(same) == attempt - 1, f"missing attempt: {len(same)} recorded for this case, got attempt {attempt}")
    ref = store.put_artifact(rec)
    if "recipe_case_refs" in L.metadata_of(store, cand):
        store.db.execute("BEGIN IMMEDIATE")
        try:
            current = store.db.execute("SELECT to_state FROM run_events WHERE run_id=? ORDER BY seq DESC LIMIT 1", (cid,)).fetchone()
            _need(current is not None and current["to_state"] in ("ADMITTED", "RUNNING"), "comparison evidence closed during report admission")
            _need(_outcome_refs(store, cid) == refs, "report history changed during admission")
            B.validate_report(store, spec, rec)
            B.record_report(store, spec, rec, ref)
            store.set("selection/outcomes/" + cid, refs + [ref])
            store.db.execute("COMMIT")
        except BaseException:
            store.db.execute("ROLLBACK")
            raise
    else:
        store.set("selection/outcomes/" + cid, refs + [ref])
    if state == "ADMITTED": rs.transition(cid, "RUNNING", "evidence-open", {})
    return ref


# ---------------------------------------------------------------- arbitration
def _case_verdict(store, spec, rep):
    """(verdict, value, detail). verdict in PASS/FAIL/SCORED/UNKNOWN. Only checks from frozen independent checkers that are not the
    candidate's author count; repeated checks sharing an independence_key count once; disagreeing independent keys = CONTESTED."""
    if rep is None: return "UNKNOWN", None, "missing"
    if rep["status"] != "COMPLETED": return "UNKNOWN", None, rep["status"].lower()
    by_key, ignored = {}, 0
    for ref in rep["check_refs"]:
        c = store.read_artifact(ref)
        if (c.get("comparison"), c.get("candidate"), c.get("case_id"), c.get("output_ref"), c.get("evaluator_sha256")) != (
                rep["comparison"], rep["candidate"], rep["case_id"], rep["output_ref"], spec["evaluator"]["sha256"]) or c.get("output_type") != spec["output_type"]:
            ignored += 1; continue
        if not _counts(spec, c) or c["scope"] not in SCOPES[spec["output_type"]] or _receipt_problem(store, spec, c):
            ignored += 1; continue
        if spec["output_type"] == "research":
            srcs = c.get("reconciled_sources") or []
            try: ok = bool(srcs) and all(store.read_artifact(s) is not None for s in srcs)
            except (ValueError, OSError): ok = False
            if not ok: ignored += 1; continue
        if c["scope"] == "integrated_recheck":
            try: store.read_artifact(c.get("integrated_ref") or "")
            except (ValueError, OSError): ignored += 1; continue
        by_key.setdefault(c["independence_key"], []).append(c)
    if not by_key: return "UNKNOWN", None, f"no qualifying independent check ({ignored} ignored)"
    if spec["output_type"] == "scalar":
        means = [sum(c["value"] for c in cs) / len(cs) for cs in by_key.values()]
        return "SCORED", sum(means) / len(means), f"{len(by_key)} independent keys"
    keyv = {k: {c["verdict"] for c in cs} for k, cs in by_key.items()}
    allv = set().union(*keyv.values())
    if len(allv) > 1: return "UNKNOWN", None, f"contested across independent checks {sorted(keyv)}"
    v = allv.pop()
    return v, 1.0 if v == "PASS" else 0.0, f"{len(by_key)} independent keys, {ignored} ignored"


def evaluate(store, cid):
    """Pure read: the decision the frozen evidence supports. No writes."""
    spec, fref = frozen(store, cid)
    reasons = _pin_problems(store, spec)
    reports, effort = [], {"attempts": 0, "calls": 0, "wall_s": 0.0, "unknown_effort_attempts": 0}
    if any("recipe_case_refs" in L.metadata_of(store, h) for h in spec["candidates"]):
        from . import pantheon_selection_bridge as B
        try:
            retained = B.validate_report_history(store, spec)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            reasons.append("retained recipe reports: " + str(exc))
            retained = []
            effort = {"attempts": len(_outcome_refs(store, cid)), "calls": None, "wall_s": None,
                      "unknown_effort_attempts": len(_outcome_refs(store, cid))}
    else:
        retained = [_readable(store, ref, "report") for ref in _outcome_refs(store, cid)]
    for rep in retained:
        _need(rep.get("frozen_ref") == fref, "retained report is not bound to this freeze")
        reports.append(rep); effort["attempts"] += 1
        if rep.get("effort") is None: effort["unknown_effort_attempts"] += 1
        else: effort["calls"] += rep["effort"]["calls"]; effort["wall_s"] += rep["effort"]["wall_s"]
    latest = {}
    for rep in reports:
        k = (rep["candidate"], rep["case_id"])
        if k not in latest or rep["attempt"] > latest[k]["attempt"]: latest[k] = rep
    table, unknown = {}, []
    for h in spec["candidates"]:
        for c in spec["cases"]:
            v, val, why = _case_verdict(store, spec, latest.get((h, c["case_id"])))
            table[(h, c["case_id"])] = (v, val, why)
            if v == "UNKNOWN": unknown.append({"candidate": h, "case_id": c["case_id"], "why": why})
    sign = -1.0 if spec.get("direction") == "lower" else 1.0
    def group_scores(h, split):  # keyed by the frozen transitive component: renamed related copies/variants count once
        g = {}
        for c in spec["cases"]:
            if c["split"] == split:
                g.setdefault(c["component"], []).append(sign * table[(h, c["case_id"])][1])
        return {k: sum(v) / len(v) for k, v in g.items()}
    component_groups = {}
    for c in spec["cases"]: component_groups.setdefault(c["component"], set()).add(c["group"])
    out = {"comparison": cid, "frozen_ref": fref, "evidence_class": spec["evidence_class"], "output_type": spec["output_type"],
           "incumbent": spec["incumbent"], "effort": effort, "unknown": unknown, "retention_mode": spec.get("retention_mode", "independent"),
           "independent_dataset_holdout": spec.get("independent_dataset_holdout", True),
           "exposed_task_inputs": spec.get("exposed_task_inputs", []),
           "component_groups": {k: sorted(v) for k, v in sorted(component_groups.items())},
           "verdicts": [{"candidate": h, "case_id": c, "verdict": v, "value": val, "why": w} for (h, c), (v, val, w) in sorted(table.items())]}
    if unknown: reasons.append(f"{len(unknown)} assigned outcomes unknown/unfinished/unsupported")
    if reasons:
        return {**out, "decision": "INCONCLUSIVE", "winner": None, "reasons": reasons}
    scores = {h: group_scores(h, "evaluation") for h in spec["candidates"]}
    pair = {}
    for a in spec["candidates"]:
        for b in spec["candidates"]:
            if a != b:
                wins = sum(scores[a][g] > scores[b][g] for g in scores[a]); losses = sum(scores[a][g] < scores[b][g] for g in scores[a])
                pair[(a, b)] = (wins, losses)
    winners = [a for a in spec["candidates"] if all(pair[(a, b)][1] == 0 and pair[(a, b)][0] >= spec["min_groups"]
                                                    for b in spec["candidates"] if b != a)]
    out["group_scores"] = scores
    if len(winners) != 1:
        return {**out, "decision": "INCONCLUSIVE", "winner": None, "reasons": ["tie or insufficient independent group evidence"]}
    w, inc = winners[0], spec["incumbent"]
    if inc is not None and w != inc:
        rw, ri = group_scores(w, "retention"), group_scores(inc, "retention")
        reg = sorted(g for g in rw if rw[g] < ri[g])
        if reg: return {**out, "decision": "INCONCLUSIVE", "winner": None, "reasons": [f"winner regresses on independent retention groups {reg}"]}
    return {**out, "decision": "KEEP_INCUMBENT" if w == inc else "SELECTED", "winner": w, "reasons": []}


def decide(store, cid):
    """Persist the decision (comparison run -> ACCEPTED with the decision ref). Winner ACCEPTED, dominated challengers REJECTED,
    inconclusive leaves candidates untouched. Returns the decision record including its ref."""
    rs = RunStates(store)
    cur = rs.resume(cid)
    if cur["terminal"]:
        ref = [e for e in rs.events(cid) if e["to_state"] == "ACCEPTED"][0]["payload"]["decision_ref"]
        return {**_readable(store, ref, "decision"), "decision_ref": ref}
    d = evaluate(store, cid)
    ref = store.put_artifact({"kind": "selection_decision", **d})
    for s in {"ADMITTED": ("RUNNING", "CHECKPOINTED", "VERIFYING"), "RUNNING": ("CHECKPOINTED", "VERIFYING")}[cur["state"]]:
        rs.transition(cid, s, "decide-" + s.lower(), {})
    rs.transition(cid, "ACCEPTED", "decided", {"decision": d["decision"], "decision_ref": ref})
    spec, _ = frozen(store, cid)
    if d["decision"] in ("SELECTED", "KEEP_INCUMBENT"):  # losers stay retained as REJECTED evidence, never deleted
        for h in spec["candidates"]:
            if h == spec["incumbent"] or rs.resume(h)["terminal"]: continue
            L.record_result(store, h, "ACCEPTED" if h == d["winner"] else "REJECTED", None, [ref])
    return {**d, "decision_ref": ref}


# ---------------------------------------------------------------- activation / revert (shared checkpoint pipeline)
def _policy(spec, active, predecessor, cid, decision_ref, fixture, store=None):
    policy = {"kind": SELECTION_KIND, "requirement_sha256": spec["requirement_sha256"], "candidate_kind": spec["candidate_kind"],
            "active": active, "predecessor": predecessor, "comparison": cid, "decision_ref": decision_ref, "controlled_fixture": fixture}
    if spec["candidate_kind"] == "model_adapter":
        ref = L.metadata_of(store, active)["candidate_ref"]
        record = _readable(store, ref, "adapter candidate")
        policy.update(adapter_record_ref=ref, binding=record["binding"], requirement=spec["requirement"])
    return policy


def activate(store, cid, *, gate_input=None, fixture=False):
    """Activate a SELECTED winner. fixture=True only in a labelled fixture store (Checkpoints.promote_fixture); otherwise the production
    review_gate decides via Checkpoints.record_review + promote (refuses QUARANTINE/REJECT). Returns {checkpoint, incumbent_checkpoint}."""
    spec, _ = frozen(store, cid)
    bad = _pin_problems(store, spec)
    _need(not bad, "frozen pins no longer verify: " + "; ".join(bad))
    rs = RunStates(store)
    ev = [e for e in rs.events(cid) if e["to_state"] == "ACCEPTED"]
    _need(ev and ev[0]["payload"]["decision"] == "SELECTED", "activation needs a persisted SELECTED decision")
    dref = ev[0]["payload"]["decision_ref"]
    d = _readable(store, dref, "decision")
    if any("recipe_case_refs" in L.metadata_of(store, h) for h in spec["candidates"]):
        _need(fixture, "executed recipe-case trials are fixture-only")
        _need(evaluate(store, cid) == {k: v for k, v in d.items() if k != "kind"}, "executed recipe-case decision no longer reproduces")
    _need(d["winner"] and d["winner"] != spec["incumbent"] and d["comparison"] == cid, "decision does not select a challenger")
    _need(rs.resume(d["winner"])["state"] == "ACCEPTED", "winner candidate is not ACCEPTED in lineage")
    cp = Checkpoints(store)
    if fixture: _need(cp.is_fixture(), "fixture activation needs a labelled isolated fixture store")
    else:
        _need(spec["evidence_class"] == "natural", "controlled-fixture evidence can never activate outside a fixture store")
        _need(spec.get("independent_dataset_holdout", True), "same-source mechanism retention is not dataset-holdout evidence; no production activation")
    inc_ref = None
    if store.get("current_checkpoint") is None and spec["incumbent"] is not None:
        _need(fixture, "no active incumbent checkpoint; bootstrapping one is fixture-only here")
        inc_ref = cp.save(_policy(spec, spec["incumbent"], None, cid, dref, True, store), {"bootstrap_incumbent": spec["incumbent"]}, approved=True)
        cp.promote_fixture(inc_ref)
    ref = cp.save(_policy(spec, d["winner"], spec["incumbent"], cid, dref, fixture, store), {"decision_ref": dref}, approved=True)
    if not fixture:
        # Production: record the unchanged review_gate verdict only. Switching the governing checkpoint stays owner-only
        # (Checkpoints.promote outside this adapter); this adapter never promotes production policy.
        verdict = cp.record_review(ref, gate_input)
        return {"checkpoint": ref, "review": verdict, "promoted": False}
    cp.promote_fixture(ref)
    return {"checkpoint": ref, "incumbent_checkpoint": inc_ref or store.get("previous_checkpoint"), "promoted": True}


def revert(store, target_checkpoint, expected_current):
    Checkpoints(store).rollback_compatible(target_checkpoint, expected_current)
    return {"restored": target_checkpoint, "active": Checkpoints(store).current()["policy"]["active"]}


def active(store):
    cur = Checkpoints(store).current()
    pol = cur and cur["policy"]
    return pol if isinstance(pol, dict) and pol.get("kind") == SELECTION_KIND else None


# ---------------------------------------------------------------- route incumbent (instrumentation only; no route fit here)
def incumbent_route_decision(executor, task, requested_route, policy):
    """The ACTUAL production incumbent decision: orchestrator.Executor._decision (its real _route_checks + governor.decide) in the
    caller's real execution context (config, store, barriers, model identity probe), plus measured selection overhead.
    It does not rank, fit or replace anything; model_choice is source-model proposer ranking and is deliberately NOT used."""
    t = time.perf_counter()
    decision = executor._decision(task, requested_route, policy)
    return {"incumbent": "orchestrator.Executor._decision", "decision": decision, "selection_overhead_s": time.perf_counter() - t}


# ---------------------------------------------------------------- read-only access + CLI
class _ReadonlySnapshot(Store):
    # The database is a private copy, but self.artifacts is the real folder.
    def put_artifact(self, value): raise PermissionError("read-only snapshot")
    def unlink_artifact(self, ref): raise PermissionError("read-only snapshot")

    def close(self):
        try:
            self.db.close()
        finally:
            self._temporary.cleanup()


def open_readonly(root):
    """Frozen query-only snapshot; reads source bytes without opening SQLite there.

    SQLite mode=ro may still create WAL/SHM in the source directory. Copy a
    bounded, byte-stable main+WAL pair instead, then let SQLite recover/read the
    copy. Never use immutable=1 on a live WAL database (it ignores committed WAL).
    Busy/changing files fail closed after bounded retries rather than return a
    torn snapshot. Temporary sidecars exist only outside the source Store.
    """
    import tempfile
    p = Path(root) / "hive.sqlite3"
    if not p.is_file():
        raise FileNotFoundError(f"no store at {root}")
    s = _ReadonlySnapshot.__new__(_ReadonlySnapshot)
    s._read_only(root)
    def capture():
        result, remaining = {}, 512 << 20
        for path in (p, p.with_name(p.name + "-wal")):
            try:
                with path.open("rb") as stream:
                    data = stream.read(remaining + 1)
                if len(data) > remaining:
                    raise ValueError("read-only Store snapshot exceeds 512 MiB")
                remaining -= len(data)
                result[path.name] = data
            except FileNotFoundError:
                if path == p:
                    raise
                result[path.name] = None
        return result
    for _ in range(5):
        snapshot = capture()
        if snapshot == capture():
            break
    else:
        raise ValueError("Store changed during bounded read-only snapshot; retry")
    temporary = tempfile.TemporaryDirectory(prefix="hive-readonly-")
    try:
        for name, data in snapshot.items():
            if data is not None:
                (Path(temporary.name) / name).write_bytes(data)
        s._temporary = temporary
        s.db = sqlite3.connect((Path(temporary.name) / p.name).as_uri() + "?mode=ro", uri=True)
        s.db.row_factory = sqlite3.Row
        s.db.execute("PRAGMA query_only=ON")
        # no BEGIN: the copy is private, and readers (RunStates.resume) open their own transaction
        s.db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchall()   # fail here, not on the first query
        return s
    except BaseException:
        if "s" in locals() and hasattr(s, "db"):
            s.db.close()
        temporary.cleanup()
        raise


def status(root, cid=None):
    s = open_readonly(root)
    try:
        if cid is None:
            rows = s.db.execute("SELECT key FROM kv WHERE key LIKE 'selection/comparison/%' ORDER BY key").fetchall()
            return {"comparisons": [r[0].rsplit("/", 1)[1] for r in rows], "active": active(s) if s.get("current_checkpoint") else None}
        ev = s.db.execute("SELECT to_state, payload FROM run_events WHERE run_id=? ORDER BY seq DESC LIMIT 1", (cid,)).fetchone()
        return {"state": ev[0] if ev else None, "last_payload": json.loads(ev[1]) if ev else None, "evaluation": evaluate(s, cid)}
    finally:
        s.close()


def _outcome_module():
    try:
        from . import outcome_learning
        return outcome_learning, None
    except Exception as e:  # absent or mid-edit by its author: report, never crash the CLI
        return None, f"{type(e).__name__}: {e}"


def register_cli(sub):
    sp = sub.add_parser("selection", help="P08 learning/selection: read-only comparison status, grounded outcomes, readiness")
    c = sp.add_subparsers(dest="selection_command", required=True)
    c.add_parser("status").add_argument("--comparison")
    o = c.add_parser("outcomes", help="outcome_learning.collect over named task ids (read-only)"); o.add_argument("--task", action="append", required=True)
    c.add_parser("readiness", help="outcome_learning.readiness_snapshot (read-only; real route fit stays gated)")


def cli(args):
    if args.selection_command == "status":
        return status(args.store, args.comparison)
    mod, err = _outcome_module()
    fn = getattr(mod, "collect" if args.selection_command == "outcomes" else "readiness_snapshot", None) if mod else None
    if fn is None:
        return {"available": False, "reason": err or "outcome_learning lacks the agreed entry point"}
    return fn(args.store, args.task) if args.selection_command == "outcomes" else fn(args.store)
