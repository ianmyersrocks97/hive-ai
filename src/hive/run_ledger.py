"""P1-6 run ledger + P1-7 intervention log (Build Path Phase 1).

One JSONL row per finished task with the 27 fields of plan section 10.1, and an append-only log of human touches
(time / task / what / why). Both reuse the `usage_ledger.UsageLedger` writer (hash chain + Windows file lock);
nothing here is a new writer. Unknown values are null, never invented; anything else goes in `extra`.

Rows are built from existing sources only: the supervisor job record (history, actual_usage, lease generation),
the receipt (steps/usage), a work order's `usage`, `disk_admission.free_bytes` and `scripts/resource_profile.py`
(`_gpu`/`summarize`) samples taken by the supervisor at claim, execution and finish.
"""
from __future__ import annotations

import importlib.util
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import disk_admission as DA
from .usage_ledger import UsageLedger

FIELDS = ("task_id", "project_id", "family", "run_type", "cards_available", "cards_used", "builder_model", "verifier_model",
          "start", "end", "wall_clock_s", "compute_s", "interventions", "intervention_reasons", "retries",
          "tokens_in_local", "tokens_out_local", "tokens_in_paid", "tokens_out_paid", "paid_cost",
          "tests_passed", "tests_total", "disk_before", "disk_peak", "disk_after", "vram_peak", "outcome")
LEDGER, INTERVENTIONS, RECOVERY = "run_ledger.jsonl", "interventions.jsonl", "recovery_events.jsonl"
AUTOMATIC = ("scheduler", "watchdog")  # HIVE_STARTED_BY values that are recovery events, not human touches
CAP_KEY = "ledger/context_cap/"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _root(store):
    return Path(store) if isinstance(store, (str, os.PathLike)) else Path(store.root)  # a Path has its own .root (the drive root): never getattr it


def _log(store, name):
    return UsageLedger(_root(store) / name, {})  # pricing unused: rows are appended, never costed


def _read(store, name):
    led = _log(store, name)
    return [json.loads(line.decode("utf-8")) for line in led._read_lines()]


# ---------------------------------------------------------------- P1-7 intervention log
def record_intervention(store, what, why, task_id=None):
    """Append one human touch: {kind, at, task, what, why}. `store` is a Store or a store root path."""
    if not str(what).strip() or not str(why).strip():
        raise ValueError("an intervention needs both what and why")
    entry = {"kind": "intervention", "at": _now(), "task": task_id, "what": str(what), "why": str(why)}
    _log(store, INTERVENTIONS).append(entry)
    return entry


def record_recovery(store, what, why, task_id=None):
    """An automatic restart/recovery (scheduler, watchdog): kept apart from interventions so it is not counted as a human touch."""
    entry = {"kind": "recovery", "at": _now(), "task": task_id, "what": str(what), "why": str(why)}
    _log(store, RECOVERY).append(entry)
    return entry


def note_supervisor_start(store):
    """Supervisor start: a manual restart is an intervention unless HIVE_STARTED_BY says the scheduler or watchdog did it."""
    by = (os.environ.get("HIVE_STARTED_BY") or "").strip().lower()
    if by in AUTOMATIC:
        return record_recovery(store, f"supervisor restart by {by}", "automatic start (no human action)")
    return record_intervention(store, "manual restart", "supervisor started without HIVE_STARTED_BY=scheduler|watchdog")


def interventions(store, task_id=None):
    rows = _read(store, INTERVENTIONS)
    return rows if task_id is None else [r for r in rows if r.get("task") == task_id]


# ---------------------------------------------------------------- samples (disk free bytes + whole-GPU VRAM)
_RP = []


