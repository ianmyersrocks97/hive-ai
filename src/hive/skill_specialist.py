"""B7: one tiny supervised skill-applicability ranker (logistic regression, stdlib only, base LLM frozen).

Data: grounded verified executions (label 1), executed-but-ineffective skill faults and declines whose reason is a grounded contract/prerequisite mismatch (label 0). Timeout /
preparation / checker / tool / model failures, heuristic declines and never-executed candidates are NOT labels (excluded with a reason, counted). A label is grounded only when the
Store itself vouches for it (the source job record + its check receipts, see executable_skills.grounded_episode/grounded_failure); a caller's dict or boolean is never enough.
Every example carries `data_kind` (real | fixture | stub | synthetic | bootstrap): in a real store only `real` examples train and qualify; a fixture-marked store may train on
everything to DEMONSTRATE the mechanism, but its checkpoint/readiness/reports say `demonstration_only` and never claim campaign work or an untouched held-out gain.
Training is a real bounded parameter update (full-batch gradient descent, wall-clock limited, finite validated config), saved as a content-addressed checkpoint with the
dataset/feature/config versions and the previous checkpoint; a fresh process reloads it and must reproduce the in-process predictions. The ranker only SHADOWS the deterministic
prior (authoritative); each shadow decision is written as a receipt at invocation time. Not enough data -> COLLECTING_DATA plus the concrete work that would close the gaps."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import executable_skills as ES
from . import resource_leases as RL
from .operator_runtime import _txn
from .storage import Store, _json

FEATURE_SCHEMA = 1
FEATURES = ["prior_score", "kw_overlap", "ext_match", "repo_match", "log_files", "log_checks", "log_verified", "log_failed", "prereq_ok"]
K_BOOT, K_CUR, K_HIST, K_RCPT = "skill/bootstrap/", "skill/ranker/current", "skill/ranker/history", "skill/ranker/receipt/"
CONFIG = {"epochs": 400, "lr": 0.3, "l2": 0.01, "threshold": 0.5, "min_total": 12, "min_pos": 4, "min_neg": 4, "min_groups": 3, "min_real": 6, "baseline_threshold": 0.5, "max_seconds": 100}
TRAIN_LEASE_S = 120  # the local_training lease; max_seconds + the reload check must fit inside it
ROOT = Path(__file__).resolve().parents[2]
# Disk admission (Prompt 01): bytes still to be written are reserved BEFORE any artifact/checkpoint is persisted. These are ESTIMATES, not measured peaks: serialized UTF-8 JSON x 1.25
# (+4 KiB filesystem cluster) for each artifact, plus a fixed margin for the checkpoint document, the receipt/history rows and SQLite WAL growth (checkpoint ~ 3x9 floats + config +
# summaries is < 8 KiB; 256 KiB is ~30x that). Callers cannot lower either figure.
CHECKPOINT_MARGIN = 256 * 1024
STRUCTURAL_DECLINES = {"extension_outside_skill"}  # a decline whose reason is a checkable contract mismatch; score-threshold declines ("objective_unrelated") are heuristics -> unknown


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DeadlineExceeded(RuntimeError):
    """Training/validation ran past its wall-clock limit: no new checkpoint is activated."""


def estimate_bytes(value):
    """Conservative on-disk estimate of one persisted artifact: UTF-8 bytes of its canonical JSON x 1.25 + one 4 KiB cluster."""
    return -(-len(_json(value).encode("utf-8")) * 5 // 4) + 4096


def admit_store_disk(store_root, op_key, **kinds):
    """Reserve `kind=bytes` (dataset | checkpoint | export) on the volume holding the Store's artifacts dir; -> reservation. Raises DiskRefused (a resource_leases.Refused) with .wake.
    observe_growth=False: the Store's metadata root is shared with other writers, so their bytes are not attributed to this reservation. Never lowers below the estimate passed in."""
    from . import disk_admission as DA
    dest = str((Path(store_root.root if hasattr(store_root, "db") else store_root) / "artifacts").resolve())
    return DA.reserve(store_root, op_key, [{"path": dest, "bytes": int(n), "kind": k, "observe_growth": False} for k, n in kinds.items()])


def disk_refusal(e):
    """The fields every refused-for-disk result carries (shared with adapter_learning)."""
    return {"reason": f"{type(e).__name__}: {str(e)[:400]}", "disk_wake": getattr(e, "wake", None), "checkpoint_persisted": False, "parameter_updates": 0}


