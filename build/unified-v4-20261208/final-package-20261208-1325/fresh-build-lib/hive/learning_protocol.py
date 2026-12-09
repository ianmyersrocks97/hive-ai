"""PA-02 / X2: registered comparison protocol on the existing Store (via learning_records).

Pure calculations (no writes, no authority): paired_analysis, aa_noise, derive_protected_set, decide. `decide` returns a *calculation*: it never
promotes, never moves ACTIVE and never reads authority from a caller string; its outcome vocabulary is
  meets_criteria | rejected | inconclusive | pending | diagnostic_only
and `"promoted": False` is always present. Missing evidence is `pending`, never acceptance. A/A is an observed-noise diagnostic.

Stored records (immutable, namespaced, GUARDED: only the functions below write them; generic put_record refuses them):
  cohort (content-addressed frozen task list + family/module metadata), protected_set, aa_noise, prereg, holdout_ledger, analysis_result.
Freeze order enforced and re-checked: cohorts + protected_set + candidate + A/A  <  prereg commit  <  every run of the experiment.

Statistics: per-task paired differences of per-task pass rate (passes / seeds_per_task; failed, aborted, ineligible, inconclusive and
UNREGISTERED-task rows all stay accounted with a reason code); cluster-robust SE; percentile cluster bootstrap seeded from the prereg hash; exact
two-sided sign test. A gain criterion passes only if the bootstrap lower bound is above the threshold AND the exact sign p < alpha (= 1 - interval)
AND the precommitted number of independent clusters (analysis.min_clusters) is reached. Clusters come ONLY from frozen cohort metadata
(family/module); a task_family label is never passed off as family_module. Unknown measurements stay None (-> pending), never zero-filled.
Scope limits (honest): intervals describe THIS task set; with n tasks only the gains in `detectable_gain` are detectable at 80% power / 5% two-sided
(planning approximation); the A/A margin is observed noise, not a false-positive bound; engineering fixtures prove machinery, not learning.
"""
from __future__ import annotations

import hashlib
import math
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from . import learning_records as R
from .storage import _json

COHORTS = ("validation", "old", "protected", "final")
FROZEN_ROLES = ("validation", "old", "final")
SOURCE_REF_KEYS = ("source_manifest_ref", "source_ref", "source_revision_and_digest")  # keys an output/evaluation artifact may carry
_ART = re.compile(r"artifacts/[0-9a-f]{64}\.json")
Z_ALPHA, Z_BETA = 1.959964, 0.841621


class ProtocolError(ValueError):
    pass


