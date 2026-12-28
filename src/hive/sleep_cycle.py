"""Light and deep sleep, guardrail drafts and the morning briefing. Each is one idle job (configs/idle_jobs.json); hive.idle_jobs decides when.

Light: merge identical scratch notes, drop expired ones, write one bounded work order per recurring failure.
Deep:  fold recorded failures into the delta memory (learning_memory), one transaction per failure.
Rules, briefing: only write drafts to the staging folder. Nothing reads them back or puts them in force.

No model, GPU, network, new table or second store. Every step commits on its own and re-reads what is left, so a crash or a yield
resumes where it stopped. Only scratch (unverified AND expiring) is ever removed: failure history and operator feedback are also stored
unverified, but have no expiry. Synthetic evidence is refused here. No other file is opened."""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

from .learning_memory import DeltaMemory, MemoryDeltaError, put_episode
from .memory_store import AUDIT_PREFIX, MEMORY_INDEX_PREFIX, TTL_PREFIX, MemoryStore
from .operator_runtime import _sha, _txn
from .storage import open_store

ORDER, DONE, LAST = "sleep/order/", "sleep/deep/", "sleep/last/"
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


def _staging(s):
    from . import idle_jobs as IJ
    root = IJ.load()["staging_root"]
    out = Path(root) if root else s.root / "staging"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _plain(text):   # a failure message is data: it cannot add markup or a line of its own
    return " ".join(re.sub(r"[`*#<>\[\]|]", " ", str(text)).split())[:300]


def rules(s, waiting):
    """One guardrail draft per remembered failure, appended once. What the owner ticks, edits or deletes is never rewritten."""
    path, new = _staging(s) / "Pending_Guardrails.md", 0
    if not path.exists():
        path.write_text("# Pending guardrails\n\nDrafts from recorded failures. Nothing here is in force.\n", encoding="utf-8")
    for r in DeltaMemory(s).records(status="active"):
        done = "sleep/rule/" + r["fact_id"]
        if not r["key"].startswith("failure/") or s.get(done):
            continue
        if waiting():
            return {"drafted": new, "yielded": True}
        if r["fact_id"] not in path.read_text(encoding="utf-8"):   # else: written, then killed before it was marked
            what = _plain(r["value"])
            with path.open("a", encoding="utf-8") as f:
                f.write(f"\n- [ ] **{what}** ({r['fact_id']}, {r['valid_from']})\n"
                        f"  - Seen: {_plain(r['statement'])}\n"
                        f"  - Draft rule: do not report {what} as finished until its independent check passes.\n"
                        f"  - Test to add: repeat the recorded job and expect this failure not to return.\n")
        s.set(done, True)
        new += 1
    return {"drafted": new}


def briefing(s, now=None):
    from . import idle_jobs as IJ
    now = time.time() if now is None else now
    lines, held = [], []
    for row in _rows(s, IJ.STATE):
        st, name = json.loads(row["value"]), row["key"][len(IJ.STATE):]
        runs = [r for r in st.get("runs", []) if now - r["at"] < 86400]
        if st.get("quarantined"):
            held.append(name)
        if runs:
            n = Counter(r["result"] for r in runs)
            lines.append(f"- {name}: {n['ok']} finished, {n['yielded']} made way for you, {n['failed'] + n['timeout']} failed, {sum(r['seconds'] for r in runs):.0f} s in all")
    orders = [json.loads(r["value"]) for r in _rows(s, ORDER)]
    out = _staging(s)
    drafts = out / "Pending_Guardrails.md"
    pending = drafts.read_text(encoding="utf-8").count("- [ ]") if drafts.exists() else 0
    text = "\n".join([f"# Morning briefing, {time.strftime('%d %B %Y', time.localtime(now))}", "", "## Last 24 hours", *(lines or ["- No idle job ran."]), "",
                      "## Waiting for you", f"- Guardrail drafts: {pending}", *[f"- Stopped after repeated failures: {h}" for h in held], "",
                      "## Open work orders", *([f"- {_plain(o['objective'])}" for o in orders] or ["- None"]), ""])
    tmp = out / "Morning_Briefing.md.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(out / "Morning_Briefing.md")
    return {"jobs": len(lines)}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m hive.sleep_cycle")
    ap.add_argument("what", choices=("light", "deep", "rules", "briefing"))
    ap.add_argument("--store", required=True)
    a = ap.parse_args(argv)
    if not (Path(a.store) / "hive.sqlite3").is_file():
        ap.error("no HIVE store there")
    s, never = open_store(a.store), lambda: False   # idle_jobs ends this process when it must yield
    try:
        if a.what == "light":
            from . import maintenance as MT, supervisor as SV
            out = light_sleep(s, MT.rank(s, s.get(SV.EPI, [])), never)
        else:
            out = {"deep": lambda: deep_sleep(s, never), "rules": lambda: rules(s, never), "briefing": lambda: briefing(s)}[a.what]()
        s.set(LAST + a.what, {"at": time.time(), **out})
        print(json.dumps(out))
    finally:
        s.close()


if __name__ == "__main__":
    main()