def validate_config(cfg):
    """Finite, bounded limits only (raises ValueError): a NaN/inf/negative/huge value must never reach the training loop."""
    def num(k, lo, hi, integer=False, lo_open=False):
        v = cfg.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (integer and not isinstance(v, int)):
            raise ValueError(f"config {k} must be a finite {'integer' if integer else 'number'}, got {v!r}")
        if v < lo or v > hi or (lo_open and v == lo):
            raise ValueError(f"config {k}={v!r} is outside {'(' if lo_open else '['}{lo}, {hi}]")
    num("epochs", 1, 5000, True); num("lr", 0, 5, lo_open=True); num("l2", 0, 1)
    num("threshold", 0, 1, lo_open=True); num("baseline_threshold", 0, 1, lo_open=True)
    for k in ("min_total", "min_pos", "min_neg", "min_groups", "min_real"):
        num(k, 0, 100000, True)
    num("max_seconds", 0, TRAIN_LEASE_S - 15, lo_open=True)
    return cfg


def featurize(feats, stats=None, prereq_ok=True):
    st = stats or {}
    return [float(feats.get("prior_score", 0)), float(feats.get("kw_overlap", 0)), float(feats.get("ext_match", 0)), float(feats.get("repo_match", 0)),
            math.log1p(feats.get("n_files", 0)), math.log1p(feats.get("n_checks", 0)), math.log1p(st.get("verified", 0)), math.log1p(st.get("failed", 0)), 1.0 if prereq_ok else 0.0]


# ---------------------------------------------------------------- dataset
def add_bootstrap_examples(store_root, examples, source, note):
    """Explicit bootstrap data: [{features, stats?, prereq_ok?, label 0/1, source_group}]. Stored with kind=bootstrap; exported and reported separately, never as verified."""
    if not source or not note:
        raise ValueError("bootstrap examples need a source and a note saying what they are")
    s = Store(store_root)
    try:
        n = 0
        for e in examples:
            if e.get("label") not in (0, 1) or not isinstance(e.get("features"), dict) or not e.get("source_group"):
                raise ValueError("bootstrap example needs label 0/1, features and source_group")
            rec = {"kind": "bootstrap", "data_kind": "bootstrap", "source": source, "note": note, "features": e["features"], "stats": e.get("stats") or {}, "prereq_ok": e.get("prereq_ok", True),
                   "label": e["label"], "source_group": e["source_group"], "at": _now()}
            s.set(K_BOOT + ES._sha(rec)[:16], rec); n += 1
        return n
    finally:
        s.close()


def decline_condition(store_root, inv, readonly=False):
    """-> (condition, justification, why_not). A decline is a justified negative only when its reason is a grounded contract/prerequisite mismatch recorded with the invocation:
    the contract's file extensions are disjoint from every extension the skill was learned on, or the decline was learned from a grounded skill-fault episode. A heuristic score
    threshold (objective_unrelated) or the mere success of the normal executor proves nothing about whether the skill would have been ineffective."""
    why, basis = inv.get("decline"), inv.get("basis") or {}
    if why in STRUCTURAL_DECLINES:
        ce, se = set(basis.get("contract_extensions") or []), set(basis.get("skill_extensions") or [])
        if ce and se and not (ce & se):
            return why, f"contract extensions {sorted(ce)} are disjoint from the extensions the skill was learned on {sorted(se)}", None
        return None, None, "the recorded basis does not show disjoint extensions"
    if str(why).startswith("learned_"):
        try:
            doc, _ = ES.get_skill(store_root, inv["skill_id"], inv.get("version"), readonly=readonly)
            imp_id = next((d.get("learned_from") for d in doc["declines"] if d.get("id") == why), None)
            s = ES.ReadOnlyStore(store_root) if readonly else Store(store_root)
            try:
                imp = s.get(ES.K_IMP + imp_id) if imp_id else None
                ep = s.read_artifact(imp["episode_ref"]) if imp else {}
            finally:
                s.close()
            if imp and imp.get("failure_class") in ES.SKILL_FAULT and ep.get("grounded_failure") is True:
                return why, f"decline {why} was learned from improvement {imp_id}, a grounded {imp['failure_class']} (a check actually ran and failed)", None
        except Exception as e:
            return None, None, f"learned decline not traceable: {type(e).__name__}"
        return None, None, "the learned decline does not trace to a grounded skill-fault episode"
    return None, None, f"decline reason {why!r} is a heuristic threshold, not a contract/prerequisite mismatch"