def analysis_script_sha256():
    """Hash of this analysis module's bytes; a prereg commits to it, so any later edit of the analysis needs a new prereg."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _sha(v): return hashlib.sha256(_json(v).encode()).hexdigest()
def _iso(t): return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def detectable_gain(n_tasks, d):
    """Planning approximation (normal, 80% power, two-sided 5%): smallest detectable paired gain when a share `d` of tasks differ."""
    k = (Z_ALPHA + Z_BETA) ** 2
    return math.sqrt(k * d / (n_tasks + k))


# ---------------------------------------------------------------- frozen cohorts (F06/F12)
def _tasks(v, f):
    if not isinstance(v, list) or not v: R._fail(f, "must be a non-empty list of {task_id, family, module}")
    out = []
    for i, t in enumerate(v):
        if not isinstance(t, dict) or set(t) - {"task_id", "family", "module"}: R._fail(f"{f}[{i}]", "must be {task_id, family, module}")
        out.append({"task_id": R._str(False)(t.get("task_id"), f"{f}[{i}].task_id"), "family": R._str(False)(t.get("family"), f"{f}[{i}].family"),
                    "module": R._str()(t.get("module"), f"{f}[{i}].module")})
    ids = [t["task_id"] for t in out]
    if len(set(ids)) != len(ids): R._fail(f, "duplicate task ids")
    return sorted(out, key=lambda t: t["task_id"])


def cohort_digest(role, tasks):
    return _sha({"role": role, "tasks": tasks})


def _cohort_extra(b):
    if b["cohort_sha256"] != cohort_digest(b["role"], b["tasks"]) or b["cohort_id"] != b["cohort_sha256"]:
        R._fail("cohort_id", "must equal the sha256 of the frozen role + task list (content-addressed)")


R.register_kind("cohort", R.Kind("cohort_id", {
    "cohort_id": (R._hex(64, False), R._REQ), "role": (R._enum(*FROZEN_ROLES), R._REQ), "tasks": (_tasks, R._REQ), "cohort_sha256": (R._hex(64, False), R._REQ),
}, _cohort_extra, guarded=True))


def put_cohort(store, role, tasks):
    """Freeze a task list with its family/module metadata as a content-addressed record (idempotent). Do this BEFORE the prereg commit."""
    norm = _tasks(list(tasks.values()) if isinstance(tasks, dict) else tasks, "tasks")
    d = cohort_digest(role, norm)
    return R.put_guarded(store, "cohort", {"cohort_id": d, "role": role, "tasks": norm, "cohort_sha256": d})


# ---------------------------------------------------------------- stored kinds
_num = R._num


def _old_margin(v, f):
    return v if v is None or v == "delta" else _num(False, 0.0)(v, f)


def _resource_tradeoff(v, f):
    if v is None: return None
    if not (isinstance(v, dict) and set(v) == {"rationale"} and isinstance(v["rationale"], str) and v["rationale"].strip()): R._fail(f, "must be null or {rationale: non-empty text}")
    return v


R.register_kind("prereg", R.Kind("prereg_id", {
    "prereg_id": (R._str(False), R._REQ), "experiment_id": (R._str(), None), "hypothesis": (R._str(), None), "arms": (R._strs, []),
    "primary_metric": (R._enum("paired_pass_rate_difference"), "paired_pass_rate_difference"),
    "cohorts": (R._obj({k: R._str() for k in COHORTS}), {k: None for k in COHORTS}),  # validation/old/final = cohort ids; protected = protected_set id
    "n_tasks": (R._int(1), None), "seeds_per_task": (R._int(1), None),
    "analysis": (R._obj({"unit": R._enum("task", null=True), "cluster": R._enum("family_module", "task_family", null=True),
                         "test": R._enum("exact_sign_test_or_paired_bootstrap", null=True), "interval": _num(True, 0.0, 1.0, True),
                         "bootstrap_resamples": R._int(1), "min_clusters": R._int(1)}),
                 {"unit": "task", "cluster": "family_module", "test": "exact_sign_test_or_paired_bootstrap", "interval": 0.90, "bootstrap_resamples": None, "min_clusters": 2}),
    "promote_if": (R._obj({"validation_gain_lower_bound_gt": _num(True), "old_cohort_decline_upper_bound_lt": _old_margin,
                           "protected_regression_failures_eq": R._int(0), "wall_time_ratio_lt": _num(True, 0.0, None, True),
                           "active_context_tokens_ratio_lt": _num(True, 0.0, None, True), "final_cohort_point_estimate_gt": _num(True),
                           "resource_tradeoff": _resource_tradeoff}),
                    {"validation_gain_lower_bound_gt": None, "old_cohort_decline_upper_bound_lt": None, "protected_regression_failures_eq": None,
                     "wall_time_ratio_lt": None, "active_context_tokens_ratio_lt": None, "final_cohort_point_estimate_gt": None, "resource_tradeoff": None}),
    "stop_rule": (R._enum("fixed_n", "successive_halving", null=True), None),
    "aa_noise_ref": (R._str(), None), "analysis_script_sha256": (R._hex(64), None),
    "incumbent_arm": (R._str(), None), "candidate_arm": (R._str(), None), "required_superiority_over": (R._strs, []),
    "candidate_id": (R._str(), None),  # stored candidate record this experiment evaluates (base manifest + source binding live there)
    "committed_at": (R._str(), None), "prereg_sha256": (R._hex(64), None),
}, guarded=True))

R.register_kind("aa_noise", R.Kind("aa_id", {
    "aa_id": (R._str(False), R._REQ), "manifest_id": (R._hex(64), None), "cohort_ref": (R._str(), None), "n_tasks": (R._int(0, False), R._REQ),
    "seeds_per_task": (R._int(1, False), R._REQ), "mean_diff": (_num(True), None), "sd_paired_diff": (_num(True, 0.0), None),
    "se_task": (_num(True, 0.0), None), "se_cluster": (_num(True, 0.0), None), "flaky_tasks": (R._any, []), "denominators": (R._any, {}),
    "problems": (R._any, []), "analysis_script_sha256": (R._hex(64, False), R._REQ), "diagnostic_only": (R._bool, True),
}, guarded=True))

R.register_kind("protected_set", R.Kind("protected_set_id", {
    "protected_set_id": (R._str(False), R._REQ), "parent_id": (R._str(), None), "members": (R._strs, []), "excluded": (R._any, []),
    "carried_forward": (R._strs, []), "dropped_from_parent": (R._any, []), "seeds_per_task": (R._int(1, False), R._REQ),
}, guarded=True))

R.register_kind("holdout_ledger", R.Kind("ledger_id", {
    "ledger_id": (R._str(False), R._REQ), "cohort_ref": (R._str(False), R._REQ), "experiment_id": (R._str(False), R._REQ), "consumed_at": (R._str(), None),
}, guarded=True))

R.register_kind("analysis_result", R.Kind("analysis_id", {
    "analysis_id": (R._str(False), R._REQ), "prereg_id": (R._str(False), R._REQ), "prereg_sha256": (R._hex(64, False), R._REQ),
    "analysis_script_sha256": (R._hex(64, False), R._REQ), "episode_ids": (R._strs, []), "expected_tasks": (R._any, {}), "cohort_digests": (R._any, {}),
    "inputs_sha256": (R._hex(64, False), R._REQ), "decision": (R._any, {}),
}, guarded=True))


def store_aa_noise(store, aa):
    return R.put_guarded(store, "aa_noise", aa)


def store_protected_set(store, ps):
    return R.put_guarded(store, "protected_set", ps)


def prereg_hash(body):
    """Hash of the committed pre-registration content (excluding the system-assigned commit time and the hash itself)."""
    return _sha({k: v for k, v in body.items() if k not in ("committed_at", "prereg_sha256")})


PREREG_FIELDS = ("hypothesis", "arms", "n_tasks", "seeds_per_task", "aa_noise_ref", "analysis_script_sha256", "incumbent_arm", "candidate_arm", "candidate_id", "experiment_id")


def prereg_structure_problems(b):
    """Pure structural rules, checked at commit AND re-checked inside decide (a prereg that skipped commit cannot meet criteria)."""
    p = [f"{f} required" for f in PREREG_FIELDS if b.get(f) in (None, [], {})]
    p += [f"cohorts.{k} required" for k in COHORTS if b["cohorts"].get(k) is None]
    p += [f"analysis.{k} required" for k, v in b["analysis"].items() if v is None]
    p += [f"promote_if.{k} required" for k, v in b["promote_if"].items() if v is None and k != "resource_tradeoff"]
    if b["stop_rule"] != "fixed_n": p.append("stop_rule must be fixed_n (successive_halving is not implemented in this foundation)")
    for a in (b["incumbent_arm"], b["candidate_arm"], *b["required_superiority_over"]):
        if a and a not in b["arms"]: p.append(f"arm {a!r} is not among the declared arms")
    if b["incumbent_arm"] and b["incumbent_arm"] == b["candidate_arm"]: p.append("candidate arm equals the incumbent arm")
    if b["candidate_arm"] == "B3" and not {"B0", "B1", "B2"} <= set(b["required_superiority_over"]) | {b["incumbent_arm"]}:
        p.append("A1 rule: B3 must be required to beat B0, B1 and B2")
    pi = b["promote_if"]
    if pi["protected_regression_failures_eq"] not in (None, 0): p.append("protected_regression_failures_eq must be 0")
    for k in ("validation_gain_lower_bound_gt", "final_cohort_point_estimate_gt"):
        if pi[k] is not None and pi[k] < 0: p.append(f"promote_if.{k} must be >= 0")
    return p


def resolve_cohorts(store, prereg):
    """{validation,old,final: cohort record, protected: protected_set record} from the store; a missing one is None, an unverifiable one is
    {"_error": reason} (decide turns that into a failed criterion, never a silent skip)."""
    out = {}
    for name in COHORTS:
        ref = prereg["cohorts"].get(name)
        kind = "protected_set" if name == "protected" else "cohort"
        try: out[name] = R.get_record(store, kind, ref) if ref else None
        except (R.RecordError, ValueError, OSError) as e: out[name] = {"_error": str(e)}
    return out


def source_problems(store, ref):
    """Directly read the candidate's source artifact (hash-verified by Store.read_artifact; no graph walk) and refuse a missing, malformed,
    tampered or non-object source, and a manifest-shaped source that is unbuilt (placeholder id) or does not hash to its own id."""
    if not isinstance(ref, str) or not _ART.fullmatch(ref): return ["candidate source is not an artifact ref (artifacts/<sha256>.json)"]
    try: obj = store.read_artifact(ref)
    except (ValueError, OSError) as e: return [f"candidate source artifact unreadable or tampered ({type(e).__name__})"]
    if not isinstance(obj, dict) or not obj: return ["candidate source artifact is not a non-empty JSON object"]
    if "manifest_id" in obj:
        mid = obj["manifest_id"]
        if not isinstance(mid, str) or mid == "0" * 64 or mid != _sha({k: v for k, v in obj.items() if k != "manifest_id"}):
            return ["candidate source is an unbuilt/invalid manifest (does not hash to its manifest_id)"]
    return []


def candidate_problems(store, cand, experiment_id=None):
    """Everything about a stored candidate that must hold before it can be evaluated or activated (owner-store authority; no approval flow here):
    readable hash-verified source artifact, a verified built incumbent manifest, and -- when present -- training_episode_ids that are stored,
    trainable (train_eligible, training partition, untainted) and not episodes of this experiment (no train/eval leakage)."""
    from . import learning_manifest as M
    p = ["candidate has no source binding (patch_or_artifact_ref)"] if not cand["patch_or_artifact_ref"] else source_problems(store, cand["patch_or_artifact_ref"])
    base = cand["base_manifest_id"]
    if not base: p.append("candidate has no base_manifest_id")
    else:
        try:
            m = M.verify_manifest(store, base)
            if m["manifest_id"] == M.PLACEHOLDER: p.append("candidate.base_manifest_id is an unbuilt placeholder manifest")
        except (KeyError, R.RecordError, ValueError, OSError): p.append("candidate.base_manifest_id names no stored, verifying manifest")
    for eid in cand["training_episode_ids"]:
        try: e = R.get_record(store, "episode", eid)
        except (R.RecordError, ValueError, OSError): e = None
        if e is None: p.append(f"candidate training episode {eid!r} is not a stored, verifying episode")
        elif not e["train_eligible"] or e["tainted"] or e["partition"] not in R.TRAIN_PARTITIONS: p.append(f"candidate training episode {eid!r} is not trainable")
        elif experiment_id is not None and e["experiment_id"] == experiment_id: p.append(f"candidate training episode {eid!r} belongs to the evaluated experiment")
    return p


def _commit_problems(store, b):
    p = prereg_structure_problems(b)
    if b["analysis_script_sha256"] and b["analysis_script_sha256"] != analysis_script_sha256(): p.append("analysis_script_sha256 does not match the analysis module")
    if b["aa_noise_ref"] and R.get_record(store, "aa_noise", b["aa_noise_ref"]) is None: p.append("aa_noise_ref names no stored A/A record")
    cohorts = resolve_cohorts(store, b)
    for name in COHORTS:
        c = cohorts[name]
        if c is None or "_error" in c: p.append(f"cohorts.{name} is not a stored, verified {'protected_set' if name == 'protected' else 'cohort'} record")
        elif name != "protected" and c["role"] != name: p.append(f"cohorts.{name} refers to a {c['role']} cohort")
        elif name == "protected" and not c["members"]: p.append("protected set is empty; needs review before a promotion comparison")
    ok = all(cohorts[n] and "_error" not in cohorts[n] for n in COHORTS)
    if ok:
        if b["n_tasks"] != len(cohorts["validation"]["tasks"]): p.append(f"n_tasks {b['n_tasks']} != frozen validation cohort size {len(cohorts['validation']['tasks'])}")
        tasks = [t for n in FROZEN_ROLES for t in cohorts[n]["tasks"]]
        if len({t["task_id"] for t in tasks}) != len(tasks): p.append("a task id appears in more than one frozen cohort (partition roles must be disjoint)")
        if b["analysis"]["cluster"] == "family_module" and any(t["module"] is None for t in tasks): p.append("family_module clustering needs module metadata on every frozen task")
        if b["analysis"]["min_clusters"] and len({_cluster(t, b["analysis"]["cluster"]) for t in cohorts["validation"]["tasks"]}) < b["analysis"]["min_clusters"]:
            p.append("the frozen validation cohort has fewer clusters than analysis.min_clusters")
    led = b["cohorts"]["final"] and R.get_record(store, "holdout_ledger", b["cohorts"]["final"])
    if led and led["experiment_id"] != b["experiment_id"]: p.append("final cohort already consumed by another experiment; reserve a fresh one-use cohort")
    cand = R.get_record(store, "candidate", b["candidate_id"]) if b["candidate_id"] else None
    if b["candidate_id"] and cand is None: p.append("candidate_id names no stored candidate record")
    elif cand is not None:
        p += candidate_problems(store, cand, b["experiment_id"])
        if cand["prereg_ref"] not in (None, b["prereg_id"]): p.append("candidate.prereg_ref names another prereg")
    return p


def _cluster(task, mode):
    return f"{task['family']}/{task['module']}" if mode == "family_module" and task.get("module") else task["family"] if mode == "task_family" else None


def commit_prereg(store, prereg, *, clock=time.time):
    """Hash-commit a preregistration BEFORE any candidate run. committed_at is assigned here (callers cannot backdate); identical re-commit is an
    idempotent duplicate, different content under the same id is RecordConflict. A/A, cohorts, protected set and candidate must already be stored."""
    body = R.validate("prereg", prereg)
    if body["committed_at"] is not None or body["prereg_sha256"] is not None: raise ProtocolError("committed_at / prereg_sha256 are assigned at commit")
    problems = _commit_problems(store, body)
    if problems: raise ProtocolError("prereg refused: " + "; ".join(problems))
    sha = prereg_hash(body)
    old = R.get_record(store, "prereg", body["prereg_id"])
    if old is not None:
        if old["prereg_sha256"] != sha: raise R.RecordConflict(f"prereg {body['prereg_id']!r} is immutable; content differs")
        return {**R.put_guarded(store, "prereg", old), "prereg_sha256": sha, "committed_at": old["committed_at"]}
    body["committed_at"], body["prereg_sha256"] = _iso(clock()), sha
    return {**R.put_guarded(store, "prereg", body), "prereg_sha256": sha, "committed_at": body["committed_at"]}


def consume_final_cohort(store, cohort_ref, experiment_id, *, clock=time.time):
    """One-use final cohort ledger over a stored final cohort: first experiment wins; the same experiment is idempotent; any other raises."""
    c = R.get_record(store, "cohort", cohort_ref)
    if c is None or c["role"] != "final": raise ProtocolError(f"{cohort_ref!r} is not a stored final cohort")
    led = R.get_record(store, "holdout_ledger", cohort_ref)
    if led is None:
        led = {"ledger_id": cohort_ref, "cohort_ref": cohort_ref, "experiment_id": experiment_id, "consumed_at": _iso(clock())}
    elif led["experiment_id"] != experiment_id:
        raise R.RecordConflict(f"final cohort {cohort_ref!r} already consumed by {led['experiment_id']!r}")
    return R.put_guarded(store, "holdout_ledger", led)


def episodes_of(store, experiment_id):
    return [e for e in (R.get_record(store, "episode", i) for i in R.list_ids(store, "episode")) if e["experiment_id"] == experiment_id]


def verify_prereg_order(store, prereg_id):
    """A/A, frozen cohorts, protected set and candidate < prereg commit < every run of the experiment (event sequence AND timestamps)."""
    pre = R.get_record(store, "prereg", prereg_id)
    if pre is None: return {"ok": None, "violations": ["prereg not found"]}
    pseq, v = R.record_seq(store, "prereg", prereg_id), []
    deps = [("aa_noise", pre["aa_noise_ref"]), ("cohort", pre["cohorts"]["validation"]), ("cohort", pre["cohorts"]["old"]), ("cohort", pre["cohorts"]["final"]),
            ("protected_set", pre["cohorts"]["protected"]), ("candidate", pre["candidate_id"])]
    for kind, rid in deps:
        s = R.record_seq(store, kind, rid) if rid else None
        if s is None or s >= pseq: v.append(f"{kind} {rid!r} was not stored before the prereg commit")
    first = None
    for e in episodes_of(store, pre["experiment_id"]):
        s = R.record_seq(store, "episode", e["episode_id"])
        first = s if first is None else min(first, s)
        if s <= pseq: v.append(f"episode {e['episode_id']} recorded before the prereg commit")
        elif e["created_at"] and pre["committed_at"]:
            try:
                if R._parse_time(e["created_at"]) < R._parse_time(pre["committed_at"]): v.append(f"episode {e['episode_id']} created_at precedes prereg committed_at")
            except (ValueError, TypeError): v.append(f"episode {e['episode_id']} created_at unparseable")
    return {"ok": not v, "prereg_seq": pseq, "first_run_seq": first, "violations": v}


def admit_episode(store, episode, **kw):
    """Write an experiment episode only after its experiment has a committed prereg (use instead of put_episode for comparison runs)."""
    exp = episode.get("experiment_id") if isinstance(episode, dict) else None
    if exp is not None and not any(R.get_record(store, "prereg", i)["experiment_id"] == exp for i in R.list_ids(store, "prereg")):
        raise ProtocolError(f"experiment {exp!r} has no committed prereg; no candidate run may be recorded")
    return R.put_episode(store, episode, **kw)


# ---------------------------------------------------------------- candidate / source binding (F10 + Sol seam)
_BAD = object()
# Explicit, public source-binding schema. Source values are read ONLY from these top-level keys of an evidence artifact, and the walk may hop
# ONLY along these keys (evaluated output / checks / receipts). Nothing else is ever followed or scanned: not frozen specs, cases, hidden_refs,
# task data, nested objects, or any other artifact-valued field. The walk is bounded in depth and node count.
SOURCE_REF_KEYS = ("source_manifest_ref", "source_ref", "source_revision_and_digest")
FOLLOW_KEYS = ("output_ref", "check_refs", "receipt_refs")
MAX_BINDING_DEPTH, MAX_BINDING_NODES = 3, 64


def _source_values(store, refs, memo, source_keys=SOURCE_REF_KEYS, follow_keys=FOLLOW_KEYS):
    """(values, unreadable) for the episode's outcome/evaluation artifacts: top-level source_keys values of each visited artifact; hops only
    through follow_keys (string or list of artifact refs). Never touches any other ref (no hidden_refs / frozen / case / task-data reads)."""
    found, bad, seen = [], [], set()
    level = [r for r in refs if isinstance(r, str)]
    for _ in range(MAX_BINDING_DEPTH + 1):
        nxt = []
        for r in level:
            if not _ART.fullmatch(r) or r in seen or len(seen) >= MAX_BINDING_NODES: continue
            seen.add(r)
            if r not in memo:
                try: memo[r] = store.read_artifact(r)
                except (ValueError, OSError): memo[r] = _BAD
            obj = memo[r]
            if obj is _BAD: bad.append(r); continue
            if not isinstance(obj, dict): continue
            found += [obj[k] for k in source_keys if isinstance(obj.get(k), str)]
            for k in follow_keys:
                v = obj.get(k)
                nxt += [v] if isinstance(v, str) else [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
        level = nxt
    return found, bad


def verify_candidate_binding(store, prereg_id, episode_ids=None):
    """Bind prereg -> candidate -> episodes. The candidate record names the source (patch_or_artifact_ref) and the incumbent (base_manifest_id).
    Every candidate-arm episode must carry that exact source in source_revision_and_digest, ONE common non-null manifest_id (the to-manifest), and
    an outcome/evaluation artifact chain (outcome_refs -> only FOLLOW_KEYS hops) that itself carries the same source ref under one of SOURCE_REF_KEYS (none may carry a different one).
    Every incumbent-arm episode's manifest_id must equal candidate.base_manifest_id. Fails closed."""
    pre = R.get_record(store, "prereg", prereg_id)
    if pre is None: return {"ok": False, "problems": ["prereg not found"], "to_manifest_id": None, "from_manifest_id": None}
    cand = R.get_record(store, "candidate", pre["candidate_id"]) if pre["candidate_id"] else None
    if cand is None: return {"ok": False, "problems": ["prereg candidate record not found"], "to_manifest_id": None, "from_manifest_id": None}
    src, base = cand["patch_or_artifact_ref"], cand["base_manifest_id"]
    p = candidate_problems(store, cand, pre["experiment_id"])
    if cand["prereg_ref"] not in (None, prereg_id): p.append("candidate.prereg_ref names another prereg")
    eps = [e for e in episodes_of(store, pre["experiment_id"]) if episode_ids is None or e["episode_id"] in episode_ids]
    cands = [e for e in eps if e["arm"] == pre["candidate_arm"]]
    if not cands: p.append("no candidate-arm episodes")
    tos = {e["manifest_id"] for e in cands}
    if len(tos) != 1 or None in tos: p.append(f"candidate-arm episodes must share one non-null manifest_id, found {sorted(map(str, tos))}")
    to = next(iter(tos)) if len(tos) == 1 else None
    p += [f"incumbent episode {e['episode_id']} manifest_id != candidate.base_manifest_id" for e in eps if e["arm"] == pre["incumbent_arm"] and e["manifest_id"] != base][:3]
    memo = {}
    for e in cands:
        if e["source_revision_and_digest"] != src: p.append(f"episode {e['episode_id']} source_revision_and_digest != candidate source"); continue
        vals, bad = _source_values(store, e["outcome_refs"], memo)
        if bad: p.append(f"episode {e['episode_id']} outcome artifact unverifiable")
        elif any(v != src for v in vals): p.append(f"episode {e['episode_id']} outcome/evaluation artifacts carry a different source ref")
        elif src not in vals: p.append(f"episode {e['episode_id']} outcome/evaluation artifacts do not carry the candidate source ref")
        if len(p) > 20: break
    return {"ok": not p, "problems": p[:10], "to_manifest_id": to, "from_manifest_id": base}


