"""Cache-aware usage + cost accounting append-only JSONL ledger.

Each line stores ``prev_sha256`` = sha256 of the previous line's raw bytes
("" for the first), forming a tamper-evident chain. Costs are computed per
model using a pricing map keyed by model name with per-1M-token USD prices for
``fresh_input``, ``cached_read``, ``cache_write`` and ``output``. Unknown
models raise ``KeyError`` (never zero). Measured and estimated costs are kept
separately.

P05 adds endpoint-semantics observations (``normalize_usage`` / ``aggregate_usage`` at the end of this module):
raw-preserving, nullable-per-field token counts (absent != explicit 0), exact-receipt dedup, retries as distinct
requests, cumulative streams replaced not summed, explicit parent->child coverage, observed cost vs price estimate.
They are stored as extra ``kind: usage_observation`` rows in the same hash chain; existing rows, totals and the
conservative ``reserve`` estimates are untouched and remain a separate concept.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class UsageRecord:
    """A single usage measurement or estimate."""

    run_id: str
    parent_run_id: str | None
    task_id: str
    model: str
    fresh_input_tokens: int
    cached_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    wall_seconds: float
    measured: bool
    source: str


def _win_api():
    """kernel32 with explicit pointer-sized signatures (HANDLE is 64-bit)."""
    import ctypes
    from ctypes import wintypes as w

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", w.DWORD),
                    ("OffsetHigh", w.DWORD), ("hEvent", ctypes.c_void_p)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    H, P, D, B = ctypes.c_void_p, ctypes.POINTER(OVERLAPPED), w.DWORD, w.BOOL
    k.CreateFileW.argtypes = [w.LPCWSTR, D, D, ctypes.c_void_p, D, D, H]
    k.CreateFileW.restype = H
    k.CreateEventW.argtypes = [ctypes.c_void_p, B, B, w.LPCWSTR]
    k.CreateEventW.restype = H
    k.LockFileEx.argtypes = [H, D, D, D, D, P]
    k.LockFileEx.restype = B
    k.UnlockFileEx.argtypes = [H, D, D, D, P]
    k.UnlockFileEx.restype = B
    k.WaitForSingleObject.argtypes = [H, D]
    k.WaitForSingleObject.restype = D
    k.CancelIoEx.argtypes = [H, P]
    k.CancelIoEx.restype = B
    k.GetOverlappedResult.argtypes = [H, P, ctypes.POINTER(D), B]
    k.GetOverlappedResult.restype = B
    k.CloseHandle.argtypes = [H]
    k.CloseHandle.restype = B
    return k, OVERLAPPED


def _win_lock(lock_path: Path, timeout_s: float) -> int:
    """Kernel-queued exclusive lock on byte 0 of the lock file (FIFO-ish, no poll starvation); returns the file handle."""
    import ctypes
    from ctypes import wintypes as w

    k, OVERLAPPED = _win_api()

    def fail():
        return ctypes.WinError(ctypes.get_last_error())

    h = k.CreateFileW(str(lock_path), 0xC0000000, 7, None, 4, 0x40000000, None)  # R|W, share all, OPEN_ALWAYS, OVERLAPPED
    if h is None or h == ctypes.c_void_p(-1).value:
        raise fail()
    ev = k.CreateEventW(None, True, False, None)
    if not ev:
        err = fail()
        k.CloseHandle(h)
        raise err
    ov = OVERLAPPED()
    ov.hEvent = ev
    done = ctypes.c_ulong(0)
    try:
        if not k.LockFileEx(h, 2, 0, 1, 0, ctypes.byref(ov)):  # LOCKFILE_EXCLUSIVE_LOCK
            if ctypes.get_last_error() != 997:  # ERROR_IO_PENDING
                raise fail()
            if k.WaitForSingleObject(ev, max(0, int(timeout_s * 1000))) != 0:
                k.CancelIoEx(h, ctypes.byref(ov))
                if not k.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(done), True):
                    if ctypes.get_last_error() == 995:  # ERROR_OPERATION_ABORTED: cancelled before the grant
                        raise TimeoutError(f"timed out waiting for lock on {lock_path}")
                    raise fail()
                # else: granted in the race with the cancel; we hold the lock
            elif not k.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(done), True):
                raise fail()
    except BaseException:
        k.CloseHandle(ev)
        k.CloseHandle(h)
        raise
    k.CloseHandle(ev)
    return h


def _win_unlock(h: int) -> None:
    import ctypes

    k, OVERLAPPED = _win_api()
    ov = OVERLAPPED()
    try:
        k.UnlockFileEx(h, 0, 1, 0, ctypes.byref(ov))
    finally:
        k.CloseHandle(h)  # closing the handle releases the lock regardless



class UsageLedger:
    """Append-only JSONL ledger with a hash chain over line bytes."""

    def __init__(self, path: str | Path, pricing: dict[str, dict[str, float]]) -> None:
        self.path = Path(path)
        self.pricing = pricing
        self._lock = threading.RLock()
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self.lock_fd: int | None = None
        self._depth = 0
        self.lock_timeout_s = 10.0
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # ---- cost computation -------------------------------------------------

    def _price(self, model: str) -> dict[str, float]:
        if model not in self.pricing:
            raise KeyError(f"unknown model: {model}")
        return self.pricing[model]

    def cost_usd(self, rec: UsageRecord) -> float:
        """USD cost of a record using per-1M-token pricing."""
        price = self._price(rec.model)
        for name in ("fresh_input_tokens", "cached_read_tokens", "cache_write_tokens", "output_tokens"):
            v = getattr(rec, name)
            if type(v) is not int or v < 0:  # a negative or non-integer count would buy budget
                raise ValueError(f"{name} must be a non-negative integer, got {v!r}")
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in price.values()):
            raise ValueError(f"price table for {rec.model} must be finite and non-negative")
        return (
            price["fresh_input"] * rec.fresh_input_tokens / 1e6
            + price["cached_read"] * rec.cached_read_tokens / 1e6
            + price["cache_write"] * rec.cache_write_tokens / 1e6
            + price["output"] * rec.output_tokens / 1e6
        )

    # ---- append / read ----------------------------------------------------

    def _read_lines(self) -> list[bytes]:
        if not self.path.exists():
            return []
        with self.path.open("rb") as handle:
            return [line for line in handle.readlines() if line.strip()]

    def _tail(self) -> tuple[str, int]:
        """(sha256 of the last line, line count); caller holds the cross-process lock."""
        lines = self._read_lines()
        return (hashlib.sha256(lines[-1]).hexdigest() if lines else ""), len(lines)

    def append(self, entry: dict[str, Any]) -> None:
        """Append one hash-chained, sequenced JSON line under the cross-process lock."""
        with self.locked():
            if self.path.exists() and self.path.stat().st_size:
                with self.path.open("rb") as handle:
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":  # torn tail from a crashed write: never glue onto it
                        raise ValueError(f"usage ledger {self.path} has a torn last line; operator repair required")
            prev, count = self._tail()
            entry["prev_sha256"], entry["seq"] = prev, count
            line = (json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
            with self.path.open("ab") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())

    def record(self, rec: UsageRecord, reservation_id: str | None = None) -> None:
        """Append a record to the ledger, chaining on the previous line. Settles ``reservation_id`` if given."""
        cost = self.cost_usd(rec)
        entry: dict[str, Any] = {
            "run_id": rec.run_id,
            "parent_run_id": rec.parent_run_id,
            "task_id": rec.task_id,
            "model": rec.model,
            "fresh_input_tokens": rec.fresh_input_tokens,
            "cached_read_tokens": rec.cached_read_tokens,
            "cache_write_tokens": rec.cache_write_tokens,
            "output_tokens": rec.output_tokens,
            "wall_seconds": rec.wall_seconds,
            "measured": rec.measured,
            "source": rec.source,
            "cost_usd": cost,
        }
        if reservation_id:
            entry["reservation_id"] = reservation_id
        self.append(entry)

    def reserve(self, run_id: str, task_id: str, model: str, est_cost_usd: float) -> str:
        """Append an allocation record (estimated cost held against the budget until settled by ``record``).

        Call inside ``locked()`` together with the budget check so check+allocate is one atomic step.
        An interrupted request never settles, so its reservation stays counted (conservative, never refunded).
        """
        if type(est_cost_usd) not in (int, float) or not math.isfinite(est_cost_usd) or est_cost_usd < 0:
            raise ValueError(f"reservation cost must be finite and non-negative, got {est_cost_usd!r}")
        rid = uuid.uuid4().hex
        self.append({"kind": "reservation", "reservation_id": rid, "run_id": run_id, "task_id": task_id,
                      "model": model, "cost_usd": float(est_cost_usd)})
        return rid

    def release(self, reservation_id: str) -> None:
        """Void a reservation whose request never left the process (nothing was spent)."""
        self.append({"kind": "release", "reservation_id": reservation_id})

    def outstanding_reserved_usd(self) -> float:
        """Estimated cost of reservations with no settling usage record."""
        recs = self._iter_all()
        settled = {r["reservation_id"] for r in recs if r.get("kind") != "reservation" and r.get("reservation_id")}  # usage or release
        return sum(r["cost_usd"] for r in recs if r.get("kind") == "reservation" and r["reservation_id"] not in settled)

    @contextlib.contextmanager
    def locked(self):
        """Re-entrant cross-process exclusive lock; raises (never proceeds unlocked) on any lock error."""
        with self._lock:
            if self._depth == 0:
                self._acquire_lock()
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
                if self._depth == 0:
                    self._release_lock()

    def _acquire_lock(self) -> None:
        if os.name == "nt":
            self.lock_fd = _win_lock(self.lock_path, self.lock_timeout_s)
            return
        # ponytail: POSIX flock is still a non-fair poll (10 ms); a queued blocking flock + alarm if starvation shows up there
        import fcntl

        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o644)
        deadline = time.monotonic() + self.lock_timeout_s
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.lock_fd = fd
                return
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise TimeoutError(f"timed out waiting for lock on {self.lock_path}") from None
                time.sleep(0.01)

    def _release_lock(self) -> None:
        fd, self.lock_fd = self.lock_fd, None
        if fd is None:
            return
        if os.name == "nt":
            _win_unlock(fd)
            return
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _iter_all(self) -> list[dict[str, Any]]:
        rows = [json.loads(line.decode("utf-8")) for line in self._read_lines()]
        for r in rows:  # a forged negative (or non-numeric) cost line must never reduce what is counted as spent
            c = r.get("cost_usd", 0)
            if type(c) not in (int, float) or not math.isfinite(c) or c < 0:
                raise ValueError(f"usage ledger line {r.get('seq')} has an invalid cost_usd {c!r}")
        return rows

    def _iter_records(self) -> list[dict[str, Any]]:
        return [r for r in self._iter_all() if r.get("kind") not in ("reservation", "release", "genesis", "usage_observation")]

    # ---- endpoint-semantics observations (P05; additive: old rows/totals/reservations are untouched) ----

    def observations(self, invocation_id: str | None = None) -> list[dict[str, Any]]:
        rows = [r["observation"] for r in self._iter_all() if r.get("kind") == "usage_observation"]
        return [o for o in rows if invocation_id is None or o.get("invocation_id") == invocation_id]

    def append_observation(self, obs: dict[str, Any]) -> dict[str, Any]:
        """Append one ``normalize_usage`` observation. Exact redelivery (same observation_id and content) appends nothing; a conflicting one raises
        ``UsageConflict`` before any byte is written. Rows are never rewritten; this is raw receipt evidence, not a spend authority (``reserve`` stays separate)."""
        with self.locked():
            existing = self.observations()
            aggregate_usage(existing + [obs])  # validates the observation and refuses conflicts against everything already recorded
            if any(o["observation_id"] == obs["observation_id"] for o in existing):
                return {"appended": False, "reason": "exact_duplicate"}
            self.append({"kind": "usage_observation", "observation": obs})
            return {"appended": True}

    def usage_aggregate(self, invocation_id: str | None = None) -> dict[str, Any]:
        return aggregate_usage(self.observations(invocation_id))

    # ---- totals -----------------------------------------------------------

    def totals(self, run_id: str | None = None, include_children: bool = True) -> dict[str, Any]:
        """Aggregate token/cost totals, optionally rolling up the parent chain."""
        records = self._iter_records()
        selected: list[dict[str, Any]] = []
        for rec in records:
            if run_id is None:
                selected.append(rec)
                continue
            if rec["run_id"] == run_id:
                selected.append(rec)
            elif include_children and self._descends_from(rec, run_id, records):
                selected.append(rec)

        fresh = sum(r["fresh_input_tokens"] for r in selected)
        cached_read = sum(r["cached_read_tokens"] for r in selected)
        cache_write = sum(r["cache_write_tokens"] for r in selected)
        output = sum(r["output_tokens"] for r in selected)
        usd_measured = sum(r["cost_usd"] for r in selected if r["measured"])
        usd_estimated = sum(r["cost_usd"] for r in selected if not r["measured"])
        return {
            "fresh_input_tokens": fresh,
            "cached_read_tokens": cached_read,
            "cache_write_tokens": cache_write,
            "output_tokens": output,
            "usd_measured": usd_measured,
            "usd_estimated": usd_estimated,
        }

    def _descends_from(self, rec: dict[str, Any], ancestor: str, all_records: list[dict[str, Any]]) -> bool:
        by_run: dict[str, dict[str, Any]] = {}
        for r in all_records:
            by_run[r["run_id"]] = r
        seen: set[str] = set()
        current: str | None = rec.get("parent_run_id")
        while current is not None and current not in seen:
            seen.add(current)
            if current == ancestor:
                return True
            parent = by_run.get(current)
            if parent is None:
                return False
            current = parent.get("parent_run_id")
        return False

    # ---- verify chain -----------------------------------------------------

    def verify_chain(self) -> bool:
        """Return True iff every line's prev_sha256 matches the prior line's sha256."""
        lines = self._read_lines()
        prev = ""
        for n, line in enumerate(lines):
            try:
                entry = json.loads(line.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return False
            if not isinstance(entry, dict):
                return False
            if entry.get("prev_sha256") != prev or entry.get("seq", n) != n:
                return False
            prev = hashlib.sha256(line).hexdigest()
        return True


class HostedLedger(UsageLedger):
    """The hosted-spend ledger: lives outside the store (configs/model_dispatch.json budget.ledger, under the user profile) and FAILS CLOSED.
    `check()` refuses a missing, emptied, truncated, chain-broken or negative-cost ledger. The ledger starts with a genesis line written only by `init()`
    (scripts/init_hosted_ledger.py); a sidecar `.head` file holds the last (seq, sha256), so cutting lines off the end is detected too.
    ponytail: the head file has the ledger's own trust level (neither is keyed); the threat model puts both out of the store writer's reach."""

    @property
    def head_path(self) -> Path:
        return self.path.with_name(self.path.name + ".head")

    def append(self, entry: dict[str, Any]) -> None:
        with self.locked():
            super().append(entry)
            lines = self._read_lines()
            tmp = self.head_path.with_name(self.head_path.name + ".tmp")
            tmp.write_text(json.dumps({"seq": len(lines) - 1, "sha256": hashlib.sha256(lines[-1]).hexdigest()}), encoding="utf-8")
            os.replace(tmp, self.head_path)

    def init(self) -> None:
        """Create the ledger with its genesis line. Refuses when either file already exists (an existing ledger is never reset)."""
        with self.locked():
            if self.path.exists() or self.head_path.exists():
                raise ValueError(f"hosted ledger {self.path} already exists: never re-initialised")
            self.append({"kind": "genesis", "run_id": "genesis", "cost_usd": 0.0, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})

    def check(self) -> None:
        """Raise ValueError unless the ledger is intact. Call inside `locked()` together with the budget check."""
        lines = self._read_lines()
        if not lines:
            raise ValueError("hosted spend ledger is missing or empty (fail closed; init it with scripts/init_hosted_ledger.py)")
        if not self.verify_chain():
            raise ValueError("hosted spend ledger hash chain is broken")
        if json.loads(lines[0]).get("kind") != "genesis":
            raise ValueError("hosted spend ledger has no genesis line")
        try:
            head = json.loads(self.head_path.read_text(encoding="utf-8"))
            seq, sha = head["seq"], head["sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError("hosted spend ledger head file is missing or unreadable") from None
        if type(seq) is not int or not 0 <= seq < len(lines) or hashlib.sha256(lines[seq]).hexdigest() != sha:
            raise ValueError("hosted spend ledger is truncated or rewritten (head mismatch)")
        self._iter_all()  # also refuses negative costs


# ======================================================================================================================
# P05 endpoint-semantics usage observations. Pure functions; no I/O, no model calls, no new accounting authority.
# ======================================================================================================================

USAGE_SCHEMA = "hive.usage_observation/1"
AGGREGATE_SCHEMA = "hive.usage_aggregate/1"
FIELDS = ("input_total", "fresh_input", "cache_read", "cache_write", "output", "reasoning")
AGG_FIELDS = FIELDS + ("output_total",)   # output_total = every generated token (output, plus reasoning when the endpoint keeps it disjoint)
MODES = ("per_request", "cumulative")
CACHE_SEMANTICS = (None, "subset_of_input", "disjoint")
REASONING_SEMANTICS = (None, "included_in_output", "disjoint")


class UsageConflict(ValueError):
    """Two observations claim the same identity with different content, or coverage is cyclic: refused, never merged."""


def _profile(name, *, input_total=None, fresh_input=None, cache_read=None, cache_write=None, output=None, reasoning=None, cache=None, reasoning_semantics=None,
             authority="gateway", added_to_gateway=True, cost=None, epoch=None, pricing=None):
    return {"name": name, "paths": {"input_total": input_total, "fresh_input": fresh_input, "cache_read": cache_read, "cache_write": cache_write, "output": output, "reasoning": reasoning},
            "cache": cache, "reasoning": reasoning_semantics, "authority": authority, "added_to_gateway": added_to_gateway, "cost": cost, "epoch": epoch, "pricing": pricing}


PROFILES = {
    # OpenAI-style chat usage (LM Studio gateway, harness proxy): cached_tokens is a SUBSET of prompt_tokens; reasoning_tokens are INCLUDED in completion_tokens; no cache-write field.
    "openai_chat": _profile("openai_chat", input_total="prompt_tokens", cache_read="prompt_tokens_details.cached_tokens", output="completion_tokens",
                            reasoning="completion_tokens_details.reasoning_tokens", cache="subset_of_input", reasoning_semantics="included_in_output"),
    # Anthropic-style: input_tokens is the FRESH remainder; cache read/creation are DISJOINT buckets; thinking is billed inside output_tokens and not itemised.
    "anthropic_messages": _profile("anthropic_messages", fresh_input="input_tokens", cache_read="cache_read_input_tokens", cache_write="cache_creation_input_tokens",
                                   output="output_tokens", cache="disjoint", authority="provider"),
    # Native OpenCode step tokens: input is fresh, cache read/write disjoint, reasoning disjoint from output. Reported beside the gateway, never added to it.
    "opencode_native": _profile("opencode_native", fresh_input="input", cache_read="cache.read", cache_write="cache.write", output="output", reasoning="reasoning",
                                cache="disjoint", reasoning_semantics="disjoint", authority="native_harness", added_to_gateway=False),
}


def resolve_profile(profile: Any) -> dict[str, Any]:
    """A profile is a built-in name or a dict shaped like PROFILES entries (``paths`` use dotted keys; ``None`` = field not exposed by the endpoint)."""
    if isinstance(profile, str):
        if profile not in PROFILES:
            raise ValueError(f"unknown endpoint profile {profile!r}")
        return json.loads(json.dumps(PROFILES[profile]))
    if not isinstance(profile, dict) or not isinstance(profile.get("name"), str) or not profile["name"]:
        raise ValueError("endpoint_profile must be a built-in name or a dict with a name")
    base = json.loads(json.dumps(_profile(profile["name"])))
    base.update({k: v for k, v in json.loads(json.dumps(profile)).items() if k != "paths"})
    base["paths"].update(profile.get("paths") or {})
    if set(base["paths"]) != set(FIELDS) or any(v is not None and not (isinstance(v, str) and v) for v in base["paths"].values()):
        raise ValueError("profile paths must name exactly " + ", ".join(FIELDS) + " as dotted keys or None")
    if base["cache"] not in CACHE_SEMANTICS or base["reasoning"] not in REASONING_SEMANTICS:
        raise ValueError("unknown cache/reasoning semantics")
    return base


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _dig(raw: Any, path: str) -> tuple[bool, Any]:
    cur = raw
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _read(raw: Any, path: str | None) -> tuple[int | None, str]:
    """(value, presence). presence: reported (incl. explicit 0) | absent (missing or null) | invalid (never coerced) | not_exposed (the endpoint has no such field)."""
    if path is None:
        return None, "not_exposed"
    found, v = _dig(raw, path)
    if not found or v is None:
        return None, "absent"
    return (v, "reported") if type(v) is int and v >= 0 else (None, "invalid")


def _money(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(v) and v >= 0


def _estimate(pricing: Any, val: dict[str, Any], write_exposed: bool) -> float | None:
    """Price-based ESTIMATE from the profile's own per-1M price table; unknown (None) unless every priced class is known."""
    if not isinstance(pricing, dict) or not all(_money(pricing.get(k)) for k in ("fresh_input", "cached_read", "cache_write", "output")):
        return None
    if val["fresh_input"] is None or val["cache_read"] is None or val["output_total"] is None:
        return None
    if val["cache_write"] is None and (write_exposed or pricing["cache_write"] > 0):
        return None
    return (pricing["fresh_input"] * val["fresh_input"] + pricing["cached_read"] * val["cache_read"] + pricing["cache_write"] * (val["cache_write"] or 0)
            + pricing["output"] * val["output_total"]) / 1e6