def record_decline_outcome(store_root, inv_id, normal_episode=None, justification=None):
    """After a skill declined and the contract went to the normal executor. The decline becomes a JUSTIFIED negative (label 0) only through `decline_condition`; the normal executor
    succeeding is NOT sufficient (it neither proves the skill would have failed nor that its decline was right). A grounded normal episode (checked against the Store) is attached as
    supporting context only. Otherwise the decline stays unknown (decline_justified None). `justification` is extra operator text recorded beside the grounded condition."""
    s = Store(store_root)
    try:
        with _txn(s):
            inv = s.get(ES.K_INV + inv_id)
            if not inv or inv.get("state") != "DECLINED":
                raise ES.SkillRefused("not a declined invocation: " + inv_id)
            cond, why_text, why_not = decline_condition(store_root, inv)
            inv["decline_justified"] = True if cond else None
            inv["decline_justification"] = {"condition": cond, "text": why_text, "operator_note": justification} if cond else {"unknown_because": why_not}
            sup = None
            if isinstance(normal_episode, dict) and normal_episode.get("job_id"):
                g = ES.grounded_episode(store_root, normal_episode["job_id"])
                sup = g.get("episode_ref") if g["ok"] else None
            inv["decline_supporting_episode_ref"] = sup
            s.set(ES.K_INV + inv_id, inv)
        return {"inv_id": inv_id, "decline_justified": inv["decline_justified"], "justification": inv["decline_justification"], "supporting_episode_ref": sup}
    finally:
        s.close()


def _label_grounding(store_root, inv, kind, readonly=False):
    """'grounded' | 'ungrounded_fixture' | None. A real/stub label needs the Store's own source-job receipts; only explicitly fixture/synthetic data may lack a job record."""
    jid, st = inv.get("job_id"), inv.get("state")
    if not jid:
        return "ungrounded_fixture" if kind in ("fixture", "synthetic") else None
    g = ES.grounded_episode(store_root, jid, readonly) if st == "VERIFIED" else ES.grounded_failure(store_root, jid, readonly)
    if g["ok"]:
        return "grounded"
    nojob = g.get("state") == "NO_JOB" or "no source job record" in str(g.get("why", ""))
    return "ungrounded_fixture" if nojob and kind in ("fixture", "synthetic") else None