# ---------------------------------------------------------------- rows (analysis inputs) from stored episodes
def episode_row(e, resources=None):
    """One analysis row. Anything not a clean pass stays a row (denominator) with a status + reason code. No cluster here: clustering comes
    from the frozen cohort metadata only."""
    reason, status = e["checker_reason_code"], None
    if e["human_intervened"]: status, reason = "ineligible", "human_intervened"
    elif "hit" in (e["canary_scan"], e["secret_scan"]): status, reason = "ineligible", "canary_hit" if e["canary_scan"] == "hit" else "secret_hit"
    elif e["verdict"] == "passed": status = "passed"
    elif e["verdict"] == "failed": status = "failed"
    elif e["verdict"] == "pending": status = "pending"
    else: status = "aborted" if (reason or "").startswith("aborted") else "ineligible" if (reason or "").startswith("ineligible") else "inconclusive"
    r = resources or {}
    return {"episode_id": e["episode_id"], "cohort": e["partition"], "task_id": e["task_variant"], "family": e["task_family"],
            "arm": e["arm"], "seed": e["seed"], "attempt": e["attempt_index"], "status": status, "reason": reason,
            "wall_s": r.get("wall_s"), "tokens": r.get("active_context_tokens")}


def rows_from_store(store, experiment_id, episode_ids=None):
    rows = []
    for e in episodes_of(store, experiment_id):
        if episode_ids is not None and e["episode_id"] not in episode_ids: continue
        res = store.read_artifact(e["resource_metrics_ref"]) if e["resource_metrics_ref"] else None
        rows.append(episode_row(e, res))
    return sorted(rows, key=lambda r: r["episode_id"])