def _derive(raw: Any, p: dict[str, Any]) -> dict[str, Any]:
    issues: list[str] = []
    if raw is None:
        issues.append("usage_missing")
    elif not isinstance(raw, dict):
        issues.append("usage_not_object")
    val: dict[str, Any] = {}
    st: dict[str, str] = {}
    for f in FIELDS:
        val[f], st[f] = _read(raw, p["paths"][f])
        if st[f] == "invalid":
            issues.append(f"{f}_invalid")

    def bad(f: str, why: str) -> None:
        val[f], st[f] = None, "invalid"
        issues.append(why)

    tot, fr, rd, wr = (val[k] for k in ("input_total", "fresh_input", "cache_read", "cache_write"))
    if p["cache"] == "subset_of_input" and tot is not None:
        for f in ("cache_read", "cache_write"):
            if val[f] is not None and val[f] > tot:
                bad(f, f"{f}_exceeds_input_total")
        rd, wr = val["cache_read"], val["cache_write"]
        if rd is not None and (wr is not None or st["cache_write"] == "not_exposed"):
            fresh = tot - rd - (wr or 0)
            if fresh < 0:
                bad("cache_read", "cache_exceeds_input_total")
                if wr is not None:
                    bad("cache_write", "cache_exceeds_input_total")
            elif fr is None:
                val["fresh_input"], st["fresh_input"] = fresh, "derived"
            elif fr != fresh:
                issues.append("fresh_input_inconsistent")
    elif p["cache"] == "disjoint" and all(val[k] is not None for k in ("fresh_input", "cache_read", "cache_write")):
        total = val["fresh_input"] + val["cache_read"] + val["cache_write"]
        if tot is None:
            val["input_total"], st["input_total"] = total, "derived"
        elif tot != total:
            issues.append("input_total_inconsistent")
    if p["reasoning"] == "included_in_output" and val["reasoning"] is not None and val["output"] is not None and val["reasoning"] > val["output"]:
        bad("reasoning", "reasoning_exceeds_output")
    if val["output"] is None:
        out_total = None
    elif p["reasoning"] == "disjoint":
        out_total = None if val["reasoning"] is None else val["output"] + val["reasoning"]
    else:
        out_total = val["output"]
    val["output_total"], st["output_total"] = out_total, "derived" if out_total is not None else "absent"

    def cov(names: tuple[str, ...]) -> str:
        rel = [n for n in names if st[n] != "not_exposed"]
        if not rel:
            return "not_exposed"
        k = sum(val[n] is not None for n in rel)
        return "complete" if k == len(rel) else "unknown" if k == 0 else "partial"

    coverage = {"input": cov(("input_total",)), "output": cov(("output_total",)), "cache": cov(("cache_read", "cache_write")),
                "reasoning": cov(("reasoning",)), "overall": cov(FIELDS)}
    observed, ost = (None, "not_exposed")
    if p.get("cost"):
        found, c = _dig(raw, p["cost"])
        observed, ost = (c, "reported") if found and _money(c) else (None, "absent" if not found or c is None else "invalid")
        if ost == "invalid":
            issues.append("observed_cost_invalid")
    estimated = _estimate(p.get("pricing"), val, st["cache_write"] != "not_exposed")
    cost = {"observed_usd": float(observed) if observed is not None else None, "observed_status": ost, "estimated_usd": estimated,
            "status": "observed" if observed is not None else "estimated" if estimated is not None else "unknown"}
    epoch = None
    if p.get("epoch"):
        _, epoch = _dig(raw, p["epoch"])
    return {"fields": val, "presence": st, "coverage": coverage, "issues": issues, "cost": cost, "epoch": epoch}


