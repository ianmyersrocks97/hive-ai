"""Disk-aware admission beside the GPU/RAM lease gate (resource_leases). Prompt 01 / master 3.4, 3.6, 8.4.

A disk reservation is the INCREMENTAL bytes an operation will still write (temp / build / output / dataset / checkpoint / export) onto one or more volumes. It is booked in the
SAME canonical accounting store as the model leases (kv `resources/disk/<rid>`, `resources/disk-ops/<op>`, `resources/disk-index`; fixture mode = the caller's own store, `df-`
ids), under the same BEGIN IMMEDIATE transaction, so concurrent processes cannot both spend the same headroom. There is no second queue or database.

Policy (defaults; nothing here deletes, moves or cleans user files):
  admit  <=>  need(volume) <= free(volume) - held(volume) - reserve(volume)
  free     measured now (shutil.disk_usage on the nearest existing ancestor of the demanded path); volumes are told apart by st_dev, not by drive letter.
  held     full unsettled demand. Observed logical growth is diagnostic, not proof of new allocated bytes (renames, sparse files, shared folders and unrelated writers can all
           falsify that inference). Keep the conservative hold until confirmed completion. No tree walk occurs under the accounting write lock.
  reserve  configs/local_profile.json `disk_reserve_mib` (512 MiB) per volume, left untouched for the desktop and the Store.
  ACTIVE   RESERVED (owner alive by pid + start token) or UNCERTAIN (owner dead, or released with outcome "unknown"). UNCERTAIN keeps holding its bytes: a dead process proves
           nothing about a child still writing. It ends only by an explicit confirm_released with authority + evidence.
  refuse   only the affected operation, with the exact volume/need/free/held/reserve numbers and a wake condition (free bytes needed). Nothing else waits.
  place    a NEW output may be redirected to an alternate root (env HIVE_DISK_ALT_ROOTS, os.pathsep-separated) when its default volume lacks headroom; a contract-fixed workdir,
           HIVE_SOURCE_ROOT, the Store and evidence paths are never moved."""
from __future__ import annotations

import json, os, shutil, time, uuid
from pathlib import Path

from . import operator_runtime as O
from . import resource_leases as RL
from .storage import _lease_alive, _start_token

MIB = 1 << 20
KINDS = ("temp", "build", "output", "dataset", "checkpoint", "export")
OUTCOMES = ("ok", "error", "timeout", "cancelled", "unknown")
IDX, REC, OPS = "resources/disk-index", "resources/disk/", "resources/disk-ops/"
ACTIVE = ("RESERVED", "UNCERTAIN")
PROFILE = Path(__file__).resolve().parents[2] / "configs" / "local_profile.json"
ENV_ALT = "HIVE_DISK_ALT_ROOTS"


class DiskRefused(RL.Refused):
    """Only this operation waits. Wake metadata rechecks current reservations and all demanded volumes."""
    def __init__(self, reason, wake=None): super().__init__(reason); self.wake = wake


# ---------------------------------------------------------------- measurement (module-level so tests can substitute a volume map)
def _existing(path):
    p = Path(os.path.abspath(str(path)))
    while not p.exists() and p.parent != p: p = p.parent
    return p


def volume_id(path): return os.stat(_existing(path)).st_dev
def free_bytes(path): return shutil.disk_usage(_existing(path)).free
def _label(path): return os.path.splitdrive(os.path.abspath(str(path)))[0] or "/"


def default_reserve():
    try: return int(json.loads(PROFILE.read_text(encoding="utf-8-sig"))["disk_reserve_mib"]) * MIB
    except (OSError, ValueError, KeyError, TypeError): return 512 * MIB


def alt_roots(): return [p for p in os.environ.get(ENV_ALT, "").split(os.pathsep) if p.strip()]


def tree_bytes(path):
    """Bounded complete logical-size observation; unreadable/oversized trees raise, never look empty.

    Junctions/symlinks are not attributed to the owner. This is not an allocation meter.
    """
    p = Path(path)
    if not p.exists(): return 0
    if p.is_symlink(): raise OSError("disk observation refuses linked paths")
    if p.is_file(): return p.stat().st_size
    total, count, stack, end = 0, 0, [str(p)], time.monotonic() + 0.25
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                count += 1
                if count > 10000 or time.monotonic() > end:
                    raise OSError("disk observation incomplete: bounded walk exceeded")
                st = e.stat(follow_symlinks=False)
                if e.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
                    raise OSError("disk observation includes a link or reparse point")
                if e.is_dir(follow_symlinks=False): stack.append(e.path)
                elif e.is_file(follow_symlinks=False): total += st.st_size
    return total


def _observe(path):
    try: return tree_bytes(path)
    except OSError: return None