def export_dataset(store_root, readonly=False):
    """-> {examples, excluded, version}. Every example: id, features(vector), label, source_group, provenance{kind, data_kind, grounded, ...}. Excluded rows keep their reason; unknown stays unknown.
    readonly=True (P08) is the SAME label definition resolved through a ReadOnlyStore: no Store/WAL/schema creation and no artifact written (episode_ref is the pure content address)."""
    ex, out, counts = [], [], {}
    s = ES.ReadOnlyStore(store_root) if readonly else Store(store_root)
    try:
        invs = [s.get(r[0]) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (ES.K_INV + "%",)).fetchall()]
        boots = [(r[0], s.get(r[0])) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (K_BOOT + "%",)).fetchall()]
    finally:
        s.close()

    def skip(i, why):
        counts[why] = counts.get(why, 0) + 1
        out.append({"id": i, "why": why})
    for inv in invs:
        i, st, fc = inv["inv_id"], inv.get("state"), inv.get("failure_class")
        kind = inv.get("data_kind") if inv.get("data_kind") in ES.DATA_KINDS else ES.data_kind(store_root, None, inv.get("job_id"), readonly)
        if st == "DISPATCHING":
            skip(i, "unfinished_dispatch"); continue
        if st == "AWAITING_CHECK":
            g = ES.grounded_episode(store_root, inv["job_id"], readonly) if inv.get("job_id") else {"ok": False}
            # Visual acceptance happens after execute_skill returns. Resolve from
            # the Store's receipts without rewriting the invocation-time record.
            if g["ok"]:
                inv = dict(inv, state="VERIFIED", failure_class=None, episode_job_id=g["episode"]["job_id"], episode_ref=g["episode_ref"])
                st, fc = "VERIFIED", None
                kind = ES.data_kind(store_root, g["episode"].get("provenance"), inv["job_id"], readonly)
            else:
                gf = ES.grounded_failure(store_root, inv["job_id"], readonly) if inv.get("job_id") else {"ok": False}
                if not gf["ok"]:
                    skip(i, "awaiting_check"); continue
                st, fc = "FAILED", gf["kind"]
                inv = dict(inv, state=st, failure_class=fc, episode_job_id=inv["job_id"], failure_evidence_ref=gf.get("evidence_ref"))
        if fc in ES.INFRA or st in ("PREREQ_FAILED", "EXECUTOR_UNAVAILABLE"):
            skip(i, "infrastructure_failure:" + str(fc)); continue
        if st == "VERIFIED":
            label, lk = 1, "verified_execution"
        elif st in ("FAILED", "PARTIAL") and fc in ES.SKILL_FAULT:
            label, lk = 0, "executed_ineffective"
        elif st == "DECLINED" and inv.get("decline_justified") is True and decline_condition(store_root, inv, readonly)[0]:
            label, lk = 0, "justified_decline"
        else:
            skip(i, "unknown_label"); continue
        grounding = None if lk == "justified_decline" else _label_grounding(store_root, inv, kind, readonly)
        if lk != "justified_decline" and grounding is None:
            skip(i, "not_grounded_in_store_records"); continue
        ex.append({"id": i, "x": featurize(inv.get("features") or {}, inv.get("stats"), inv.get("prereq_ok", True)), "label": label, "source_group": inv.get("source_group") or "-",
                   "provenance": {"kind": lk, "data_kind": kind, "grounded": grounding == "grounded" or lk == "justified_decline", "skill_id": inv["skill_id"], "skill_version": inv["version"],
                                  "episode_job_id": inv.get("episode_job_id"), "episode_ref": inv.get("episode_ref"), "failure_evidence_ref": inv.get("failure_evidence_ref"),
                                  "decline_evidence": inv.get("decline_supporting_episode_ref")}})
    for k, b in boots:
        ex.append({"id": k, "x": featurize(b["features"], b["stats"], b["prereq_ok"]), "label": b["label"], "source_group": b["source_group"],
                   "provenance": {"kind": "bootstrap", "data_kind": "bootstrap", "grounded": False, "source": b["source"], "note": b["note"]}})
    ex.sort(key=lambda e: e["id"])
    version = ES._sha([FEATURE_SCHEMA, FEATURES, [[e["id"], e["x"], e["label"], e["source_group"], e["provenance"]["kind"], e["provenance"]["data_kind"]] for e in ex]])[:16]
    return {"examples": ex, "excluded": out, "excluded_counts": counts, "version": version, "feature_schema": FEATURE_SCHEMA, "features": FEATURES}


def _fixture_store(store_root, readonly=False):
    s = ES.ReadOnlyStore(store_root) if readonly else Store(store_root)
    try:
        return s.get(ES.FIXTURE_MARKER)
    finally:
        s.close()


def trainable(ds, fixture_store):
    """A real store trains on real examples only; a fixture-marked store trains on everything (a demonstration)."""
    return list(ds["examples"]) if fixture_store else [e for e in ds["examples"] if e["provenance"]["data_kind"] == "real"]


def readiness(ds, cfg=CONFIG, fixture_store=False):
    allx = ds["examples"]
    ex = trainable(ds, fixture_store)
    pos, neg = sum(e["label"] for e in ex), sum(1 - e["label"] for e in ex)
    groups = {e["source_group"] for e in ex}
    kinds = dict(Counter(e["provenance"]["data_kind"] for e in allx))
    real = kinds.get("real", 0)
    gaps = []
    if len(ex) < cfg["min_total"]: gaps.append(f"{cfg['min_total'] - len(ex)} more labelled examples")
    if pos < cfg["min_pos"]: gaps.append(f"{cfg['min_pos'] - pos} more verified skill executions (label 1): run retained skills on new contracts")
    if neg < cfg["min_neg"]: gaps.append(f"{cfg['min_neg'] - neg} more negatives: grounded-mismatch declines (record_decline_outcome) or executed skill faults")
    if len(groups) < cfg["min_groups"]: gaps.append(f"{cfg['min_groups'] - len(groups)} more source groups (grouped validation needs {cfg['min_groups']})")
    nonboot = len(allx) - kinds.get("bootstrap", 0)
    if fixture_store and nonboot < cfg["min_real"]: gaps.append(f"{cfg['min_real'] - nonboot} more non-bootstrap examples (bootstrap data alone never qualifies)")
    if not fixture_store and real < cfg["min_real"]: gaps.append(f"{cfg['min_real'] - real} more real (non-fixture, non-stub, non-bootstrap) examples")
    return {"ready": not gaps, "n": len(ex), "positives": pos, "negatives": neg, "groups": len(groups), "real": real, "bootstrap": kinds.get("bootstrap", 0), "by_kind": kinds,
            "excluded_non_real": 0 if fixture_store else len(allx) - real, "fixture_store": bool(fixture_store), "demonstration_only": bool(fixture_store) and real < cfg["min_real"], "gaps": gaps}