def _ids(**kw: Any) -> None:
    for k, v in kw.items():
        if not isinstance(v, str) or not v:
            raise ValueError(f"{k} must be a non-empty string")


def normalize_usage(raw: Any, *, endpoint_profile: Any, invocation_id: str, request_id: str, observation_id: str, mode: str = "per_request",
                    scope: str = "request", included_request_ids: Any = (), prior: dict[str, Any] | None = None) -> dict[str, Any]:
    """Raw endpoint usage -> one observation. The raw object is preserved verbatim; every field is nullable with its own presence/coverage (absent is never zero,
    invalid counters are never coerced). ``mode='cumulative'`` marks a running total that REPLACES earlier ones from the same (invocation, request, scope); pass the
    previous observation as ``prior`` to record regression/epoch. ``scope!='request'`` with ``included_request_ids`` declares which requests this total already includes."""
    p = resolve_profile(endpoint_profile)
    _ids(invocation_id=invocation_id, request_id=request_id, observation_id=observation_id, scope=scope)
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if isinstance(included_request_ids, (str, bytes)):
        raise ValueError("included_request_ids must be a sequence of request ids")
    inc = list(included_request_ids)
    _ids(**{f"included_request_ids[{i}]": v for i, v in enumerate(inc)})
    if len(set(inc)) != len(inc) or request_id in inc or (scope == "request" and inc):
        raise ValueError("included_request_ids must be unique, exclude the request itself and need a non-request scope")
    raw_c = None if raw is None else json.loads(json.dumps(raw))
    d = _derive(raw_c, p)
    obs: dict[str, Any] = {"schema": USAGE_SCHEMA, "invocation_id": invocation_id, "request_id": request_id, "observation_id": observation_id, "mode": mode, "scope": scope,
                           "included_request_ids": inc, "profile": p, "authority": p["authority"], "added_to_gateway": bool(p["added_to_gateway"]),
                           "semantics": {"cache": p["cache"], "reasoning": p["reasoning"]}, "raw": raw_c, **d}
    obs["cumulative"] = None
    if mode == "cumulative":
        reg: list[str] = []
        prior_id = None
        if prior is not None:
            _check(prior)
            if prior["mode"] != "cumulative" or any(prior[k] != obs[k] for k in ("invocation_id", "request_id", "scope", "profile")):
                raise ValueError("prior must be the previous cumulative observation of the same invocation/request/scope and full endpoint profile")
            prior_id = prior["observation_id"]
            reg = [f for f in AGG_FIELDS if prior["fields"][f] is not None and obs["fields"][f] is not None and obs["fields"][f] < prior["fields"][f]]
            reset = "declared_epoch" if prior["epoch"] is not None and obs["epoch"] is not None and prior["epoch"] != obs["epoch"] else "unknown" if reg else None
        else:
            reset = None
        obs["cumulative"] = {"prior_observation_id": prior_id, "regressed_fields": reg, "reset": reset}
    elif prior is not None:
        raise ValueError("prior applies to cumulative observations only")
    obs["content_sha256"] = _sha({k: obs[k] for k in ("invocation_id", "request_id", "mode", "scope", "included_request_ids", "profile", "raw")})
    obs["sha256"] = _sha({k: v for k, v in obs.items() if k != "sha256"})
    return obs