def wake_ready(wake):
    if not wake: return False
    if "demands" not in wake:  # old records keep their conservative predicate
        return free_bytes(wake["path"]) >= wake["need_free_bytes"]
    s, owned, _ = _open(wake["store_root"], wake["fixture"])
    try:
        prior = s.get(REC + s.get(OPS + wake["op_key"], ""))
        if prior and _state(prior, time.time()) in ACTIVE: return False
        _admission(s, wake["demands"], wake["reserve_bytes"], time.time())
        return True
    except (DiskRefused, OSError): return False
    finally: RL._release(s, owned)


# ---------------------------------------------------------------- records
def _me(): return os.getpid(), _start_token(os.getpid())
def _dead(l, now): return l.get("pid") is not None and not _lease_alive(l["pid"], l.get("token"), None, now, 0)
def _state(l, now): return "UNCERTAIN" if l["state"] == "RESERVED" and _dead(l, now) else l["state"]


def _remaining(l):
    """Unsettled demand. Filesystem growth alone cannot prove owner consumption."""
    want = {}
    for d in l["demands"]: want[d["path"]] = want.get(d["path"], 0) + d["bytes"]
    return want


def _held(s, now, exclude=()):
    out = {}
    for rid in s.get(IDX, []):
        l = s.get(REC + rid)
        if not l or rid in exclude or _state(l, now) not in ACTIVE: continue
        vol = {d["path"]: d["volume"] for d in l["demands"]}
        for p, n in _remaining(l).items():
            h = out.setdefault(vol[p], {"bytes": 0, "ops": []}); h["bytes"] += n
            if l["op_key"] not in h["ops"]: h["ops"].append(l["op_key"])
    return out


def _clean(demands):
    out = []
    for d in demands or []:
        if not isinstance(d, dict): raise ValueError("disk demand must be an object")
        path, n, kind = d.get("path"), d.get("bytes"), d.get("kind", "temp")
        observe = d.get("observe_growth", True)
        if not isinstance(path, (str, os.PathLike)) or not str(path).strip() or not os.path.isabs(path) or type(n) is not int or n < 0 or kind not in KINDS or type(observe) is not bool:
            raise ValueError(f"disk demand needs a path, a non-negative integer byte count and a kind in {KINDS}: {d!r}")
        out.append({"path": os.path.normcase(os.path.realpath(path)), "bytes": n, "kind": kind, "observe_growth": observe})
    if not out: raise ValueError("a disk reservation needs at least one demand")
    return sorted(out, key=lambda d: (d["path"], d["kind"], d["bytes"], d["observe_growth"]))


def _overlap(a, b):
    try: return os.path.commonpath((a, b)) in (a, b)
    except ValueError: return False


def _admission(s, demands, floor, now):
    need = {}
    for d in demands:
        v = need.setdefault(volume_id(d["path"]), {"path": d["path"], "need": 0, "kinds": []})
        v["need"] += d["bytes"]; v["kinds"].append(d["kind"])
    for rid in s.get(IDX, []):
        prior = s.get(REC + rid)
        if not prior or _state(prior, now) not in ACTIVE: continue
        for d in demands:
            for old in prior["demands"]:
                if d.get("observe_growth", True) and old.get("observe_growth", True) and _overlap(d["path"], old["path"]):
                    raise DiskRefused(f"disk path overlaps active reservation {rid} ({prior['op_key']}): {d['path']} / {old['path']}")
    held, admission = _held(s, now), {}
    for vid, v in need.items():
        free, h = free_bytes(v["path"]), held.get(vid, {"bytes": 0, "ops": []})
        avail = free - h["bytes"] - floor
        admission[str(vid)] = {"label": _label(v["path"]), "need": v["need"], "free": free, "held": h["bytes"], "held_by": h["ops"], "reserve": floor, "available": avail}
        if v["need"] > avail:
            wake = {"volume": _label(v["path"]), "volume_id": vid, "path": v["path"], "need_free_bytes": v["need"] + h["bytes"] + floor, "free_bytes": free}
            raise DiskRefused(f"disk admission refused on volume {wake['volume']} ({v['path']}): need {v['need']} bytes ({'/'.join(sorted(set(v['kinds'])))}), free {free}, "
                              f"held by {len(h['ops'])} other reservation(s) {h['bytes']} {h['ops']}, reserve {floor}, available {avail}, shortfall {v['need'] - avail}; "
                              "wake when current free space and unsettled reservations permit every demanded volume", wake)
    return admission


def _open(store_root, fixture):
    s, owned, k = RL._anchor(store_root, fixture)
    try: (s.get(k.AMEND) or RL._create(s, k, RL._fx_cfg())) if k.fx else RL._validate(s, k)
    except BaseException:
        RL._release(s, owned); raise
    return s, owned, k


