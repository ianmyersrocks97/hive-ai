"""Light and deep sleep: the memory part of the existing sleep cycle (hive.maintenance.run_cycle calls `run`, nothing else schedules it).

Light: merge identical scratch notes, drop expired ones, write one bounded work order per recurring failure.
Deep:  fold recorded failures into the delta memory (learning_memory), one transaction per failure.

No model, GPU, network, new table or second store. Every step commits on its own and re-reads what is left, so a crash or a yield
resumes where it stopped. Only scratch (unverified AND expiring) is ever removed: failure history and operator feedback are also stored
unverified, but have no expiry. Synthetic evidence is refused here. No file outside the store is opened."""
from __future__ import annotations

import json
import time

from .learning_memory import DeltaMemory, MemoryDeltaError, put_episode
from .memory_store import AUDIT_PREFIX, MEMORY_INDEX_PREFIX, TTL_PREFIX, MemoryStore
from .operator_runtime import _sha, _txn
from .storage import open_store

ORDER, DONE, LAST = "sleep/order/", "sleep/deep/", "sleep/last"
RECURRING = 2             # a failure seen this often earns a work order
MAX_ORDER_TOKENS = 4096   # what a later teacher may be given for one order
MAX_EVIDENCE = 8
RECORDED = {("supervisor", "failure_history"), ("operator", "operator_feedback")}   # a failed check, or the owner saying it was wrong


def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _rows(s, prefix):   # range scan, not LIKE: '_' in a key is a LIKE wildcard
    return s.db.execute("SELECT key, value FROM kv WHERE key >= ? AND key < ? ORDER BY key", (prefix, prefix[:-1] + chr(ord(prefix[-1]) + 1))).fetchall()


def _dedupe(s, waiting):
    """Identical scratch notes (same source, value and metadata) -> keep the one that lives longest. None = yielded."""
    mem, groups = MemoryStore(s), {}
    for row in _rows(s, TTL_PREFIX):
        ttl = json.loads(row["value"])
        entry = mem.get(ttl["key"])
        if entry is None or entry["verified"] or entry["digest"] != ttl["digest"] or entry["metadata"].get("protected"):
            continue
        same = _sha(_canon([entry["source"], entry["value"], entry["metadata"]]))
        groups.setdefault(same, []).append((ttl["expiry"], ttl["key"], entry["digest"]))
    merged = 0
    for notes in groups.values():
        keep = max(notes)
        for expiry, key, digest in notes:
            if key == keep[1]:
                continue
            if waiting():
                return None
            with _txn(s):   # re-read under the write lock: a note replaced or verified meanwhile stays, and so does the copy of one that went
                now, kept = s.get(MEMORY_INDEX_PREFIX + key), s.get(MEMORY_INDEX_PREFIX + keep[1])
                if not now or now["digest"] != digest or now["verified"] or not kept or kept["digest"] != keep[2]:
                    continue
                s.db.execute("DELETE FROM kv WHERE key IN (?, ?)", (MEMORY_INDEX_PREFIX + key, TTL_PREFIX + key))
                s.set(f"{AUDIT_PREFIX}{key}:dedupe:{time.time()}", {"op": "dedupe", "key": key, "digest": digest, "kept": keep[1]})
            merged += 1
    return merged


def _orders(s, ranking):
    """One work order per recurring failure, rewritten only when it happened again. Nothing here runs one."""
    new = 0
    for r in ranking:
        if r["frequency"] < RECURRING:
            continue
        key = ORDER + _sha(r["signature"])[:16]
        order = {"objective": f"Stop this failure from recurring: {r['signature']}"[:400], "capability": r["capability"], "frequency": r["frequency"],
                 "constraints": ["propose only", "no paid calls", "independent check before use"], "evidence": r["episode_ids"][-MAX_EVIDENCE:],
                 "max_tokens": MAX_ORDER_TOKENS, "state": "PROPOSED"}
        if (s.get(key) or {}).get("frequency") != r["frequency"]:
            s.set(key, order)
            new += 1
    return new


def light_sleep(s, ranking, waiting, now=None):
    merged = _dedupe(s, waiting)
    if merged is None or waiting():
        return {"yielded": True}
    mem = MemoryStore(s)
    expired = mem.sweep_expired(now)
    if s.db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_entries'").fetchone():   # signed memory was used in this store
        expired += mem.purge_expired(now)["purged"]
    return {"merged": merged, "expired": expired, "orders": _orders(s, ranking)}


def _problem(entry):
    """Why this record may not become memory, or None. Rules only: no model judges it."""
    v = entry["value"] if isinstance(entry["value"], dict) else {}
    step = v.get("failed_step") if isinstance(v.get("failed_step"), dict) else {}
    if entry["metadata"].get("synthetic"):
        return "synthetic"
    if (entry["source"], entry["metadata"].get("kind")) not in RECORDED or v.get("outcome") != "FAILED":
        return "not a recorded failure"
    if not all(isinstance(x, str) and x for x in (v.get("job_id"), step.get("signature"), step.get("failure_class"))):
        return "malformed"
    return None


def deep_sleep(s, waiting):
    mem, delta, out = MemoryStore(s), DeltaMemory(s), {"learned": 0, "seen": 0, "refused": 0}
    for row in _rows(s, MEMORY_INDEX_PREFIX + "episode:"):
        idx = json.loads(row["value"])
        if idx["verified"] or s.get(DONE + idx["digest"]):   # a verified episode is a success; entries from before Build Path have no kind here
            continue
        if waiting():
            return {**out, "yielded": True}
        entry = mem.get(idx["key"])
        why = _problem(entry) if entry else "unreadable"
        if why is None:
            v, step = entry["value"], entry["value"]["failed_step"]
            sig = step["signature"]
            try:
                ref = put_episode(s, episode_id=v["job_id"], date=time.strftime("%Y-%m-%d", time.gmtime(entry["timestamp"])), text=sig,
                                  claims=[{"key": "failure/" + _sha(sig)[:16], "value": step.get("capability") or step["failure_class"], "statement": sig[:2000]}])
                out["learned"] += delta.consolidate("deep-sleep", [ref])["applied"]   # re-diffs committed memory, so a repeat after a crash adds nothing
            except MemoryDeltaError as e:
                why = f"refused by memory: {e}"[:200]
        out["refused" if why else "seen"] += 1
        s.set(DONE + idx["digest"], {"key": idx["key"], "refused": why})
    return out


def run(store_root, ranking, waiting, now=None):
    s = open_store(store_root)
    try:
        out = {"light": light_sleep(s, ranking, waiting, now)}
        if not out["light"].get("yielded"):
            out["deep"] = deep_sleep(s, waiting)
        s.set(LAST, {"at": time.time(), **out})
        return out
    finally:
        s.close()