def _verify(o: dict[str, Any]) -> None:
    _ids(invocation_id=o["invocation_id"], request_id=o["request_id"], observation_id=o["observation_id"], scope=o["scope"])
    if o["mode"] not in MODES:
        raise ValueError("unknown mode")
    inc = o["included_request_ids"]
    if not isinstance(inc, list):
        raise ValueError("included_request_ids must be a list")
    _ids(**{f"included_request_ids[{i}]": v for i, v in enumerate(inc)})
    if len(set(inc)) != len(inc) or o["request_id"] in inc or (o["scope"] == "request" and inc):
        raise ValueError("included_request_ids must be unique, exclude the request itself and need a non-request scope")
    p = resolve_profile(o["profile"])
    if p != o["profile"]:
        raise UsageConflict("profile is not in canonical form")
    # authority flags are derived from the profile; an edited flag is never trusted
    if o["authority"] != p["authority"] or o["added_to_gateway"] is not bool(p["added_to_gateway"]) or o["semantics"] != {"cache": p["cache"], "reasoning": p["reasoning"]}:
        raise UsageConflict("authority/added_to_gateway/semantics do not match the endpoint profile")
    d = _derive(o["raw"], p)
    if any(o.get(k) != d[k] for k in ("fields", "presence", "coverage", "issues", "cost", "epoch")):
        raise UsageConflict("does not match its own raw usage and profile")
    cum = o["cumulative"]
    if o["mode"] == "per_request":
        if cum is not None:
            raise UsageConflict("per_request observation carries cumulative state")
    elif not (isinstance(cum, dict) and set(cum) == {"prior_observation_id", "regressed_fields", "reset"} and isinstance(cum["regressed_fields"], list)
              and set(cum["regressed_fields"]) <= set(AGG_FIELDS) and cum["reset"] in (None, "declared_epoch", "unknown")):
        raise UsageConflict("malformed cumulative state")
    if o.get("content_sha256") != _sha({k: o[k] for k in ("invocation_id", "request_id", "mode", "scope", "included_request_ids", "profile", "raw")}):
        raise UsageConflict("content digest mismatch")
    if o.get("sha256") != _sha({k: v for k, v in o.items() if k != "sha256"}):
        raise UsageConflict("observation digest mismatch")