# ---------------------------------------------------------------- the model
def _sig(z): return 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, z))))


def _fit(X, y, cfg, w0=None, deadline=None):
    n, d = len(X), len(X[0])
    mean = [sum(r[j] for r in X) / n for j in range(d)]
    std = [math.sqrt(sum((r[j] - mean[j]) ** 2 for r in X) / n) or 1.0 for j in range(d)]
    Z = [[(r[j] - mean[j]) / std[j] for j in range(d)] for r in X]
    w, b = (list(w0[0]), w0[1]) if w0 else ([0.0] * d, 0.0)

    def loss():
        return -sum(math.log(max(1e-12, _sig(sum(wj * zj for wj, zj in zip(w, z)) + b) if yi else 1 - _sig(sum(wj * zj for wj, zj in zip(w, z)) + b))) for z, yi in zip(Z, y)) / n + cfg["l2"] * sum(v * v for v in w)
    before = loss()
    for _ in range(cfg["epochs"]):
        if deadline is not None and time.monotonic() > deadline:
            raise DeadlineExceeded("training exceeded its wall-clock limit")
        gw, gb = [0.0] * d, 0.0
        for z, yi in zip(Z, y):
            e = _sig(sum(wj * zj for wj, zj in zip(w, z)) + b) - yi
            for j in range(d): gw[j] += e * z[j]
            gb += e
        for j in range(d): w[j] -= cfg["lr"] * (gw[j] / n + 2 * cfg["l2"] * w[j])
        b -= cfg["lr"] * gb / n
    return {"weights": w, "bias": b, "mean": mean, "std": std}, before, loss()


def predict(ck, x):
    z = [(x[j] - ck["mean"][j]) / ck["std"][j] for j in range(len(x))]
    return _sig(sum(w * v for w, v in zip(ck["weights"], z)) + ck["bias"])


def _cv(ex, cfg, deadline=None):
    """Leave-one-source-group-out: ranker vs deterministic-prior baseline vs majority class, on groups the model never saw."""
    groups = sorted({e["source_group"] for e in ex})
    hit = {"ranker": 0, "prior_baseline": 0, "majority": 0}; n = 0
    for g in groups:
        if deadline is not None and time.monotonic() > deadline:
            raise DeadlineExceeded("validation exceeded its wall-clock limit")
        tr, te = [e for e in ex if e["source_group"] != g], [e for e in ex if e["source_group"] == g]
        if not tr or not te or len({e["label"] for e in tr}) < 2:
            continue
        ck, _, _ = _fit([e["x"] for e in tr], [e["label"] for e in tr], cfg, deadline=deadline)
        maj = 1 if sum(e["label"] for e in tr) * 2 >= len(tr) else 0
        for e in te:
            n += 1
            hit["ranker"] += (predict(ck, e["x"]) >= cfg["threshold"]) == bool(e["label"])
            hit["prior_baseline"] += (e["x"][0] >= cfg["baseline_threshold"]) == bool(e["label"])
            hit["majority"] += maj == e["label"]
    return {"folds": len(groups), "n": n, **{k: (round(v / n, 4) if n else None) for k, v in hit.items()}}