# ---------------------------------------------------------------- statistics
def exact_sign_p(pos, neg):
    n = pos + neg
    if n == 0: return 1.0
    k = min(pos, neg)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def _group(rows, cohort, arm, tasks):
    """{task: {seed: outcome}} for an arm; outcome = {passed, status, reason, wall, tokens}. Duplicates (attempts) merge only for B1
    (best-of-k, cost summed); duplicates anywhere else are a problem."""
    out, problems, cells = {}, [], {}
    tset = set(tasks)
    for r in rows:
        if r["cohort"] == cohort and r["arm"] == arm and r["task_id"] in tset: cells.setdefault((r["task_id"], r["seed"]), []).append(r)
    for (t, s), rs in sorted(cells.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        rs = sorted(rs, key=lambda r: r["attempt"])
        if s is None: problems.append({"code": "seed_unknown", "task": t, "arm": arm}); continue
        if len(rs) > 1 and arm != "B1": problems.append({"code": "duplicate_attempts", "task": t, "arm": arm, "seed": s}); continue
        last = rs[-1]
        if any(r["status"] == "pending" for r in rs): problems.append({"code": "pending_run", "task": t, "arm": arm, "seed": s}); continue
        ok = any(r["status"] == "passed" for r in rs)
        if not ok and not last["reason"]: problems.append({"code": "missing_reason_code", "task": t, "arm": arm, "seed": s})
        w = [r["wall_s"] for r in rs]; k = [r["tokens"] for r in rs]
        out.setdefault(t, {})[s] = {"passed": ok, "status": "passed" if ok else last["status"], "reason": None if ok else last["reason"],
                                    "wall": None if any(x is None for x in w) else sum(w), "tokens": None if any(x is None for x in k) else sum(k)}
    return out, problems


def denominators(rows, cohort, arm, tasks, seeds_per_task):
    """Explicit denominators: every expected (task, seed) cell, with failed/aborted/ineligible/inconclusive counted and reason-coded."""
    g, _ = _group(rows, cohort, arm, tasks)
    d = {"expected": len(tasks) * seeds_per_task, "recorded": 0, "passed": 0, "failed": 0, "aborted": 0, "ineligible": 0, "inconclusive": 0, "missing": 0, "reasons": {}}
    for t in tasks:
        for s, o in (g.get(t) or {}).items():
            d["recorded"] += 1; d[o["status"] if o["status"] in d else "inconclusive"] += 1
            if not o["passed"]: d["reasons"][o["reason"] or "none"] = d["reasons"].get(o["reason"] or "none", 0) + 1
    d["missing"] = d["expected"] - d["recorded"]
    return d


def _rates(rows, cohort, arm, tasks, seeds_per_task):
    g, problems = _group(rows, cohort, arm, tasks)
    rates, seeds = {}, {}
    for t in tasks:
        cells = g.get(t, {})
        if len(cells) != seeds_per_task: problems.append({"code": "missing_or_extra_runs", "task": t, "arm": arm, "have": len(cells), "need": seeds_per_task}); continue
        seeds[t] = sorted(cells); rates[t] = sum(o["passed"] for o in cells.values()) / seeds_per_task
    return rates, seeds, problems


def _quantile_ci(vals, interval):
    vals = sorted(vals); a = (1 - interval) / 2
    return vals[int(a * len(vals))], vals[min(len(vals) - 1, int((1 - a) * len(vals)))]


def paired_analysis(rows, cohort, arm_a, arm_b, tasks, seeds_per_task, interval, resamples, key, match_seeds=True, cluster_of=None):
    """diff = rate(arm_b) - rate(arm_a) per task. problems != [] -> every statistic is None (pending, never partial).
    match_seeds=True (arm comparisons) requires identical seed sets per task; the A/A diagnostic pairs by task only (independent schedules).
    cluster_of = {task: cluster} from FROZEN cohort metadata; None = clusters unknown (cluster SE and interval stay None)."""
    ra, sa, pa = _rates(rows, cohort, arm_a, tasks, seeds_per_task)
    rb, sb, pb = _rates(rows, cohort, arm_b, tasks, seeds_per_task)
    problems = pa + pb + [{"code": "seed_mismatch", "task": t} for t in tasks if match_seeds and t in sa and t in sb and sa[t] != sb[t]]
    if cluster_of is not None: problems += [{"code": "cluster_metadata_missing", "task": t} for t in sorted(tasks) if cluster_of.get(t) is None]
    base = {"cohort": cohort, "arm_a": arm_a, "arm_b": arm_b, "n_tasks": len(tasks), "problems": problems, "mean_diff": None, "se_cluster": None, "se_task": None,
            "ci": None, "n_clusters": None, "sign_test_p": None, "n_better": None, "n_worse": None, "n_tied": None, "sd_paired_diff": None, "diffs": None}
    if problems or not tasks: return base
    diffs = {t: rb[t] - ra[t] for t in sorted(tasks)}
    n, mean = len(diffs), sum(diffs.values()) / len(diffs)
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs.values()) / (n - 1)) if n > 1 else None
    G = se_c = ci = None
    if cluster_of is not None:
        clusters = {}
        for t, d in diffs.items(): clusters.setdefault(cluster_of[t], []).append(d)
        cl = [(sum(v), len(v)) for _, v in sorted(clusters.items())]
        G = len(cl)
        if G > 1:
            se_c = math.sqrt(G / (G - 1) * sum((s - mean * m) ** 2 for s, m in cl)) / n
            rng = random.Random(int(hashlib.sha256(f"{key}|{cohort}|{arm_a}|{arm_b}".encode()).hexdigest()[:16], 16))
            boots = []
            for _ in range(resamples):
                pick = [cl[rng.randrange(G)] for _ in range(G)]
                boots.append(sum(s for s, _ in pick) / sum(m for _, m in pick))
            ci = _quantile_ci(boots, interval)
    pos, neg = sum(d > 0 for d in diffs.values()), sum(d < 0 for d in diffs.values())
    rnd = lambda x: None if x is None else round(x, 12)
    return {**base, "mean_diff": rnd(mean), "se_cluster": rnd(se_c), "se_task": rnd(sd / math.sqrt(n)) if sd is not None else None, "sd_paired_diff": rnd(sd),
            "ci": None if ci is None else [rnd(ci[0]), rnd(ci[1])], "n_clusters": G, "sign_test_p": rnd(exact_sign_p(pos, neg)),
            "n_better": pos, "n_worse": neg, "n_tied": n - pos - neg, "diffs": {t: rnd(d) for t, d in diffs.items()}}