# ---------------------------------------------------------------- reserve / release
def reserve(store_root, op_key, demands, now=None, fixture=None, reserve_bytes=None):
    """Atomically admit `demands` [{path, bytes, kind}] for operation `op_key` -> reservation dict. Idempotent per op key for the same live owner (reused=True). The same operation
    with changed demands, a different live owner or any uncertain/dead owner refuses. Confirm native writers stopped before releasing an uncertain hold."""
    if not isinstance(op_key, str) or not op_key.strip(): raise ValueError("disk operation key must be a non-empty string")
    demands = _clean(demands)
    floor = default_reserve() if reserve_bytes is None else reserve_bytes
    if type(floor) is not int or floor < 0: raise ValueError("disk reserve floor must be a non-negative integer")
    base = {d["path"]: _observe(d["path"]) if d["observe_growth"] else None for d in demands}
    s, owned, k = _open(store_root, fixture)
    try:
        wake = {"demands": demands, "op_key": op_key, "reserve_bytes": floor, "store_root": str(s.root.resolve()), "fixture": k.fx}
        with O._txn(s):
            now = time.time() if now is None else now
            prior_rid = s.get(OPS + op_key)
            prior = s.get(REC + prior_rid) if prior_rid else None
            if prior and prior["state"] in ACTIVE:
                if _state(prior, now) == "UNCERTAIN":
                    raise DiskRefused(f"operation {op_key} holds uncertain disk reservation {prior_rid}: confirm_released with authority and evidence before it resumes", wake)
                if (prior["pid"], prior["token"]) != _me():
                    raise DiskRefused(f"operation {op_key} already holds live disk reservation {prior_rid} owned by pid {prior['pid']}", wake)
                if _clean(prior["demands"]) != demands or prior["reserve_bytes"] != floor:
                    raise DiskRefused(f"operation {op_key} demand changed; settle its existing reservation before readmission", wake)
                return dict(prior, reused=True)
            try: admission = _admission(s, demands, floor, now)
            except DiskRefused as e:
                e.wake = dict(wake, **(e.wake or {})); raise
            pid, token = _me()
            l = {"rid": ("df-" if k.fx else "dk-") + uuid.uuid4().hex[:12], "op_key": op_key, "state": "RESERVED", "reserved_at": now, "pid": pid, "token": token, "fixture": k.fx,
                 "reserve_bytes": floor, "admission": admission,
                 "demands": [dict(d, baseline=base[d["path"]], volume=volume_id(d["path"])) for d in demands], "supersedes": None}
            s.set(REC + l["rid"], l); s.set(OPS + op_key, l["rid"]); s.set(IDX, s.get(IDX, []) + [l["rid"]])
            return l
    finally: RL._release(s, owned)


def reserve_placed(store_root, op_key, make_demands, bases, **kw):
    """Try each candidate base in order (make_demands(base) -> demands); -> (reservation, base). All refused: the FIRST refusal (the default placement's) is raised."""
    first = None
    for base in bases:
        try: return reserve(store_root, op_key, make_demands(base), **kw), base
        except DiskRefused as e:
            if first is None: first = e
    raise first


def release(store_root, rid, outcome="ok", now=None):
    """The OWNER ends its reservation. ok/error/timeout/cancelled release it (bytes it wrote are already out of free space); unknown keeps it held (UNCERTAIN) until confirm_released.
    Idempotent. A reservation owned by another process is refused."""
    if outcome not in OUTCOMES: raise ValueError(f"outcome must be one of {OUTCOMES}")
    s, owned, k = _open(store_root, str(rid).startswith("df-"))
    try:
        before = s.get(REC + rid)
        growth = {}
        for d in (before or {}).get("demands", []):
            observed = _observe(d["path"]) if d.get("observe_growth", True) else None
            growth[d["path"]] = None if observed is None or d.get("baseline") is None else max(0, observed - d["baseline"])
        with O._txn(s):
            now = time.time() if now is None else now
            l = s.get(REC + rid)
            if not l: raise KeyError(f"no such disk reservation {rid!r}")
            if l["state"] == "RELEASED": return l
            if (l["pid"], l["token"]) != _me(): raise RL.Refused(f"disk reservation {rid} is owned by pid {l['pid']}: only its owner releases it; a dead owner needs confirm_released")
            l["observed_growth"] = growth
            l.update(outcome=outcome, released_at=now, state="UNCERTAIN" if outcome == "unknown" else "RELEASED")
            if outcome == "unknown": l["uncertain"] = "owner reported outcome unknown: a child may still be writing"
            s.set(REC + rid, l)
            return l
    finally: RL._release(s, owned)