def train(store_root, config=None, lease=None, force_bootstrap_only=False):
    """One bounded training unit. -> {status: COLLECTING_DATA|TRAINED|TIMEOUT|INVALID_CONFIG|LOCAL_RESOURCE_LIMIT|...}. Reserves a local_training lease first (A's gate); nothing trains
    without it. The epoch loop, the grouped validation and the fresh-process reload all stop at the wall-clock limit (no checkpoint is activated on a timeout; the lease is settled 'timeout').
    Saves a checkpoint with dataset/feature/config versions, the previous checkpoint ref and the evidence class (campaign_real | demonstration_only)."""
    try:
        cfg = validate_config(dict(CONFIG, **(config or {})))
    except ValueError as e:
        return {"status": "INVALID_CONFIG", "reason": str(e), "next_action": "pass finite, bounded training limits"}
    ds = export_dataset(store_root)
    fixture = bool(_fixture_store(store_root))
    rd = readiness(ds, cfg, fixture)
    if not rd["ready"] and not force_bootstrap_only:
        return {"status": "COLLECTING_DATA", "readiness": rd, "dataset_version": ds["version"], "excluded": ds["excluded_counts"],
                "desired_work": desired_work(store_root, rd), "next_action": "gather the gaps listed in desired_work; no checkpoint exists, so shadow decisions use the deterministic prior only"}
    reserve, settle = lease or _lease_fns()
    try:
        resv = reserve(store_root, f"skill-ranker-train:{ds['version']}", 0, 0, TRAIN_LEASE_S, category="local_training")
    except Exception as e:
        return {"status": "LOCAL_RESOURCE_LIMIT" if "protected" not in str(e).lower() else "PAID_RESERVE_PROTECTED", "reason": f"{type(e).__name__}: {str(e)[:200]}", "readiness": rd,
                "next_action": "wait for a resource lease; training is bounded and resumable"}
    rid = resv.get("rid") or resv.get("reservation_id") if isinstance(resv, dict) else resv
    t0, mono0, outcome = time.time(), time.monotonic(), "ok"
    deadline = mono0 + cfg["max_seconds"]
    try:  # disk after the lease (a duplicate run is refused by the lease first); a refusal settles the lease unused and trains nothing
        disk = admit_store_disk(store_root, f"skill-ranker-train-disk:{ds['version']}", dataset=estimate_bytes(ds), checkpoint=CHECKPOINT_MARGIN)
    except RL.Refused as e:  # DiskRefused or an accounting-store refusal
        settle(store_root, rid, 0, 0, 0, "cancelled")
        return {"status": "LOCAL_RESOURCE_LIMIT", **disk_refusal(e), "readiness": rd, "dataset_version": ds["version"],
                "next_action": "wait until the disk wake condition holds (free space on the Store volume); nothing was trained or written"}
    except BaseException:
        settle(store_root, rid, 0, 0, 0, "error")
        raise
    disk_outcome = "unknown"  # until the body is known to have finished: a BaseException may leave the reload child running
    try:
        try:
            rcpt = _train_locked(store_root, cfg, ds, rd, trainable(ds, fixture), fixture, t0, deadline)
        except DeadlineExceeded as e:
            outcome, rcpt = "timeout", {"status": "TIMEOUT", "reason": str(e), "max_seconds": cfg["max_seconds"], "readiness": rd, "next_action": "reduce epochs or use a bounded max_seconds (<=105); previous active checkpoint retained"}
        except BaseException as e:
            disk_outcome = "error" if isinstance(e, Exception) else "unknown"
            settle(store_root, rid, 0, 0, round(time.time() - t0, 2), "error")  # a settlement error here surfaces; it is not swallowed
            raise
        disk_outcome = outcome
        settle(store_root, rid, 0, 0, round(time.time() - t0, 2), outcome)
    finally:
        from . import disk_admission as DA
        DA.release(store_root, disk["rid"], disk_outcome)
    rcpt["disk_reservation"] = disk["rid"]
    return rcpt