def aa_noise(rows_a, rows_b, *, aa_id, cohort, tasks, seeds_per_task, interval=0.90, resamples=2000, manifest_id=None, cohort_ref=None, cluster_of=None):
    """Observed-noise diagnostic from the pinned incumbent run against itself with two independent seed schedules (task-paired). Returns a record
    body for kind aa_noise (store with store_aa_noise). diagnostic_only is always True. cluster_of (frozen metadata) enables the cluster SE; without
    it se_cluster stays null and only the per-task SE is reported."""
    relabel = lambda rows, name: [{**r, "arm": name} for r in rows]
    rows = relabel(rows_a, "AA_A") + relabel(rows_b, "AA_B")
    an = paired_analysis(rows, cohort, "AA_A", "AA_B", tasks, seeds_per_task, interval, resamples, "aa:" + aa_id, match_seeds=False, cluster_of=cluster_of)
    flaky = []
    if not an["problems"]:
        ra = _rates(rows, cohort, "AA_A", tasks, seeds_per_task)[0]; rb = _rates(rows, cohort, "AA_B", tasks, seeds_per_task)[0]
        for t in sorted(tasks):
            if not (ra[t] in (0.0, 1.0) and rb[t] in (0.0, 1.0) and ra[t] == rb[t]): flaky.append({"task": t, "reason": "aa_flaky", "rate_a": ra[t], "rate_b": rb[t]})
    return {"aa_id": aa_id, "manifest_id": manifest_id, "cohort_ref": cohort_ref, "n_tasks": len(tasks), "seeds_per_task": seeds_per_task,
            "mean_diff": an["mean_diff"], "sd_paired_diff": an["sd_paired_diff"], "se_task": an["se_task"], "se_cluster": an["se_cluster"], "flaky_tasks": flaky,
            "denominators": {"AA_A": denominators(rows, cohort, "AA_A", tasks, seeds_per_task), "AA_B": denominators(rows, cohort, "AA_B", tasks, seeds_per_task)},
            "problems": an["problems"], "analysis_script_sha256": analysis_script_sha256(), "diagnostic_only": True}