def transfer_owner(store_root, rid, *, expected_owner, new_owner, operation_id, evidence_ref, now=None):
    """Hand a live hold to the persistent Body that now writes it (P02). Demands, volumes and the full charge are untouched.
    Requires the committed Body invocation for `operation_id` in this accounting store, naming this reservation, and a
    positively observed new owner (pid alive with the recorded start token). The previous owner may be the live submitting
    Mind or that same Mind already dead (its hold is then UNCERTAIN): either way the writer identity is now known."""
    from .storage import _start_token as tok
    s, owned, k = _open(store_root, str(rid).startswith("df-"))
    try:
        with O._txn(s):
            now = time.time() if now is None else now
            l = s.get(REC + rid)
            if not l: raise KeyError(f"no such disk reservation {rid!r}")
            if l["state"] != "RESERVED": raise RL.Refused(f"disk reservation {rid} is {l['state']}: only an unsettled RESERVED hold transfers")
            if (l["pid"], l["token"]) != (expected_owner.get("pid"), expected_owner.get("token")):
                raise RL.Refused(f"disk reservation {rid} is owned by pid {l['pid']}, not the expected owner")
            from .body_jobs import latest
            inv = latest(s, operation_id)
            if not inv or inv.get("disk_rid") != rid or inv.get("state") != "RUNNING" or not inv.get("runner"):
                raise RL.Refused(f"no committed running Body operation {operation_id} names disk reservation {rid}")
            runner = inv["runner"]
            if (runner.get("pid"), runner.get("token")) != (new_owner.get("pid"), new_owner.get("token")) or tok(new_owner["pid"]) != new_owner["token"]:
                raise RL.Refused("new owner is not the positively observed registered Body runner")
            l.setdefault("owner_history", []).append({"pid": l["pid"], "token": l["token"], "until": now, "to": dict(new_owner),
                                                      "operation_id": operation_id, "evidence_ref": evidence_ref})
            l.update(pid=new_owner["pid"], token=new_owner["token"], state="RESERVED", body_operation_id=operation_id)
            s.set(REC + rid, l)
            return l
    finally: RL._release(s, owned)


def held_by_me(store_root, rid):
    """True only while this process is the recorded live owner of an unsettled hold (finally blocks use this so a
    reasoning owner never releases a reservation the persistent Body now owns)."""
    s, owned, k = _open(store_root, str(rid).startswith("df-"))
    try:
        l = s.get(REC + rid)
        return bool(l) and l["state"] == "RESERVED" and (l["pid"], l["token"]) == _me()
    finally: RL._release(s, owned)


def confirm_released(store_root, rid, authority, evidence, now=None):
    """Explicit operator release of an UNCERTAIN reservation (owner dead or outcome unknown). Authority and evidence are recorded; a live RESERVED one is refused."""
    if not authority or not evidence: raise ValueError("confirmed release needs authority and evidence (the writer is verified stopped)")
    s, owned, k = _open(store_root, str(rid).startswith("df-"))
    try:
        with O._txn(s):
            now = time.time() if now is None else now
            l = s.get(REC + rid)
            if not l: raise KeyError(f"no such disk reservation {rid!r}")
            if l["state"] == "RELEASED": return l
            if _state(l, now) != "UNCERTAIN": raise RL.Refused(f"disk reservation {rid} is live (owner pid {l['pid']}): release it from its owner")
            l.update(state="RELEASED", released_at=now, outcome="confirmed", confirmation={"authority": authority, "evidence": evidence, "at": O._now()})
            s.set(REC + rid, l)
            return l
    finally: RL._release(s, owned)


# ---------------------------------------------------------------- reporting
def summary(s, k, now=None):
    """Read-only view for resource_leases.status: per-volume free/held/reserve/available and every active reservation (effective state)."""
    now = time.time() if now is None else now
    floor, held, vols, rows = default_reserve(), _held(s, now), {}, []
    for rid in s.get(IDX, []):
        l = s.get(REC + rid)
        if not l or _state(l, now) not in ACTIVE: continue
        rem = _remaining(l)
        rows.append({"rid": rid, "op_key": l["op_key"], "state": _state(l, now), "pid": l["pid"], "reserved": sum(d["bytes"] for d in l["demands"]), "remaining": sum(rem.values()),
                     "paths": sorted(rem)})
        for d in l["demands"]:
            try: vols.setdefault(d["volume"], d["path"])
            except TypeError: pass
    out = {}
    for vid, path in vols.items():
        try: free = free_bytes(path)
        except OSError: continue
        h = held.get(vid, {"bytes": 0, "ops": []})
        out[str(vid)] = {"label": _label(path), "path": path, "free": free, "held": h["bytes"], "reserve": floor, "available": free - h["bytes"] - floor}
    return {"reserve_bytes": floor, "active": rows, "volumes": out, "growth_policy": "full demand held until settlement; observed logical growth is diagnostic only"}