def _train_locked(store_root, cfg, ds, rd, ex, fixture, t0, deadline):
    X, y = [e["x"] for e in ex], [e["label"] for e in ex]
    s = Store(store_root)
    try:
        prev_ref = s.get(K_CUR)
        prev = s.read_artifact(prev_ref) if prev_ref else None
    finally:
        s.close()
    w0 = (prev["weights"], prev["bias"]) if prev and prev["feature_schema"] == FEATURE_SCHEMA else None
    ck, before, after = _fit(X, y, cfg, w0, deadline)
    old = prev["weights"] if prev else [0.0] * len(FEATURES)
    delta = math.sqrt(sum((a - b) ** 2 for a, b in zip(ck["weights"], old)))
    val = _cv(ex, cfg, deadline)
    kinds = dict(Counter(e["provenance"]["data_kind"] for e in ex))
    eclass = "campaign_real" if set(kinds) == {"real"} else "demonstration_only"
    val.update(evidence_class=eclass, heldout_gain_reportable=eclass == "campaign_real",
               note="leave-one-source-group-out on the training data" + ("" if eclass == "campaign_real" else "; includes fixture/stub/synthetic/bootstrap examples: a mechanism demonstration, NOT campaign work and not an untouched held-out gain"))
    doc = {"schema": 1, "kind": "skill_ranker_checkpoint", "feature_schema": FEATURE_SCHEMA, "feature_names": FEATURES, **ck, "config": cfg,
           "dataset": {"version": ds["version"], "n": len(X), "positives": sum(y), "negatives": len(y) - sum(y), "groups": rd["groups"], "bootstrap": rd["bootstrap"], "real": rd["real"], "by_kind": kinds,
                       "evidence_class": eclass, "fixture_store": fixture, "excluded": ds["excluded_counts"]},
           "training": {"epochs": cfg["epochs"], "loss_before": round(before, 6), "loss_after": round(after, 6), "weight_delta_l2": round(delta, 6), "warm_start": bool(w0), "seconds": round(time.time() - t0, 3)},
           "validation": val, "previous_checkpoint": prev_ref, "bootstrap_only": set(kinds) <= {"bootstrap"}, "trained_at": _now()}
    s = Store(store_root)
    try:
        doc["dataset_ref"] = s.put_artifact(ds)
        ref = s.put_artifact(doc)
    finally:
        s.close()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DeadlineExceeded("no time left for the fresh-process reload check")
    reload = verify_reload(store_root, ref, ex, timeout=remaining)
    if time.monotonic() > deadline:
        raise DeadlineExceeded("fresh-process reload exceeded the training deadline")
    rcpt = {"status": "TRAINED" if reload["match"] else "RELOAD_MISMATCH", "checkpoint_ref": ref, "dataset_version": ds["version"], "loss_before": doc["training"]["loss_before"],
            "loss_after": doc["training"]["loss_after"], "weight_delta_l2": doc["training"]["weight_delta_l2"], "validation": val, "reload": reload,
            "previous_checkpoint": prev_ref, "readiness": rd, "bootstrap_only": doc["bootstrap_only"], "evidence_class": eclass}
    s = Store(store_root)
    try:
        s.set(K_RCPT + ref.split("/")[-1][:16], rcpt)
        if reload["match"]:
            with _txn(s):
                hist = s.get(K_HIST, [])
                s.set(K_HIST, hist + [{"ref": ref, "dataset": ds["version"], "dataset_ref": doc["dataset_ref"],
                                      "at": doc["trained_at"], "evidence_class": eclass}])
                s.set(K_CUR, ref)
    finally:
        s.close()
    return rcpt


def desired_work(store_root, rd):
    """Concrete data-gathering routes derived from the gaps (what maintenance should steer toward)."""
    work = []
    if rd["positives"] < CONFIG["min_pos"]:
        work.append({"action": "execute_retained_skill", "need": CONFIG["min_pos"] - rd["positives"], "how": "retrieve_skills on a new contract, execute_skill, let the source workflow verify (real accepted episodes only)"})
    if rd["negatives"] < CONFIG["min_neg"]:
        work.append({"action": "justify_declines", "need": CONFIG["min_neg"] - rd["negatives"], "how": "declines whose reason is a grounded contract mismatch, or executed skill faults where a project check ran and failed"})
    if rd["groups"] < CONFIG["min_groups"]:
        work.append({"action": "new_source_groups", "need": CONFIG["min_groups"] - rd["groups"], "how": "use contracts from repositories/task groups not yet represented"})
    return work


# ---------------------------------------------------------------- load / reload / shadow
def load_ranker(store_root, ref=None, readonly=False):
    s = ES.ReadOnlyStore(store_root) if readonly else Store(store_root)
    try:
        ref = ref or s.get(K_CUR)
        return (s.read_artifact(ref) if ref else None), ref  # read_artifact verifies the content digest
    finally:
        s.close()