def derive_protected_set(incumbent_rows, aa, *, protected_set_id, cohort, tasks, seeds_per_task, parent=None):
    """G1: every task the incumbent passes on ALL seeds, minus A/A-flaky tasks (listed with a reason, never silently dropped). Members of a
    parent revision that are absent now are reported in dropped_from_parent with a reason; the parent revision itself is preserved.
    Store the result with store_protected_set BEFORE the prereg that references it."""
    rates, _, problems = _rates(incumbent_rows, cohort, "B0", tasks, seeds_per_task)
    if problems: raise ProtocolError(f"incumbent evidence incomplete for protected-set derivation: {problems[:3]}")
    flaky = {f["task"] for f in aa["flaky_tasks"]}
    members = sorted(t for t in tasks if rates[t] == 1.0 and t not in flaky)
    excluded = [{"task": t, "reason": "aa_flaky"} for t in sorted(tasks) if rates[t] == 1.0 and t in flaky] + \
               [{"task": t, "reason": "incumbent_not_all_seeds_passed"} for t in sorted(tasks) if rates[t] != 1.0]
    lost = [{"task": t, "reason": next((e["reason"] for e in excluded if e["task"] == t), "task_absent_from_cohort")} for t in sorted(set(parent["members"] if parent else []) - set(members))]
    return {"protected_set_id": protected_set_id, "parent_id": parent["protected_set_id"] if parent else None, "members": members, "excluded": excluded,
            "carried_forward": sorted(set(members) & set(parent["members"] if parent else [])), "dropped_from_parent": lost, "seeds_per_task": seeds_per_task}


# ---------------------------------------------------------------- decision (pure calculation)
def _gain_state(a, thr, alpha, min_clusters):
    """pass only with: bootstrap lower bound > thr AND exact sign p < alpha AND >= min_clusters clusters. Upper bound <= thr is a clear fail."""
    if a["problems"] or a["mean_diff"] is None: return "pending"
    if a["n_clusters"] is None or a["n_clusters"] < min_clusters or a["ci"] is None: return "inconclusive"
    lo, hi = a["ci"]
    return "fail" if hi <= thr else "pass" if (lo > thr and a["sign_test_p"] < alpha) else "inconclusive"


def _ratio(rows, cohort, cand, inc, tasks, field):
    def total(arm):
        g, _ = _group(rows, cohort, arm, tasks)
        vals = [o[field] for t in g.values() for o in t.values()]
        return None if not vals or any(v is None for v in vals) else sum(vals)
    c, i = total(cand), total(inc)
    return None if c is None or i is None or i == 0 else round(c / i, 12)