def _rp():
    """scripts/resource_profile.py loaded by path (it is not a package module); None if it cannot load."""
    if not _RP:
        mod = None
        p = Path(__file__).resolve().parents[2] / "scripts" / "resource_profile.py"
        try:
            spec = importlib.util.spec_from_file_location("hive_resource_profile", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:
            mod = None
        _RP.append(mod)
    return _RP[0]


def sample(path):
    """{'at', 'free', 'vram'}: free bytes of the store volume and whole-GPU used MiB. Either is None when unobservable."""
    out = {"at": time.time(), "free": None, "vram": None}
    try:
        out["free"] = int(DA.free_bytes(path))
    except Exception:
        pass
    try:
        rp = _rp()
        out["vram"] = (rp._gpu() or {}).get("gpu_mem_used_mib") if rp else None
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- context cap (P1-10)
def note_context_cap(store, task_id, cap, role=None):
    """Remember the token cap a task's packet was compiled under; the task's ledger row reports it as extra.context_cap_tokens."""
    from .storage import Store
    s = store if hasattr(store, "set") else Store(store)
    try:
        s.set(CAP_KEY + task_id, {"cap": int(cap), "role": role, "at": _now()})
    finally:
        if s is not store:
            s.close()


def _cap(s, task_id):
    return s.get(CAP_KEY + task_id)


# ---------------------------------------------------------------- P1-6 the row
def _ts(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _int(v):
    return v if type(v) is int and v >= 0 else None


def build_row(rec, receipt=None, *, family=None, store=None, context_cap=None):
    """One 27-field row from a terminal supervisor job record (or a work-order record: `usage` is read too).
    Unknown stays None. `store` (root or Store) supplies the intervention log; `context_cap` is the noted cap."""
    hist = rec.get("history") or []
    run = next((h for h in hist if h.get("state") == "RUNNING"), None)
    start = (run or (hist[0] if hist else {})).get("at")
    end = hist[-1].get("at") if hist else None
    a, b = _ts(start), _ts(end)
    usage = {**(rec.get("usage") or {}), **(rec.get("actual_usage") or {})}
    rusage = (receipt or {}).get("usage") or {}
    task = rec.get("job_id")
    ivs = [] if store is None else [e for e in interventions(store)
                                    if e.get("task") == task or (e.get("task") is None and start and end and start <= e.get("at", "") <= end)]
    smp = rec.get("ledger_samples") or []
    free = [x["free"] for x in smp if x.get("free") is not None]
    peak = None
    if smp:
        rp = _rp()
        peak = rp.summarize([{"gpu_mem_used_mib": x["vram"]} for x in smp if x.get("vram") is not None])["peak_vram_used_mib"] if rp else None
    steps = [x for x in (rec.get("verification_result") or {}).get("steps") or [] if x.get("verdict") is not None]
    gen = (rec.get("lease") or {}).get("generation")
    row = {
        "task_id": task,
        "project_id": rec.get("project_id") or rec.get("campaign_id"),  # the job record carries a campaign, not a project
        "family": family,
        "run_type": rec.get("run_type"),
        "cards_available": rec.get("cards_available"),
        "cards_used": rec.get("cards_used"),
        "builder_model": rec.get("builder_model"),
        "verifier_model": rec.get("verifier_model"),
        "start": start,
        "end": end,
        "wall_clock_s": round((b - a).total_seconds(), 3) if a and b else None,
        "compute_s": usage.get("active_s", usage.get("elapsed_s")),
        "interventions": len(ivs),
        "intervention_reasons": [f"{e.get('what')}: {e.get('why')}" for e in ivs],
        "retries": (sum(max(0, len(st.get("attempts") or []) - 1) for st in rec["steps"]) if rec.get("kind") == "work_order" and rec.get("steps")
                    else max(0, gen - 1) if type(gen) is int else None),  # work order: extra attempts per step; supervisor job: lease takeovers
        "tokens_in_local": _int(usage.get("input_tokens", rusage.get("input_tokens"))),
        "tokens_out_local": _int(usage.get("output_tokens", rusage.get("output_tokens"))),
        "tokens_in_paid": _int(usage.get("paid_input_tokens", rusage.get("paid_input_tokens"))),
        "tokens_out_paid": _int(usage.get("paid_output_tokens", rusage.get("paid_output_tokens"))),
        "paid_cost": usage.get("paid_cost_usd", rusage.get("paid_cost_usd")),
        "tests_passed": sum(x.get("verdict") == "PASS" for x in steps) if steps else None,
        "tests_total": len(steps) if steps else None,
        "disk_before": free[0] if free else None,
        "disk_peak": min(free) if free else None,
        "disk_after": free[-1] if free else None,
        "vram_peak": peak,
        "outcome": rec.get("state"),
    }
    row["extra"] = {
        "reason": rec.get("reason") or rec.get("blocker"),
        "context_cap_tokens": (context_cap or {}).get("cap"),
        "context_cap_role": (context_cap or {}).get("role"),
        "waits": rec.get("waits"),
        "model_calls": usage.get("model_calls"),
        "units": {"disk_*": "free bytes of the store volume (disk_peak = lowest seen)", "vram_peak": "MiB, whole GPU (not per process)",
                  "tests_*": "supervisor step verdicts (PASS/total)", "compute_s": "active execution seconds"},
    }
    return row


def append_row(store, row):
    """Append `row` unless its task already has one (idempotent on retry/recover). Returns the row, or None if it was a repeat."""
    led = _log(store, LEDGER)
    with led.locked():
        if any(json.loads(line.decode("utf-8")).get("task_id") == row["task_id"] for line in led._read_lines()):
            return None
        led.append(dict(row))
    return row


def record_terminal(s, rec, receipt=None, *, family=None):
    """Hook for every terminal state (COMPLETE/FAILED/STOPPED, or a parked work order): build and append the task's row exactly once."""
    return append_row(s, build_row(rec, receipt, family=family, store=s, context_cap=_cap(s, rec.get("job_id"))))


def has_row(store, task_id):
    return any(r.get("task_id") == task_id for r in _read(store, LEDGER))


def rows(store):
    """Ledger rows without the hash-chain bookkeeping (`hive ledger show`)."""
    return [{k: v for k, v in r.items() if k not in ("prev_sha256", "seq")} for r in _read(store, LEDGER)]


def show(store, limit=20):
    """Plain function for `hive ledger show`: the last `limit` rows, the chain verdict, and the intervention count."""
    r = rows(store)
    return {"rows": r[-limit:] if limit else r, "count": len(r), "chain_ok": _log(store, LEDGER).verify_chain(),
            "interventions": len(interventions(store))}


def intervene(store, what, why, task_id=None):
    """Plain function for `hive intervene "<what>" "<why>" [--task ID]`."""
    return record_intervention(store, what, why, task_id)