def _check(o: Any) -> None:
    """Refuse a malformed or edited observation: re-derive identity, profile, authority flags, values and both digests from its own preserved raw + profile."""
    if not isinstance(o, dict) or o.get("schema") != USAGE_SCHEMA:
        raise UsageConflict("not a usage observation")
    try:
        _verify(o)
    except UsageConflict as exc:
        raise UsageConflict(f"observation {o.get('observation_id')!r}: {exc}") from None
    except (KeyError, TypeError, ValueError) as exc:
        raise UsageConflict(f"malformed usage observation {o.get('observation_id')!r}: {exc!r}") from None


def _series(vals: list[tuple[Any, Any]]) -> tuple[Any, Any, bool]:
    """Reduce an ordered cumulative series of (epoch, value|None) to (total|None, lower_bound, unknown_reset).
    Replace, never sum, within an epoch; a DECLARED new epoch adds the finished epoch's last value; a regression with no epoch change is an unknown reset.
    A snapshot that omits the field makes the total unknown but never hides the last known value from the regression comparison."""
    base, base_known, unknown = 0, 0, False
    epoch, last, ref, emax = vals[0][0], None, None, 0
    for e, v in vals:
        if e is not None and epoch is not None and e != epoch:   # explicit epoch change: counters restarted
            base = None if base is None or last is None else base + last
            base_known += emax
            epoch, last, ref, emax = e, None, None, 0
        elif e is not None:
            epoch = e   # a missing label never declares a reset or erases the last known epoch
        if v is None:
            last = None
            continue
        if ref is not None and v < ref:
            unknown = True
        last = ref = v
        emax = max(emax, v)
    total = None if unknown or base is None or last is None else base + last
    return total, base_known + emax, unknown