def decide(prereg, rows, *, aa, cohorts, ledger=None, prereg_order=None, binding=None, diagnostic=False, label=None, expected_tasks=None):
    """Pure calculation of what the committed protocol supports. Never promotes; `promoted` is always False.
    cohorts = {validation, old, final: stored cohort records, protected: stored protected_set record} resolved by the caller from the store
    (resolve_cohorts); they are re-verified here against the prereg ids and content digests. expected_tasks, if given, must equal the frozen lists
    (a caller cannot drop or add tasks after seeing results: a mismatch fails the criterion, and the comparisons are computed on what was asked)."""
    out = {"outcome": "pending", "promoted": False, "authority": "none: only the existing supervisor/master Checkpoints path moves ACTIVE",
           "label": label, "prereg_id": prereg.get("prereg_id"), "prereg_sha256": prereg.get("prereg_sha256"), "analysis_script_sha256": analysis_script_sha256(),
           "criteria": [], "comparisons": {}, "denominators": {}, "unregistered": {"rows": 0, "by_cohort_arm_status_reason": {}}, "acceptance_scope": [], "limitations": [
               "Intervals describe this task set only; they are not a population guarantee.",
               "A/A is an observed-noise diagnostic, not proof that future false positives are impossible.",
               "Engineering fixtures validate the machinery; they are not a measured learning gain unless the rows are real isolated-checker results."]}
    if diagnostic:
        out["outcome"] = "diagnostic_only"; out["reasons"] = ["aa_diagnostic_not_promotable"]; return out
    crit = out["criteria"]
    def add(cid, state, detail=None): crit.append({"id": cid, "state": state, "detail": detail})
    ok_hash = prereg.get("prereg_sha256") is not None and prereg_hash(prereg) == prereg["prereg_sha256"]
    add("prereg_integrity", "pass" if ok_hash else "fail", None if ok_hash else "prereg body does not match its committed hash")
    struct = prereg_structure_problems(prereg)
    add("prereg_structure", "pass" if not struct else "fail", struct or None)
    add("analysis_script_pinned", "pass" if prereg.get("analysis_script_sha256") == analysis_script_sha256() else "fail", None)
    add("prereg_order", "pending" if prereg_order is None else "pass" if prereg_order is True else "fail", None if prereg_order is True else "freeze order not verified")
    aa_ok = isinstance(aa, dict) and aa.get("aa_id") == prereg.get("aa_noise_ref")
    add("aa_reference", "pass" if aa_ok else "pending", None if aa_ok else "A/A record missing or not the preregistered one")
    if not ok_hash or struct: return _finish(out)
    # frozen cohorts: identity + content digest must match the prereg; anything else fails (missing -> pending)
    frozen, bad, missing = {}, [], []
    for name in COHORTS:
        c = cohorts.get(name) if isinstance(cohorts, dict) else None
        if c is None: missing.append(name); continue
        if name == "protected":
            good = isinstance(c.get("members"), list) and c.get("protected_set_id") == prereg["cohorts"]["protected"]
            if good: frozen[name] = sorted(c["members"])
        else:
            good = (isinstance(c.get("tasks"), list) and c.get("role") == name and c.get("cohort_id") == prereg["cohorts"][name] and c.get("cohort_sha256") == c.get("cohort_id")
                    and c["cohort_sha256"] == cohort_digest(name, c["tasks"]))
            if good: frozen[name] = sorted(t["task_id"] for t in c["tasks"])
        if not good: bad.append(name)
    add("frozen_cohorts", "fail" if bad else "pending" if missing else "pass", {"unverifiable": bad, "missing": missing} if bad or missing else None)
    if bad or missing: return _finish(out)
    all_ids = [t for n in COHORTS if n != "protected" for t in frozen[n]]
    add("cohort_disjoint", "pass" if len(set(all_ids)) == len(all_ids) else "fail", None)
    used = {n: sorted(expected_tasks.get(n, frozen[n])) for n in COHORTS} if expected_tasks else frozen
    add("caller_task_lists_match_frozen", "pass" if used == frozen else "fail", None if used == frozen else {n: {"frozen": len(frozen[n]), "caller": len(used[n])} for n in COHORTS if used[n] != frozen[n]})
    if len(frozen["validation"]) != prereg["n_tasks"]: add("validation_task_count", "fail", f"prereg n_tasks {prereg['n_tasks']} != frozen {len(frozen['validation'])}")
    mode, cluster_of = prereg["analysis"]["cluster"], {}
    for n in FROZEN_ROLES:
        for t in cohorts[n]["tasks"]: cluster_of[t["task_id"]] = _cluster(t, mode)
    registered = {(n, t) for n in COHORTS for t in frozen[n]}
    unreg = [r for r in rows if (r["cohort"], r["task_id"]) not in registered or r["arm"] not in prereg["arms"]]
    for r in unreg:
        k = f"{r['cohort']}/{r['arm']}/{r['status']}/{r['reason'] or 'none'}"
        out["unregistered"]["by_cohort_arm_status_reason"][k] = out["unregistered"]["by_cohort_arm_status_reason"].get(k, 0) + 1
    out["unregistered"]["rows"] = len(unreg)
    add("unregistered_rows", "fail" if unreg else "pass", {"rows": len(unreg)} if unreg else None)
    inc, cand = prereg["incumbent_arm"], prereg["candidate_arm"]
    baselines = [inc] + [b for b in prereg["required_superiority_over"] if b != inc]
    cfg, pi, seeds, key = prereg["analysis"], prereg["promote_if"], prereg["seeds_per_task"], prereg["prereg_sha256"]
    res, itv, minc = cfg["bootstrap_resamples"], cfg["interval"], cfg["min_clusters"]
    alpha = round(1 - itv, 12)
    val, old, prot, fin = used["validation"], used["old"], used["protected"], used["final"]
    for c, t in zip(COHORTS, (val, old, prot, fin)):
        for arm in sorted({cand, *baselines} if c != "protected" else {cand}):
            out["denominators"][f"{c}/{arm}"] = denominators(rows, c, arm, t, seeds)
    # 1. validation gain vs the incumbent AND every required baseline (B3 must beat B1 and B2, not merely B0)
    for b in baselines:
        a = paired_analysis(rows, "validation", b, cand, val, seeds, itv, res, key, cluster_of=cluster_of); out["comparisons"][f"validation:{cand}-{b}"] = a
        add(f"validation_gain_vs_{b}", _gain_state(a, pi["validation_gain_lower_bound_gt"], alpha, minc),
            {"ci": a["ci"], "mean_diff": a["mean_diff"], "sign_test_p": a["sign_test_p"], "alpha": alpha, "n_clusters": a["n_clusters"], "min_clusters": minc,
             "n_tasks": a["n_tasks"], "se_cluster": a["se_cluster"], "problems": a["problems"][:3]})
    # 2. old-cohort non-inferiority (decline = incumbent - candidate)
    delta = pi["old_cohort_decline_upper_bound_lt"]
    if delta == "delta":
        se = (aa or {}).get("se_cluster") if (aa or {}).get("se_cluster") is not None else (aa or {}).get("se_task")
        delta = None if se is None else max(0.05, 2 * se)
    a = paired_analysis(rows, "old", cand, inc, old, seeds, itv, res, key, cluster_of=cluster_of); out["comparisons"][f"old:decline:{inc}-{cand}"] = a
    if a["problems"] or not old or delta is None: add("old_cohort_non_inferiority", "pending", {"delta": delta, "problems": a["problems"][:3]})
    elif a["ci"] is None or a["n_clusters"] < minc: add("old_cohort_non_inferiority", "inconclusive", {"delta": delta, "n_clusters": a["n_clusters"], "min_clusters": minc})
    else:
        lo, hi = a["ci"]
        add("old_cohort_non_inferiority", "pass" if hi < delta else "fail" if lo >= delta else "inconclusive", {"delta": delta, "decline_ci": a["ci"], "n_tasks": a["n_tasks"]})
    # 3. protected set: any candidate failure on any frozen protected task rejects
    pr, _, pp = _rates(rows, "protected", cand, prot, seeds)
    if pp or not prot: add("protected_regressions", "pending", {"problems": pp[:3], "protected_tasks": len(prot), "note": "empty protected set needs review" if not prot else None})
    else:
        badp = sorted(t for t, r in pr.items() if r < 1.0)
        add("protected_regressions", "pass" if len(badp) == pi["protected_regression_failures_eq"] else "fail", {"failed_tasks": badp, "protected_tasks": len(prot)})
    # 4/5. resources (unknown measurement -> pending; a prereg-declared quality-for-cost trade waives the ceiling, recorded)
    for cid, field, lim in (("wall_time_ratio", "wall", pi["wall_time_ratio_lt"]), ("active_context_tokens_ratio", "tokens", pi["active_context_tokens_ratio_lt"])):
        rt = _ratio(rows, "validation", cand, inc, val, field)
        st = "pending" if rt is None else "pass" if rt < lim else ("pass" if pi["resource_tradeoff"] else "fail")
        add(cid, st, {"ratio": rt, "limit": lim, "waived_by_prereg": bool(pi["resource_tradeoff"]) and rt is not None and rt >= lim})
    # 6. one-use final cohort: ledger bound to this experiment + positive point estimate against the same comparisons
    led = ledger is not None and ledger.get("experiment_id") == prereg["experiment_id"] and ledger.get("cohort_ref") == prereg["cohorts"]["final"]
    add("final_cohort_custody", "pending" if ledger is None else "pass" if led else "fail", None if led or ledger is None else "final cohort ledger names another experiment or cohort")
    for b in baselines:
        a = paired_analysis(rows, "final", b, cand, fin, seeds, itv, res, key, cluster_of=cluster_of); out["comparisons"][f"final:{cand}-{b}"] = a
        add(f"final_point_estimate_vs_{b}", "pending" if a["problems"] or not fin else "pass" if a["mean_diff"] > pi["final_cohort_point_estimate_gt"] else "fail",
            {"mean_diff": a["mean_diff"], "se_cluster": a["se_cluster"], "n_tasks": a["n_tasks"], "problems": a["problems"][:3]})
    # 7. candidate / source / manifest binding (computed from the store by analyze_experiment)
    add("candidate_binding", "pending" if binding is None else "pass" if binding.get("ok") else "fail", None if binding is None or binding.get("ok") else binding.get("problems"))
    out["acceptance_scope"] = sorted({t["family"] for t in cohorts["final"]["tasks"]})
    out["power_note"] = {"validation_tasks": len(val), "smallest_detectable_gain_d15": round(detectable_gain(len(val), 0.15), 4) if val else None,
                         "smallest_detectable_gain_d30": round(detectable_gain(len(val), 0.30), 4) if val else None,
                         "scope": "planning approximation (normal, 80% power, two-sided 5%); smaller true gains are not reliably detectable at this N"}
    return _finish(out)


