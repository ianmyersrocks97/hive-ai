"""P1-4: one per-task budget (wall clock, retries, tokens, paid USD, disk) that parks the task with a written diagnosis.

Glue only. Tokens/USD are metered through `context_policy.ContextPolicy` (`_charge`, `budget_state`), seeded from the durable
`workorder-usage.jsonl` rows so a restart does not forget spend. Disk uses `disk_admission.tree_bytes`. Parking itself is
`work_orders._park`; this module only decides *whether* a limit is breached and writes the diagnosis file the park reason points at.
Defaults come from `build/build-path-20261208/budgets.yaml` `per_task_defaults` (yaml is already how context_policy loads config).
null = no limit; paid null = unlimited by founder decision but still metered. Retries: 2 (Spec v4 DEC-16) means up to 3 attempts of a step.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from . import disk_admission as DA

DEFAULTS_PATH = Path(__file__).resolve().parents[2] / "build" / "build-path-20261208" / "budgets.yaml"
LIMITS = ("wall_clock_s", "retries", "tokens", "paid_usd", "disk_bytes")
DEFAULT_ATTEMPTS = 3            # work_orders' own per-step default when no retries budget applies
DEFAULT_WALL_S = 600            # work_orders' own default when the order sets no wall_s and defaults are null
SCHEMA = "hive-task-budget-diagnosis-v1"
WHAT = {"wall_clock_s": "work order wall budget exhausted", "retries": "step attempt budget exhausted",
        "tokens": "token budget exhausted", "paid_usd": "paid-spend budget exhausted", "disk_bytes": "disk budget exhausted"}
NEXT = {
    "wall_clock_s": "Split the order into smaller steps or raise wall_s (max 1800), then `hive work retry`. If one step is slow, profile that step first.",
    "retries": "Change the method, not the retry count: use a different tool, action or arguments, or fix the failing check, then submit a new order. `hive work retry` re-parks until the budget is raised.",
    "tokens": "Narrow the packet (fewer or smaller sources), use a local model, or raise budget.tokens in a new order.",
    "paid_usd": "Raise budget.paid_usd or approve OVERSPEND, then `hive work retry`. Check the usage ledger for the call that spent it.",
    "disk_bytes": "Free space or prune this job's output folder, or raise budget.disk_bytes in a new order, then `hive work retry`.",
}


@dataclass(frozen=True)
class TaskBudget:
    wall_clock_s: float | None = DEFAULT_WALL_S
    retries: int | None = 2
    tokens: int | None = None
    paid_usd: float | None = None
    disk_bytes: int | None = None
    retries_explicit: bool = False      # set by an order's own budget: it then caps even an explicit per-step `attempts`


def _num(name, v, integer=False, top=None):
    ok = v is None or (type(v) in ((int,) if integer else (int, float)) and 0 <= v <= (top or float("inf")))
    if not ok:
        raise ValueError(f"budget.{name} must be null or a non-negative {'integer' if integer else 'number'}")
    return v


def load_defaults(path=None) -> TaskBudget:
    """`per_task_defaults` of budgets.yaml. A missing/unreadable file falls back to the code defaults (retries 2, no other limits)."""
    try:
        raw = (yaml.safe_load(Path(path or DEFAULTS_PATH).read_text(encoding="utf-8")) or {}).get("per_task_defaults") or {}
    except (OSError, yaml.YAMLError):
        raw = {}
    h, gib = raw.get("wall_clock_h"), raw.get("disk_gib")
    return TaskBudget(wall_clock_s=None if h is None else float(h) * 3600, retries=_num("retries", raw.get("retries", 2), True, 7),
                      tokens=_num("tokens", raw.get("tokens")), paid_usd=_num("paid_spend_usd", raw.get("paid_spend_usd")),
                      disk_bytes=None if gib is None else int(float(gib) * (1 << 30)))


def from_order(order, defaults: TaskBudget | None = None) -> TaskBudget:
    """Defaults, overridden by the order's `wall_s` and its optional `budget` object. Raises ValueError on a bad budget."""
    b = defaults or load_defaults()
    extra = order.get("budget") or {}
    if not isinstance(extra, dict) or set(extra) - {"retries", "tokens", "paid_usd", "disk_bytes"}:
        raise ValueError("budget may only set retries, tokens, paid_usd, disk_bytes")
    if order.get("wall_s") is not None:
        b = replace(b, wall_clock_s=order["wall_s"])
    elif b.wall_clock_s is None:
        b = replace(b, wall_clock_s=DEFAULT_WALL_S)
    kinds = {"retries": (True, 7), "tokens": (True, None), "paid_usd": (False, None), "disk_bytes": (True, None)}
    for k, v in extra.items():
        _num(k, v, *kinds[k])
    return replace(b, **extra, retries_explicit="retries" in extra)


