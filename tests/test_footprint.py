"""P2-1 footprint and P2-6 cache cap. Temp dirs only: the real drives are slow and nearly full."""
import os
import time

from hive import footprint as F
from hive.storage import Store


def _w(p, n, age=0):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    t = time.time() - age
    os.utime(p, (t, t))


def _cfg(tmp_path, **kw):
    cfg = {"reserve_pct": 0, "caps_gib": {}, "caps_bytes": {"CACHE": 1500},
           "tiers": {"MODELS": {"lms": str(tmp_path / "models" / "lms"), "hf": {"path": str(tmp_path / "models" / "hf"), "kind": "hf"}},
                     "CACHE": {"gradle": str(tmp_path / "cache" / "gradle"), "pnpm": str(tmp_path / "cache" / "pnpm")},
                     "HOT": {"ws": str(tmp_path / "hot")}},
           "projects": {"alpha": str(tmp_path / "hot" / "alpha")}}
    return cfg | kw


def test_footprint_exact_and_delta(tmp_path):
    _w(tmp_path / "models/lms/a.gguf", 1000)
    _w(tmp_path / "models/hf/blob", 300)          # kind hf, not an HF layout: falls back to the plain walk
    _w(tmp_path / "cache/gradle/x/y", 700)
    _w(tmp_path / "cache/pnpm/z", 900)
    _w(tmp_path / "hot/alpha/main.py", 50)
    cfg = _cfg(tmp_path)
    a = F.footprint(cfg)
    assert a["tiers"]["MODELS"]["bytes"] == 1300 and a["tiers"]["MODELS"]["folders"]["hf"]["bytes"] == 300
    assert a["tiers"]["CACHE"]["bytes"] == 1600 and a["tiers"]["CACHE"]["over_cap"] and any("tier CACHE over" in f for f in a["flags"])
    assert a["tiers"]["HOT"]["bytes"] == 50 and a["projects"] == {"alpha": 50}
    assert a["tiers"]["COLD"]["bytes"] == 0 and a["tiers"]["SLACK"]["bytes"] == 0
    # delta after add + remove is exact (free-space noise on the drive is ignored)
    _w(tmp_path / "cache/pnpm/new", 250)
    (tmp_path / "cache/gradle/x/y").unlink()
    d = F.delta(a, F.footprint(cfg))
    d = {k: v for k, v in d.items() if not k.startswith("drive/")}
    assert d == {"tier/CACHE": {"before": 1600, "after": 1150, "delta": -450},
                 "tier/CACHE/gradle": {"before": 700, "after": 0, "delta": -700},
                 "tier/CACHE/pnpm": {"before": 900, "after": 1150, "delta": 250}}
    assert not [k for k in F.delta(a, a) if not k.startswith("drive/")]


def test_reserve_flag_trips_below_15pct(tmp_path):
    _w(tmp_path / "hot/alpha/f", 1)
    ok = F.footprint(_cfg(tmp_path, reserve_pct=0))
    assert not any(d["below_reserve"] for d in ok["drives"].values()) and not ok["flags"]
    bad = F.footprint(_cfg(tmp_path, reserve_pct=101))  # no drive can have 101% free
    assert all(d["below_reserve"] for d in bad["drives"].values()) and any("reserve" in f for f in bad["flags"])
    # the real default is 15: it trips exactly when free < 15% of total
    snap = F.footprint(_cfg(tmp_path, reserve_pct=15))
    for d in snap["drives"].values():
        assert d["below_reserve"] == (d["free"] < d["total"] * 0.15)


def _fill(tmp_path):
    c = tmp_path / "cache"
    for i in range(10):  # 10 x 100 B; i=0 is the oldest-accessed
        _w(c / f"d{i % 3}" / f"f{i}", 100, age=(10 - i) * 1000)
    outside = tmp_path / "outside" / "keep"
    _w(outside, 5000, age=99999)
    return c, outside


def test_fill_to_cap_trims_oldest_first_and_dry_run_deletes_nothing(tmp_path):
    c, outside = _fill(tmp_path)
    store = tmp_path / "store"
    Store(store).close()
    dry = F.enforce_cap(c, 450)
    assert dry["status"] == "DRY_RUN" and dry["before_bytes"] == 1000 and len(list(c.rglob("f*"))) == 10
    assert [v["path"].split("/")[-1] for v in dry["victims"]] == [f"f{i}" for i in range(6)]
    nostore = F.enforce_cap(c, 450, apply=True)  # cannot prove quiet: refuses
    assert nostore["status"] == "REFUSED_ACTIVE_WORK" and len(list(c.rglob("f*"))) == 10
    r = F.enforce_cap(c, 450, apply=True, store=store)
    assert r["status"] == "APPLIED" and r["after_bytes"] <= 450
    left = sorted(p.name for p in c.rglob("f*"))
    assert left == ["f6", "f7", "f8", "f9"] and sum(p.stat().st_size for p in c.rglob("f*")) == 400
    assert outside.exists()
    assert F.enforce_cap(c, 450, apply=True, store=store)["victims"] == []  # already under the cap


def test_cap_refuses_while_work_in_flight_and_quarantine_is_reversible(tmp_path):
    c, _ = _fill(tmp_path)
    store = tmp_path / "store"
    s = Store(store)
    s.set("source/jobs", ["live1"])
    s.set("source/job/live1", {"state": "RUNNING"})
    s.close()
    r = F.enforce_cap(c, 450, apply=True, store=store)
    assert r["status"] == "REFUSED_ACTIVE_WORK" and r["blocked_by"] and len(list(c.rglob("f*"))) == 10
    s = Store(store); s.set("source/job/live1", {"state": "DELIVERED"}); s.close()
    q = F.enforce_cap(c, 450, apply=True, store=store, quarantine=True)
    assert q["status"] == "APPLIED" and len(list((c / F.QUARANTINE).rglob("f*"))) == 6
    assert sum(p.stat().st_size for p in c.rglob("f*") if F.QUARANTINE not in p.parts) == 400
    # old quarantine stamps are purged, fresh ones kept
    old = c / F.QUARANTINE / "20200101T000000" / "f"
    _w(old, 10)
    F.enforce_cap(c, 450, apply=True, store=store, quarantine=True)
    assert not old.exists() and (c / F.QUARANTINE).is_dir()
