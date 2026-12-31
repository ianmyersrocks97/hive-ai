"""Light and deep sleep, guardrail drafts and the morning briefing. Each is one idle job (configs/idle_jobs.json); hive.idle_jobs decides when.

Light: merge identical scratch notes, drop expired ones, write one bounded work order per recurring failure.
Deep:  fold recorded failures into the delta memory (learning_memory), one transaction per failure.
Rules, briefing: only write drafts to the staging folder. Nothing reads them back or puts them in force.

No model, GPU, network, new table or second store. Every step commits on its own and re-reads what is left, so a crash or a yield
resumes where it stopped. Only scratch (unverified AND expiring) is ever removed: failure history and operator feedback are also stored
unverified, but have no expiry. Synthetic evidence is refused here. No other file is opened."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from .learning_memory import DeltaMemory, MemoryDeltaError, put_episode
from .memory_store import AUDIT_PREFIX, MEMORY_INDEX_PREFIX, TTL_PREFIX, MemoryStore
from .operator_runtime import _sha, _txn
from .storage import open_store

ORDER, DONE, LAST, DRAFT, MIRRORED = "sleep/order/", "sleep/deep/", "sleep/last/", "idle/draft/", "sleep/mirrored/"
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
    if s.root.name.startswith("hive-cycle-"):
        # Disposable hive_cycle Stores stay strictly pinned to their own private staging folder
        # regardless of any concurrent manifest edit.
        out = s.root / "staging"
    else:
        from . import idle_jobs as IJ
        root = IJ.load()["staging_root"]
        out = Path(root) if root else s.root / "staging"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _plain(text):   # a failure message is data: it cannot add markup or a line of its own
    return " ".join(re.sub(r"[`*#<>\[\]|]", " ", str(text)).split())[:300]


_MIRROR_LOCK = threading.Lock()


def _has_reparse_or_link(path: Path) -> bool:
    cur = path
    while True:
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            st = None
        except OSError:
            return True  # fail closed on PermissionError or unreadable ancestor
        if st is not None and (cur.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & 0x400)):
            return True
        if cur.parent == cur:
            return False
        cur = cur.parent


@contextlib.contextmanager
def _cross_process_lock(directory: Path):
    """Cross-process file lock serializing concurrent idle-job subprocesses writing to Obsidian staging."""
    lock_path = directory / ".hive-mirror.lock"
    if _has_reparse_or_link(lock_path):
        raise PermissionError("Refusing symlink/reparse-point mirror lock file")
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def _dest_sig(dest: Path) -> tuple[int, int, int, int] | None:
    try:
        st = os.lstat(dest)
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return None


def _publish_checked(
    target_dir: Path,
    dir_stat_before: os.stat_result,
    dest: Path,
    sig_before: tuple[int, int, int, int] | None,
    text: str,
) -> bool:
    """Prepare and fsync temp file FIRST, then revalidate dir/dest identity immediately before publish.

    For initially absent destinations (`sig_before is None`), publish via exclusive creation so a
    concurrent owner save can never be overwritten.
    """
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(target_dir))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        dir_stat_after = os.stat(target_dir)
        if (dir_stat_after.st_dev, dir_stat_after.st_ino) != (dir_stat_before.st_dev, dir_stat_before.st_ino):
            return False
        if _has_reparse_or_link(dest):
            return False
        sig_after = _dest_sig(dest)
        if sig_before is None:
            if sig_after is not None:
                return False
            try:
                os.link(tmp, dest)
                return True
            except FileExistsError:
                return False
            except OSError as exc:
                if exc.errno not in (getattr(os, "EXDEV", 18), getattr(os, "EPERM", 1), getattr(os, "ENOTSUP", 95), 95, 134, 1, 18):
                    raise
                # Fallback exclusive creation when hard links are unsupported by the filesystem.
                try:
                    excl_fd = os.open(str(dest), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    return False
                with os.fdopen(excl_fd, "w", encoding="utf-8") as out_f:
                    out_f.write(text)
                    out_f.flush()
                    os.fsync(out_f.fileno())
                return True
        if sig_after != sig_before:
            return False
        os.replace(tmp, dest)
        tmp = None
        return True
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def replace_file(path, text):
    p = Path(path)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _merge_guardrail_markdown(s, existing: str, incoming: str) -> tuple[str, list[str]]:
    """Append only never-before-mirrored draft blocks so owner ticks (- [x]) and deletions survive.

    Also backfills MIRRORED markers for recognized draft IDs already present in `existing` so
    upgrades or post-crash retries never resurrect a draft the owner subsequently deletes.
    """
    blocks = incoming.split("\n- [ ] ")
    if len(blocks) <= 1:
        return (existing if existing.strip() else incoming), []
    out = existing if existing.strip() else blocks[0]
    newly_mirrored: list[str] = []
    for blk in blocks[1:]:
        m = re.search(r"\(([A-Za-z0-9._:-]+),\s*\d{4}-\d{2}-\d{2}\)", blk)
        draft_id = m.group(1) if m else None
        if draft_id:
            already_marked = bool(s.get(MIRRORED + draft_id))
            present_in_dest = f"({draft_id}," in out
            if present_in_dest and not already_marked:
                newly_mirrored.append(draft_id)
            if already_marked or present_in_dest:
                continue
            newly_mirrored.append(draft_id)
        if not out.endswith("\n"):
            out += "\n"
        out += f"\n- [ ] {blk}"
    return out, newly_mirrored


def mirror_staging(s, dest_dir=None):
    """Explicitly mirror verified staging markdown into an owner-configured local Obsidian folder.

    - Never runs for disposable `hive-cycle-*` temporary Stores.
    - Requires `DeltaMemory(s).verify()["ok"]`.
    - Refuses UNC paths and symlink/reparse-point ancestors (failing closed on `lstat` errors).
    - Uses a cross-process file lock + exclusive unique temp files (`mkstemp` + `fsync` + `replace`).
    - Preserves owner `- [x]` ticks AND owner deletions in `Pending_Guardrails.md` by tracking
      already-mirrored `draft_id`s in the Store, and writes the generated morning briefing to
      `HIVE_Morning_Briefing.md` so hand-edited owner notes are never overwritten.
    """
    raw = str(dest_dir).strip() if dest_dir is not None else os.environ.get("HIVE_OBSIDIAN_STAGING", "").strip()
    if not raw:
        return []
    if s.root.name.startswith("hive-cycle-"):
        return []
    if not DeltaMemory(s).verify()["ok"]:
        return []
    target_dir = Path(raw)
    if str(target_dir).startswith(("\\\\", "//")) or _has_reparse_or_link(target_dir):
        return []
    written = []
    with _MIRROR_LOCK:
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            if _has_reparse_or_link(target_dir):
                return []
            dir_stat_before = os.stat(target_dir)
            with _cross_process_lock(target_dir):
                src_dir = _staging(s)
                for src_name, dest_name in (
                    ("Pending_Guardrails.md", "Pending_Guardrails.md"),
                    ("Morning_Briefing.md", "HIVE_Morning_Briefing.md"),
                ):
                    src = src_dir / src_name
                    if not src.is_file() or src.is_symlink():
                        continue
                    dest = target_dir / dest_name
                    if _has_reparse_or_link(dest):
                        continue
                    sig_before = _dest_sig(dest)
                    incoming = src.read_text(encoding="utf-8")
                    newly_mirrored: list[str] = []
                    if src_name == "Pending_Guardrails.md":
                        existing = dest.read_text(encoding="utf-8") if sig_before is not None else ""
                        incoming, newly_mirrored = _merge_guardrail_markdown(s, existing, incoming)
                    if not _publish_checked(target_dir, dir_stat_before, dest, sig_before, incoming):
                        continue  # concurrent owner create, delete, replace, edit, or dir swap detected
                    for did in newly_mirrored:
                        s.set(MIRRORED + did, {"at": time.time(), "file": dest_name})
                    written.append(str(dest))
        except (OSError, PermissionError):
            return written
    return written


def draft(s, job_id, file, draft_id, what, lines, now=None):
    """Append one draft for the owner, once. What the owner ticks, edits or deletes is never rewritten. -> True when it is new."""
    if s.get(DRAFT + draft_id):
        return False
    path, now = _staging(s) / file, time.time() if now is None else now
    old = path.read_text(encoding="utf-8") if path.exists() else f"# {path.stem.replace('_', ' ')}\n\nDrafts for you to tick or delete. Nothing here is in force.\n"
    if f"({draft_id}," not in old:   # else: written, then killed before it was marked
        body = "".join(f"  - {_plain(x)}\n" for x in lines)
        replace_file(path, f"{old}\n- [ ] **{_plain(what)}** ({draft_id}, {time.strftime('%Y-%m-%d', time.localtime(now))})\n{body}")
    s.set(DRAFT + draft_id, {"job": job_id, "file": file, "at": now})
    return True


def rules(s, waiting):
    """One guardrail draft per remembered failure."""
    new = 0
    for r in DeltaMemory(s).records(status="active"):
        if not r["key"].startswith("failure/"):
            continue
        if waiting():
            return {"drafted": new, "yielded": True}
        new += draft(s, "hive.self_improve.failure_to_rule", "Pending_Guardrails.md", r["fact_id"], r["value"], [
            f"Seen {r['valid_from']}: {r['statement']}", f"Draft rule: do not report {r['value']} as finished until its independent check passes.",
            "Test to add: repeat the recorded job and expect this failure not to return."])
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
            lines.append(f"- {name}: {n['ok']} finished, {n['yielded']} made way for you, {n['deferred']} could not start yet, {n['failed'] + n['timeout']} failed, {sum(r['seconds'] for r in runs):.0f} s in all")
    orders = [json.loads(r["value"]) for r in _rows(s, ORDER)]
    out = _staging(s)
    pending = [(p.stem.replace("_", " "), p.read_text(encoding="utf-8").count("- [ ]")) for p in sorted(out.glob("*.md"))]
    text = "\n".join([f"# Morning briefing, {time.strftime('%d %B %Y', time.localtime(now))}", "", "## Last 24 hours", *(lines or ["- No idle job ran."]), "",
                      "## Waiting for you", *([f"- {name}: {k}" for name, k in pending if k] or ["- No drafts"]), *[f"- Stopped after repeated failures: {h}" for h in held], "",
                      "## Open work orders", *([f"- {_plain(o['objective'])}" for o in orders] or ["- None"]), ""])
    replace_file(out / "Morning_Briefing.md", text)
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
        if a.what in ("rules", "briefing") and not out.get("yielded"):
            mirror_staging(s)
        print(json.dumps(out))
    finally:
        s.close()


if __name__ == "__main__":
    main()