def _finish(out):
    st = [c["state"] for c in out["criteria"]]
    out["outcome"] = "rejected" if "fail" in st else "pending" if "pending" in st else "inconclusive" if "inconclusive" in st else "meets_criteria"
    if out["outcome"] != "meets_criteria": out["acceptance_scope"] = []
    out["reasons"] = [c["id"] for c in out["criteria"] if c["state"] != "pass"]
    return out


# ---------------------------------------------------------------- stored, reproducible analysis
def _frozen_lists(cohorts):
    return {n: (sorted(c["members"]) if n == "protected" else sorted(t["task_id"] for t in c["tasks"])) for n, c in cohorts.items() if c and "_error" not in c}


def analyze_experiment(store, prereg_id, *, expected_tasks=None, episode_ids=None, label=None, diagnostic=False):
    pre = R.get_record(store, "prereg", prereg_id)
    if pre is None: raise ProtocolError(f"unknown prereg {prereg_id!r}")
    cohorts = resolve_cohorts(store, pre)
    rows = rows_from_store(store, pre["experiment_id"], episode_ids)
    aa = R.get_record(store, "aa_noise", pre["aa_noise_ref"]) if pre["aa_noise_ref"] else None
    ledger = R.get_record(store, "holdout_ledger", pre["cohorts"]["final"]) if pre["cohorts"]["final"] else None
    d = decide(pre, rows, aa=aa, cohorts=cohorts, ledger=ledger, prereg_order=verify_prereg_order(store, prereg_id)["ok"],
               binding=verify_candidate_binding(store, prereg_id, episode_ids), diagnostic=diagnostic, label=label, expected_tasks=expected_tasks)
    return d, rows, cohorts


def store_analysis(store, analysis_id, prereg_id, *, expected_tasks=None, label=None):
    """Persist an immutable analysis_result bound to the exact stored raw rows (episode ids), prereg hash, script hash and frozen cohort digests.
    expected_tasks is optional and, if given, must equal the frozen lists (a caller cannot choose tasks)."""
    d, rows, cohorts = analyze_experiment(store, prereg_id, expected_tasks=expected_tasks, label=label)
    frozen = _frozen_lists(cohorts)
    if expected_tasks is not None and {k: sorted(v) for k, v in expected_tasks.items()} != frozen: raise ProtocolError("caller task lists differ from the frozen cohorts")
    digests = {n: (c.get("cohort_sha256") if n != "protected" else _sha(c["members"])) for n, c in cohorts.items() if c and "_error" not in c}
    return R.put_guarded(store, "analysis_result", {"analysis_id": analysis_id, "prereg_id": prereg_id, "prereg_sha256": d["prereg_sha256"],
                                                    "analysis_script_sha256": d["analysis_script_sha256"], "episode_ids": [r["episode_id"] for r in rows],
                                                    "expected_tasks": frozen, "cohort_digests": digests, "inputs_sha256": _sha(rows), "decision": d})


def reproduce(store, analysis_id, *, label=None):
    """Re-run on the stored raw episodes and the re-resolved frozen cohorts; reproduced is True only when the summary is byte-identical, the
    cohort identities/digests are unchanged and the raw rows hash the same."""
    rec = R.get_record(store, "analysis_result", analysis_id)
    if rec is None: raise KeyError(analysis_id)
    d, rows, cohorts = analyze_experiment(store, rec["prereg_id"], episode_ids=set(rec["episode_ids"]), label=rec["decision"].get("label"))
    digests = {n: (c.get("cohort_sha256") if n != "protected" else _sha(c["members"])) for n, c in cohorts.items() if c and "_error" not in c}
    return {"reproduced": _json(d) == _json(rec["decision"]) and _sha(rows) == rec["inputs_sha256"] and digests == rec["cohort_digests"] and _frozen_lists(cohorts) == rec["expected_tasks"],
            "analysis_script_sha256_matches": analysis_script_sha256() == rec["analysis_script_sha256"]}


def rollback_check(pre_rates, post_rates, aa):
    """Post-rollback smoke vs pre-promotion receipts: matches only when every task's pass rate differs by <= the A/A margin
    (max(5 points, 2 x A/A SE)). Unknown/missing tasks -> pending."""
    se = aa.get("se_cluster") if aa.get("se_cluster") is not None else aa.get("se_task")
    if se is None or set(pre_rates) != set(post_rates) or not pre_rates: return {"outcome": "pending", "tolerance": None}
    tol = max(0.05, 2 * se)
    bad = sorted(t for t in pre_rates if abs(pre_rates[t] - post_rates[t]) > tol)
    return {"outcome": "matches" if not bad else "mismatch", "tolerance": tol, "mismatched_tasks": bad}