def _unit(key: tuple[str, str, str], grp: list[dict[str, Any]]) -> dict[str, Any]:
    last = grp[-1]
    unit = {"key": key, "observation_ids": [o["observation_id"] for o in grp], "added_to_gateway": last["added_to_gateway"], "includes": set(last["included_request_ids"]),
            "profile": last["profile"]["name"], "reset_unknown": [], "overlap": False,
            "not_exposed": {f for f, s in last["presence"].items() if s == "not_exposed"}}
    if last["mode"] == "per_request":
        unit["fields"] = dict(last["fields"])
        unit["known"] = {f: (v or 0) for f, v in last["fields"].items()}
        unit["observed"], unit["observed_known"] = last["cost"]["observed_usd"], last["cost"]["observed_usd"] or 0.0
        unit["estimated"] = last["cost"]["estimated_usd"]
        return unit
    unit["fields"], unit["known"] = {}, {}
    for f in AGG_FIELDS:
        total, known, unk = _series([(o["epoch"], o["fields"][f]) for o in grp])
        unit["fields"][f], unit["known"][f] = total, known
        if unk:
            unit["reset_unknown"].append(f)
    costs = [(o["epoch"], o["cost"]["observed_usd"]) for o in grp]
    total, known, unk = _series(costs)
    unit["observed"], unit["observed_known"] = total, known
    unit["estimated"] = _estimate(last["profile"].get("pricing"), unit["fields"], last["presence"]["cache_write"] != "not_exposed")
    return unit


