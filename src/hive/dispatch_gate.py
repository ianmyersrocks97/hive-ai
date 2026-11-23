"""Single dispatch gate for real local-model requests.

``OllamaAdapter.generate`` is the only place HIVE issues a model request. It
calls ``begin`` (ContextPolicy.preflight, fail-closed -> DispatchBlocked) before
the request and ``finish`` (UsageLedger record + budget charge) after it.
Replay and cached paths never reach the adapter, so they never touch this gate.
The policy and ledger load lazily on the first real dispatch.
"""
from __future__ import annotations

import contextlib
import contextvars
import time
import uuid
from pathlib import Path

from .context_policy import POLICY_PATH, ContextPolicy, DispatchBlocked
from .usage_ledger import UsageLedger, UsageRecord

LEDGER_NAME = "usage-ledger.jsonl"


def _policy_path() -> Path:
    if POLICY_PATH.exists():
        return POLICY_PATH
    return Path(__file__).resolve().parents[2] / POLICY_PATH


def estimate_tokens(text: str) -> int:
    return len(text.encode("utf-8")) // 4 + 1  # same heuristic as cli preflight


class DispatchGate:
    def __init__(self, store_root, policy_path=None, run_id=None):
        self.store_root = Path(store_root)
        self.policy_path = Path(policy_path) if policy_path else None
        self.run_id = run_id or "run-" + uuid.uuid4().hex[:12]
        self._policy = self._ledger = None
        self._seeded = False

    def _ensure(self):
        if self._policy is None:
            self._policy = ContextPolicy(self.policy_path or _policy_path(), self.store_root)
            self._ledger = UsageLedger(self.store_root / LEDGER_NAME, self._policy.pricing)
        return self._policy, self._ledger

    def _model_name(self, policy, model, endpoint):
        if model in policy.models:
            return model
        spec = policy.model_for_endpoint(endpoint)
        return spec.name if spec else model  # unknown name -> preflight blocks it

    def begin(self, *, task_id, model, endpoint, prompt, max_tokens):
        """Preflight a real dispatch. Raises DispatchBlocked; returns a ticket."""
        policy, ledger = self._ensure()
        name = self._model_name(policy, model, endpoint)
        if not self._seeded and name in policy.models:
            # Budgets are cumulative across processes: replay prior ledger spend once.
            totals = ledger.totals()
            spent = totals["usd_measured"] + totals["usd_estimated"]
            if spent or totals["output_tokens"] or totals["fresh_input_tokens"]:
                policy.record_usage(model_name=name, input_tokens=totals["fresh_input_tokens"],
                                    output_tokens=totals["output_tokens"],
                                    cached_input_tokens=totals["cached_read_tokens"], cost_usd=spent, requests=0)
            self._seeded = True
        est_in = estimate_tokens(prompt)
        estimated = policy.models[name].cost_usd(est_in, max_tokens) if name in policy.models else None
        gate = policy.preflight(task_id=task_id, model_name=name, requested_tokens=est_in,
                                estimated_cost_usd=estimated)
        if not gate["eligible"]:
            raise DispatchBlocked(f"preflight gate blocked dispatch for {task_id}: " + "; ".join(gate["reasons"]))
        return {"task_id": task_id, "model": name, "est_in": est_in, "start": time.monotonic()}

    def finish(self, ticket, response):
        """Record usage after a completed call. Measured iff Ollama reported both counts."""
        policy, ledger = self._ensure()
        out, prompt = response.get("eval_count"), response.get("prompt_eval_count")
        measured = type(prompt) is int and prompt >= 0 and type(out) is int and out >= 0
        fresh = prompt if measured else ticket["est_in"]
        out = out if type(out) is int and out >= 0 else 0
        rec = UsageRecord(run_id=self.run_id, parent_run_id=None, task_id=ticket["task_id"], model=ticket["model"],
                          fresh_input_tokens=fresh, cached_read_tokens=0, cache_write_tokens=0, output_tokens=out,
                          wall_seconds=time.monotonic() - ticket["start"], measured=measured,
                          source="ollama_response" if measured else "estimate")
        ledger.record(rec)
        policy.record_usage(model_name=ticket["model"], input_tokens=fresh, output_tokens=out,
                            cost_usd=ledger.cost_usd(rec))


_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("hive_dispatch_gate", default=None)


def active_gate():
    return _ACTIVE.get()


@contextlib.contextmanager
def use_gate(gate):
    """Scope a gate to the dispatches made inside the block (no signature change for execute())."""
    token = _ACTIVE.set(gate)
    try:
        yield gate
    finally:
        _ACTIVE.reset(token)