_RELOAD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hive import skill_specialist as SS
ck, ref = SS.load_ranker(sys.argv[2], sys.argv[3])
xs = json.loads(sys.argv[4])
print(json.dumps([round(SS.predict(ck, x), 12) for x in xs]))
"""


def verify_reload(store_root, ref, examples, timeout=60):
    """Fresh interpreter (-I) loads the saved checkpoint from the Store and must reproduce the in-process predictions on the dataset (bounded by `timeout` seconds)."""
    ck, _ = load_ranker(store_root, ref)
    xs = [e["x"] for e in examples]
    mine = [round(predict(ck, x), 12) for x in xs]
    try:
        p = subprocess.run([sys.executable, "-I", "-c", _RELOAD, str(ROOT / "src"), str(store_root), ref, json.dumps(xs)], capture_output=True, text=True, timeout=max(0.001, float(timeout)))
    except subprocess.TimeoutExpired:
        raise DeadlineExceeded("fresh-process reload exceeded its wall-clock limit") from None
    if p.returncode:
        return {"match": False, "error": p.stderr[-300:]}
    theirs = json.loads(p.stdout.strip().splitlines()[-1])
    return {"match": theirs == mine, "n": len(xs), "fresh_process": True, "max_abs_diff": max([abs(a - b) for a, b in zip(mine, theirs)] or [0.0])}


def shadow_decide(store_root, doc, rec, clean, ap, pre):
    """Shadow beside the authoritative deterministic prior + prerequisites. Never changes the decision."""
    prior_ok = ap["applicable"] and all(p["ok"] for p in pre)
    base = {"authoritative": "deterministic_prior", "prior_decision": prior_ok, "prereq_ok": all(p["ok"] for p in pre)}
    ck, ref = load_ranker(store_root)
    if not ck:
        return dict(base, status="COLLECTING_DATA", ranker_p=None, confidence=None, final=prior_ok)
    x = featurize(ap["features"], rec.get("stats"), base["prereq_ok"])
    p = predict(ck, x)
    return dict(base, status="SHADOW", ranker_p=round(p, 4), confidence=round(abs(p - 0.5) * 2, 4), ranker_decision=p >= ck["config"]["threshold"], agrees=(p >= ck["config"]["threshold"]) == prior_ok,
                checkpoint=ref, dataset_version=ck["dataset"]["version"], evidence_class=ck["dataset"].get("evidence_class", "unknown"), final=prior_ok)


def shadow_report(store_root):
    """The shadow decisions actually taken (receipts written at invocation time, K_SHADOW) joined to the outcome labels the dataset later earned. Evidence for (not authority to) a
    later promotion; `by_data_kind` keeps fixture/stub invocations apart from real ones and `campaign_evidence` is true only when every counted receipt is real work."""
    ds = export_dataset(store_root)
    labels = {e["id"]: e for e in ds["examples"] if e["provenance"]["kind"] != "bootstrap"}
    s = Store(store_root)
    try:
        receipts = [s.get(r[0]) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (ES.K_SHADOW + "%",)).fetchall()]
    finally:
        s.close()
    rows, by_kind = [], {}
    for r in receipts:
        e = labels.get(r["inv_id"])
        if not e:
            continue
        k = e["provenance"]["data_kind"]
        rows.append((e["label"], r["ranker_decision"], r["prior_decision"]))
        d = by_kind.setdefault(k, {"n": 0, "ranker_correct": 0, "prior_correct": 0})
        d["n"] += 1; d["ranker_correct"] += bool(e["label"]) == r["ranker_decision"]; d["prior_correct"] += bool(e["label"]) == r["prior_decision"]
    return {"receipts": len(receipts), "n": len(rows), "ranker_correct": sum(1 for l, r, _ in rows if bool(l) == r), "prior_correct": sum(1 for l, _, p in rows if bool(l) == p),
            "unlabelled": len(receipts) - len(rows), "by_data_kind": by_kind, "campaign_evidence": bool(rows) and set(by_kind) == {"real"}}


def _lease_fns():
    from . import resource_leases as RL
    return RL.reserve, RL.settle


def status(store_root, readonly=False):
    ds = export_dataset(store_root, readonly)
    fixture = bool(_fixture_store(store_root, readonly))
    rd = readiness(ds, CONFIG, fixture)
    ck, ref = load_ranker(store_root, readonly=readonly)
    return {"state": "TRAINED" if ck else "COLLECTING_DATA", "checkpoint": ref, "dataset_version": ds["version"], "readiness": rd, "excluded": ds["excluded_counts"],
            "trained_on": ck["dataset"]["version"] if ck else None, "stale": bool(ck and ck["dataset"]["version"] != ds["version"]), "bootstrap_only": bool(ck and ck["bootstrap_only"]),
            "evidence_class": ck["dataset"].get("evidence_class") if ck else None, "campaign_qualified": bool(ck and ck["dataset"].get("evidence_class") == "campaign_real")}