def _reduce(units: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(units)
    fields, known, fcov = {}, {}, {}
    for f in AGG_FIELDS:
        ok = [u["fields"][f] for u in units if u["fields"][f] is not None and not u["overlap"]]
        fcov[f] = "none" if n == 0 else "complete" if len(ok) == n else "unknown" if not ok else "partial"
        fields[f] = sum(ok) if fcov[f] == "complete" else None
        known[f] = sum(u["known"][f] for u in units if not u["overlap"])

    def group(names: tuple[str, ...]) -> str:
        names = tuple(x for x in names if any(x not in u["not_exposed"] for u in units)) or names   # a field no unit's endpoint exposes is not a coverage gap
        cs = {fcov[x] for x in names}
        return "none" if cs == {"none"} else "complete" if cs == {"complete"} else "unknown" if cs == {"unknown"} else "partial"

    obs_all = n > 0 and all(u["observed"] is not None and not u["overlap"] for u in units)
    est_all = n > 0 and all(u["estimated"] is not None and not u["overlap"] for u in units)
    observed = sum(u["observed"] for u in units) if obs_all else None
    estimated = sum(u["estimated"] for u in units) if est_all else None
    return {"fields": fields, "known": known, "field_coverage": fcov, "units": n,
            "coverage": group(("input_total", "output_total")), "cache_coverage": group(("cache_read", "cache_write")),
            "cost": {"observed_usd": observed, "observed_known_usd": sum(u["observed_known"] for u in units if not u["overlap"]),
                     "estimated_usd": estimated, "status": "observed" if observed is not None else "estimated" if estimated is not None else "unknown",
                     "note": "observed cost is the endpoint's own figure; estimated is a price-table estimate; unknown is not zero; reservation estimates are separate"},
            "reset_unknown": [{"request_id": u["key"][1], "fields": u["reset_unknown"]} for u in units if u["reset_unknown"]]}


def aggregate_usage(observations: Any) -> dict[str, Any]:
    """Aggregate observations without double counting.
      * exact redelivery (same observation_id + content, or the same per-request receipt under a new delivery id) counts once; a different payload under the same identity raises UsageConflict
      * a retry is a different request_id and counts separately
      * cumulative observations of one (invocation, request, scope) are reduced in ARRIVAL order to the latest value (replace, not sum); a regression without a declared epoch makes
        that field unknown (reset vs error is not knowable), a declared new epoch adds the finished epoch
      * a non-request scope's included_request_ids are covered by that total and are not added again (transitive); cyclic coverage raises, overlapping coverage becomes unknown
      * units whose profile is not added_to_gateway (native harness totals) are reported under ``native`` and never added to the gateway/authoritative total
    Totals are exact only when every counted unit reported the field; ``known`` is always the reported lower bound."""
    seen: dict[str, dict[str, Any]] = {}
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    duplicates: list[str] = []
    aliases: dict[tuple[str, str, str], list[str]] = {}
    for o in observations:
        _check(o)
        key = (o["invocation_id"], o["request_id"], o["scope"])
        prev = seen.get(o["observation_id"])
        if prev is not None:
            if (prev["key"], prev["content_sha256"]) != (key, o["content_sha256"]):
                raise UsageConflict(f"observation_id {o['observation_id']!r} was reused for different content")
            duplicates.append(o["observation_id"])
            continue
        seen[o["observation_id"]] = {"key": key, "content_sha256": o["content_sha256"]}
        grp = groups.setdefault(key, [])
        if grp:
            if grp[0]["mode"] != o["mode"]:
                raise UsageConflict(f"conflicting usage for request {key[1]!r} of invocation {key[0]!r}")
            if any(g["content_sha256"] == o["content_sha256"] for g in grp):
                # the same receipt (identical raw + profile + identity) under another delivery id: counted once BEFORE any cumulative reduction.
                # ponytail: a genuine counter reset that repeats an earlier raw payload exactly (no declared epoch) is indistinguishable from redelivery
                duplicates.append(o["observation_id"])
                aliases.setdefault(key, []).append(o["observation_id"])
                continue
            if o["mode"] == "per_request":
                raise UsageConflict(f"conflicting usage for request {key[1]!r} of invocation {key[0]!r}")
            if grp[0]["profile"] != o["profile"]:   # a series is one endpoint's counter: name alone is not identity
                raise UsageConflict(f"cumulative series for request {key[1]!r} mixes endpoint profiles/semantics/authority")
        grp.append(o)
    units = [_unit(k, g) for k, g in groups.items()]
    for u in units:
        u["observation_ids"] += aliases.get(u["key"], [])
    def cover(side: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
        """Parent/child coverage inside ONE authority group; a native total never covers a gateway total or the reverse."""
        by_req = {(u["key"][0], u["key"][1]): u for u in side}

        def closure(u: dict[str, Any], path: tuple[Any, ...]) -> set[str]:
            out = set(u["includes"])
            for r in list(out):
                child = by_req.get((u["key"][0], r))
                if child is not None and child is not u:
                    if id(child) in path:
                        raise UsageConflict(f"cyclic usage coverage through request {r!r}")
                    out |= closure(child, path + (id(u),))
            return out

        eff = {id(u): closure(u, ()) for u in side}
        cov: dict[int, dict[str, Any]] = {}
        for u in side:
            for v in side:
                if v is not u and v["key"][0] == u["key"][0] and v["key"][1] in eff[id(u)]:
                    cov[id(v)] = u
        alive = [u for u in side if id(u) not in cov]
        for i, a in enumerate(alive):   # two surviving totals both claiming the same included request: whichever is right is not knowable
            for b in alive[i + 1:]:
                if a["key"][0] == b["key"][0] and eff[id(a)] & eff[id(b)]:
                    a["overlap"] = b["overlap"] = True
        return alive, cov

    gateway, g_cov = cover([u for u in units if u["added_to_gateway"]])
    native, n_cov = cover([u for u in units if not u["added_to_gateway"]])
    covered = {**g_cov, **n_cov}
    live = gateway + native
    ident = lambda u: {"invocation_id": u["key"][0], "request_id": u["key"][1], "scope": u["key"][2], "observation_ids": u["observation_ids"], "profile": u["profile"]}  # noqa: E731
    requests = {(u["key"][0], u["key"][1]): u["added_to_gateway"] for u in units}
    cross = [{**ident(u), "included_request_id": r, "note": "ignored: a total only covers requests of its own authority group (gateway vs native)"}
             for u in units for r in sorted(u["includes"]) if requests.get((u["key"][0], r), u["added_to_gateway"]) != u["added_to_gateway"]]
    out = {"schema": AGGREGATE_SCHEMA, **_reduce(gateway), "counted": [ident(u) for u in gateway], "duplicates": duplicates,
           "covered": [{**ident(v), "covered_by": covered[id(v)]["key"][1]} for v in units if id(v) in covered],
           "overlap_unknown": [ident(u) for u in live if u["overlap"]]}
    if cross:
        out["cross_authority_includes"] = cross
    if native:
        out["native"] = {**_reduce(native), "added_to_gateway": False, "counted": [ident(u) for u in native],
                         "note": "native harness totals are reported beside the authoritative gateway total and never added to it"}
    return out