def attempt_limit(budget: TaskBudget, step) -> int:
    """Attempts of one step = retries + 1. An explicit step `attempts` wins over the default retries, but never over an order's own retries."""
    cap = None if budget.retries is None else budget.retries + 1
    own = step.get("attempts")
    if own is None:
        return cap if cap is not None else DEFAULT_ATTEMPTS
    return min(own, cap) if cap is not None and budget.retries_explicit else own


def _ledger_rows(root, jid):
    try:
        lines = (Path(root) / "workorder-usage.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("task_id") == jid:
            rows.append(r)
    return rows


def measure(root, job, policy) -> dict:
    """Durable measurements for one job. Tokens/USD go through ContextPolicy's own meter (reset, then _charge each ledger row)."""
    policy.reset_task_budget()
    for r in _ledger_rows(root, job["job_id"]):
        policy._charge(float(r.get("cost_usd") or 0), int(r.get("fresh_input_tokens") or 0) + int(r.get("cache_write_tokens") or 0),
                       int(r.get("output_tokens") or 0), int(r.get("cached_read_tokens") or 0))
    state = policy.budget_state()
    try:
        disk = DA.tree_bytes(Path(root).resolve() / "output" / "workorders" / job["job_id"])
    except OSError:
        disk = None   # unobservable: never invent a breach from a failed measurement
    return {"wall_clock_s": job["usage"]["active_s"], "tokens": state["task_tokens"], "paid_usd": state["task_usd"], "disk_bytes": disk}


def check(budget: TaskBudget, measured: dict):
    """First breached boundary limit -> {limit, measured, allowed} or None. (Retries are checked at dispatch: `retries_breach`.)"""
    for k in ("wall_clock_s", "tokens", "paid_usd", "disk_bytes"):
        lim, got = getattr(budget, k), measured.get(k)
        if lim is not None and got is not None and (got >= lim if k == "wall_clock_s" else got > lim):
            return {"limit": k, "measured": got, "allowed": lim}
    return None


def retries_breach(budget: TaskBudget, limit: int, attempts: int, note=None) -> dict:
    return {"limit": "retries", "measured": attempts, "allowed": limit, "retries": budget.retries, "note": note}


def failure_class(attempt) -> str:
    obs, facts = attempt.get("observation") or {}, (attempt.get("observation") or {}).get("facts") or {}
    text = str(obs.get("discrepancy", ""))
    if attempt.get("state") == "INTERRUPTED" or facts.get("uncertain"):
        return "interrupted"
    if facts.get("integrity_failure"):
        return "integrity"
    if text.startswith("adapter exit"):
        return "adapter_exit"
    m = re.match(r"(\w+(?:Error|Exception)):", text)
    return m.group(1) if m else "check_rejected"


def diagnose(job, breach: dict) -> dict:
    """Pure: the written diagnosis for one breach (which limit, measured vs limit, attempts + failure class, next step)."""
    rows = [{"step": i + 1, "capability": st["capability"], "attempt": n + 1, "action": a.get("action"), "state": a.get("state"),
             "failure_class": None if a.get("state") == "ACCEPTED" else failure_class(a),
             "discrepancy": str((a.get("observation") or {}).get("discrepancy", ""))[:300]}
            for i, st in enumerate(job["steps"]) for n, a in enumerate(st["attempts"])]
    limit = breach["limit"]
    failed = [r["failure_class"] for r in rows if r["failure_class"]]
    step = NEXT[limit]
    if limit == "retries" and failed and len(failed) >= 2 and failed[-1] == failed[-2]:
        step = f"The same failure class ({failed[-1]}) repeated; Spec v4 DEC-16 says change the method. " + step
    text = (f"Task {job['job_id']} parked: {WHAT[limit]}. Limit {limit}: measured {breach['measured']} against allowed {breach['allowed']}."
            + (f" {breach['note']}." if breach.get("note") else "")
            + f" {len(rows)} attempt(s) made"
            + ("; failures: " + ", ".join(f"step {r['step']} attempt {r['attempt']} {r['failure_class']}" for r in rows if r["failure_class"]) if failed else "")
            + (f". Last failure: {rows[-1]['discrepancy']}" if rows and rows[-1]["discrepancy"] else "")
            + f". Next step: {step}")
    return {"schema": SCHEMA, "job_id": job["job_id"], "goal": job.get("goal"), "limit": limit, "measured": breach["measured"],
            "allowed": breach["allowed"], "attempts": rows, "suggested_next_step": step, "text": text, "at": time.time()}


def write_diagnosis(root, job, breach: dict) -> str:
    """Write diagnosis.json beside the job's outputs and return the park reason that points at it."""
    d = diagnose(job, breach)
    path = Path(root).resolve() / "output" / "workorders" / job["job_id"] / "diagnosis.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(d, indent=2, sort_keys=True), encoding="utf-8")
    last = next((r["discrepancy"] for r in reversed(d["attempts"]) if r["discrepancy"]), "")
    return (f"budget breach [{d['limit']}]: {WHAT[d['limit']]} (measured {d['measured']}, allowed {d['allowed']})"
            + (f"; last failure: {last[:200]}" if last else "") + f"; diagnosis: {path}")
