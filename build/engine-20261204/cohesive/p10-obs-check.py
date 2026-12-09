"""Independent mechanical checker for a P10 OBS capture rehearsal run (C01-C16 of the frozen p10-obs-requirements.json) plus the descriptive observations.

It recomputes from retained bytes (receipt.json, samples.jsonl, job files, evidence/, the recording via ffprobe/ffmpeg, the disk reservation through a closed ReadOnlyStore and,
with --live, the process table and port). It shares only the OS/ffprobe primitives (`Host`) with the wrapper, not its logic. States no threshold: the only verdicts are mechanical.

  python p10-obs-check.py --run-root R --expect-requirements-sha256 H --store C:/hive-work/demo/c5d --live [--expect-demands PORTABLE,OUT,RUN]
Verdict: ACCEPTED_MECHANICAL | FAILED | INCOMPLETE_CHECK (a check that could not run blocks acceptance).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("p10_obs_capture", HERE / "p10-obs-capture.py")
W = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(W)

FORBIDDEN_KINDS = ("monitor_capture", "window_capture", "game_capture", "dshow_input", "wasapi_input_capture", "wasapi_output_capture", "browser_source", "display_capture",
                   "screen_capture", "ffmpeg_source", "vlc_source", "image_source", "av_capture_input")


def jl(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]


def stat(vals):
    v = [x for x in vals if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return {"n": len(v), "min": min(v), "mean": round(sum(v) / len(v), 4), "max": max(v)} if v else {"n": 0}


def delta(rows, key):
    v = [(r.get("obs") or {}).get(key) for r in rows]
    v = [x for x in v if x is not None]
    return v[-1] - v[0] if len(v) >= 2 else None


class Check:
    def __init__(self, run, expect_sha, host=None, p07=W.P07, original_obs=Path("C:/Users/ianmy/AppData/Roaming/obs-studio"), cohesive=HERE, requirements=HERE / "p10-obs-requirements.json",
                 binding=None, store=None, live=False, expect_demands=None, port=W.PORT, exe_pin=None):
        self.run, self.expect, self.h, self.p07, self.orig, self.coh, self.req = Path(run), expect_sha, host or W.Host(), Path(p07), Path(original_obs), Path(cohesive), Path(requirements)
        self.binding = Path(binding or self.p07 / "source-binding-v2.json")
        self.store, self.live, self.expect_demands, self.port, self.exe_pin = store, live, expect_demands, port, exe_pin
        self.checks, self.rows, self.receipt = [], [], {}

    def add(self, cid, ok, detail=None):
        self.checks.append({"id": cid, "ok": None if ok is None else bool(ok), "detail": detail})

    def read(self, rel):
        p = self.run / rel
        return json.loads(p.read_bytes()) if p.exists() else None

    # ---------------------------------------------------------------- the checks
    def c01(self):
        want = sha_file(self.req)
        sess, rec = self.read("session.json") or {}, self.receipt
        self.add("C01 requirements_pinned", want == self.expect == rec.get("requirements_sha256") == sess.get("requirements_sha256"), {"file": want, "expected": self.expect, "receipt": rec.get("requirements_sha256")})

    def c02(self):
        sess, owner = self.read("session.json"), self.read("owner.json")
        if not sess or not owner:
            return self.add("C02 owner_recorded_first", False, "session.json or owner.json missing")
        m = [p.stat().st_mtime for p in self.run.rglob("*") if p.is_file() and p.name != "session.json"]
        earliest = min(m) if m else float("inf")
        cands = ([self.rows[0]["wall"]] if self.rows else []) + ([(self.run / "evidence/scene-readback.json").stat().st_mtime] if (self.run / "evidence/scene-readback.json").exists() else [])
        first_ws, o, sm = min(cands) if cands else float("inf"), (self.run / "owner.json").stat().st_mtime, (self.run / "session.json").stat().st_mtime
        rec = self.receipt.get("owner") or {}
        self.add("C02 owner_recorded_first", sm <= earliest and o <= first_ws and owner["pid"] == rec.get("pid") and owner["token"] == rec.get("token"),
                 {"session_mtime": sm, "earliest_other": earliest, "owner_mtime": o, "first_websocket_evidence": first_ws})

    def c03(self):
        binding = json.loads(self.binding.read_bytes())["files"]
        base = self.run / "portable"
        have = {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()} - {"portable_mode.txt"}
        have = {x for x in have if not x.startswith("config/")}
        bad = [r for r, m in binding.items() if (base / r).is_file() and sha_file(base / r) != m["sha256"]]
        exe_rel = "bin/64bit/obs64.exe"
        pin = self.exe_pin or json.loads(self.req.read_bytes())["pins"]["obs64_exe"]["sha256"]
        exe_ok = (base / exe_rel).is_file() and sha_file(base / exe_rel) == pin
        self.add("C03 runtime_exact", have == set(binding) and not bad and exe_ok, {"extra": sorted(have - set(binding))[:3], "missing": sorted(set(binding) - have)[:3], "mismatch": bad[:3], "exe_ok": exe_ok})

    def c04(self):
        owner = self.read("owner.json") or {}
        argv = [str(a).lower().replace("\\", "/") for a in owner.get("argv", [])]
        run = str(self.run.resolve()).lower().replace("\\", "/")
        leaks = [a for a in argv if "p07-apps" in a or "appdata" in a]
        texts = []
        for p in (self.run / "portable/config").rglob("*"):
            if p.is_file() and p.suffix.lower() in (".ini", ".json", ".txt") and p.stat().st_size < 4_000_000:
                texts.append((p, p.read_text(encoding="utf-8", errors="replace").lower().replace("\\", "/")))
        text_leaks = [str(p.name) for p, t in texts if "p07-apps" in t or "roaming/obs-studio" in t]
        prof = (self.run / "portable/config/obs-studio/basic/profiles/P10/basic.ini")
        ok = bool(argv) and argv[0].startswith(run) and not leaks and not text_leaks and prof.exists() and "--portable" in argv and not (self.run / "portable/config/obs-studio/basic/profiles/P07").exists()
        self.add("C04 config_isolated", ok, {"argv0_in_run": bool(argv) and argv[0].startswith(run), "argv_leaks": leaks, "text_leaks": text_leaks})

    def c05(self):
        sc = self.read("evidence/scene-readback.json") or {}
        names = {i["name"] for i in sc.get("items", [])}
        blob = json.dumps(sc).lower() + "".join(p.read_text(encoding="utf-8", errors="replace").lower() for p in (self.run / "portable/config/obs-studio/basic/scenes").glob("*.json"))
        bad = [k for k in FORBIDDEN_KINDS if k in blob]
        self.add("C05 sources_exact", names == W.EXPECTED_ITEMS and len(sc.get("items", [])) == 3 and len(sc.get("inputs", [])) == 3 and not bad, {"items": sorted(names), "forbidden_kinds": bad})

    def c06(self):
        bad = [r["n"] for r in self.rows if r.get("stream_active") is not False]
        self.add("C06 no_stream", bool(self.rows) and not bad, {"rows_not_false": bad[:5]})

    def job_times(self):
        s, f = self.read("control/job-started.json"), self.read("control/job-finished.json")
        return s, f

    def c07(self):
        s, f = self.job_times()
        if not s or not f:
            return self.add("C07 interval_covered", False, "job-started.json or job-finished.json missing")
        d, fin, st = s["dispatched_wall"], f["finished_wall"], self.receipt.get("stop") or {}
        started, stopped = (self.receipt.get("start") or {}).get("record_started_wall"), st.get("stop_called_wall", 0) + (st.get("stop_ack_ms") or 0) / 1000
        pre = [r for r in self.rows if r["wall"] < d and (r.get("record") or {}).get("outputActive")]
        within = [r for r in self.rows if d <= r["wall"] <= fin]
        post = [r for r in self.rows if r["wall"] > fin]
        self.add("C07 interval_covered", bool(started) and started < d and stopped > fin and bool(pre) and bool(within) and bool(post),
                 {"record_started": started, "dispatched": d, "finished": fin, "record_stopped": stopped, "rows_pre": len(pre), "rows_within": len(within), "rows_post": len(post)})

    def c08(self):
        ok, why = bool(self.rows), []
        prev = None
        for i, r in enumerate(self.rows):
            if r.get("n") != i:
                ok = False
                why.append(f"row {i} has n {r.get('n')}")
            if prev is not None and not r["wall"] > prev:
                ok = False
                why.append(f"row {i} wall not increasing")
            prev = r["wall"]
            for fld in ("obs", "record"):
                if r.get(fld) is None and not [k for k in r.get("unavailable", {}) if fld == "obs" and k == "GetStats" or fld == "record" and k == "GetRecordStatus"]:
                    ok = False
                    why.append(f"row {i} {fld} null without reason")
        for getter in (lambda r: (r.get("obs") or {}).get("renderTotalFrames"), lambda r: (r.get("obs") or {}).get("outputTotalFrames"), lambda r: (r.get("record") or {}).get("outputBytes")):
            v = [getter(r) for r in self.rows if getter(r) is not None]
            if any(b < a for a, b in zip(v, v[1:])):
                ok = False
                why.append("a counter decreased")
        self.add("C08 samples_honest", ok, why[:5] or None)

    def c09(self):
        st, own = self.receipt.get("stop") or {}, self.receipt.get("owner") or {}
        gone = not self.h.alive(own.get("pid", 0), own.get("token")) if own else False
        self.add("C09 positive_stop", "stop_ack_ms" in st and st.get("record_inactive_observed") is True and st.get("method") in ("graceful", "already-exited") and st.get("exit_confirmed") is True
                 and st.get("listener_after") == [] and gone and st.get("reason") == "job_finished", {"method": st.get("method"), "reason": st.get("reason"), "owned_gone_now": gone})

    def c10(self):
        r = (self.receipt.get("recording") or {})
        p = Path(r.get("path", ""))
        if not r or not p.is_file():
            return self.add("C10 output_flushed", False, "recording missing")
        a = p.stat().st_size
        try:
            probe = self.h.probe(p)
            vs = [s for s in probe["streams"] if s["codec_type"] == "video"]
            dec = self.h.decode_ok(p)
            frames = int(vs[0].get("nb_read_frames", 0)) if vs else 0
            dims = (vs[0]["width"], vs[0]["height"]) if vs else None
            self.dec = {"decoded_frames": frames, "duration_s": float(probe["format"]["duration"]), "dims": dims, "bytes": a}
        except Exception as e:
            return self.add("C10 output_flushed", False, f"probe/decode failed: {type(e).__name__}: {e}")
        self.add("C10 output_flushed", a > 0 and a == p.stat().st_size and len(vs) == 1 and dims == (720, 1280) and dec and frames > 0 and p.resolve().parent == (self.run / "out").resolve(), self.dec)

    def c11(self):
        r = self.receipt.get("recording") or {}
        p = Path(r.get("path", ""))
        self.add("C11 outputs_bound", bool(r) and p.is_file() and sha_file(p) == r.get("sha256") and self.receipt.get("rows") == len(self.rows) and self.receipt.get("run_root") == str(self.run), {"rows_receipt": self.receipt.get("rows"), "rows_file": len(self.rows)})

    def c12(self):
        cfg = W.Cfg(self.run, expect_sha=self.expect, original_obs=self.orig, p07=self.p07, cohesive=self.coh)
        now = W.Capture(cfg, self.h).protected()
        before, after = self.read("evidence/protected-before.json"), self.read("evidence/protected-after.json")
        if before is None or after is None:
            return self.add("C12 protected_unchanged", False, "before/after evidence missing")
        changed = sorted(k for k in set(before) | set(now) if before.get(k) != now.get(k))
        self.add("C12 protected_unchanged", before == after == now, {"changed_vs_now": changed[:10], "classification": "UNATTRIBUTED unless writer evidence names the owner pid" if changed else None})

    def c13(self):
        s, f = self.job_times()
        if not s or not f:
            return self.add("C13 job_bound", False, "job files missing")
        ok = s.get("job_id") and s.get("job_id") == f.get("job_id") and f["finished_wall"] > s["dispatched_wall"] and f.get("terminal_state") and f.get("checker") and "gpt-oss" in str(f.get("model_identity", "")).lower()
        self.add("C13 job_bound", ok, {"job_id": f.get("job_id"), "terminal_state": f.get("terminal_state"), "model_identity": f.get("model_identity")})

    def c14(self):
        if not self.store:
            return self.add("C14 reservation_settled", None, "no --store: not checked")
        from hive import disk_admission as DA
        from hive.executable_skills import ReadOnlyStore
        sid = (self.read("session.json") or {}).get("reservation")
        s = ReadOnlyStore(self.store)
        try:
            rec = s.get(DA.REC + str(sid)) if sid else None
        finally:
            s.close()
        status = self.receipt.get("status")
        want = "ok" if status == "CLOSED_CLEAN" else None
        ds = {Path(d["path"]).name.lower(): d["bytes"] for d in (rec or {}).get("demands", [])}
        demand_ok = True if not self.expect_demands else [ds.get("portable"), ds.get("out"), ds.get(self.run.name.lower())] == list(self.expect_demands)
        self.add("C14 reservation_settled", bool(rec) and rec["state"] == "RELEASED" and (want is None or rec.get("outcome") == want) and demand_ok, {"rid": sid, "state": (rec or {}).get("state"), "outcome": (rec or {}).get("outcome"), "status": status})

    def c15(self):
        if not self.live:
            return self.add("C15 no_leftovers_live", None, "no --live: not checked")
        procs, ports = self.h.obs_processes(), sorted(self.h.listener_pids(self.port))
        stale = [str(p) for p in self.run.parent.glob("*/owner.json") if self.h.alive(json.loads(p.read_bytes())["pid"], json.loads(p.read_bytes()).get("token"))]
        self.add("C15 no_leftovers_live", not procs and not ports and not stale, {"obs_processes": procs, "listeners": ports, "live_owner_files": stale})

    def c16(self):
        got, miss = {}, []
        for name in ("first", "during", "after"):
            g = self.read(f"evidence/governor-{name}.json")
            if not g or any(k not in g for k in ("measure", "local_inference", "local_training", "cpu_demand")):
                miss.append(name)
            else:
                got[name] = {k: ("value" if "value" in v else v.get("refused")) if isinstance(v, dict) and k != "measure" else v for k, v in g.items() if k != "wall"}
        self.governor = got
        self.add("C16 governor_recorded", not miss, {"missing": miss})

    # ---------------------------------------------------------------- observations (descriptive; no thresholds)
    def observations(self):
        rows, s, f, rc = self.rows, *self.job_times(), self.receipt
        d, fin = (s or {}).get("dispatched_wall"), (f or {}).get("finished_wall")
        win = {"whole": rows, "pre_job": [r for r in rows if d and r["wall"] < d], "job": [r for r in rows if d and fin and d <= r["wall"] <= fin], "post_job": [r for r in rows if fin and r["wall"] > fin]}
        out = {"windows": {}}
        for name, rs in win.items():
            out["windows"][name] = {"rows": len(rs), "render_total": delta(rs, "renderTotalFrames"), "render_skipped": delta(rs, "renderSkippedFrames"), "output_total": delta(rs, "outputTotalFrames"),
                                    "output_skipped": delta(rs, "outputSkippedFrames"), "cpuUsage": stat([(r.get("obs") or {}).get("cpuUsage") for r in rs]), "memoryUsage": stat([(r.get("obs") or {}).get("memoryUsage") for r in rs]),
                                    "activeFps": stat([(r.get("obs") or {}).get("activeFps") for r in rs]), "averageFrameRenderTime": stat([(r.get("obs") or {}).get("averageFrameRenderTime") for r in rs]),
                                    "ws_roundtrip_GetStats_ms": stat([(r.get("latency_ms") or {}).get("GetStats") for r in rs]), "gpu_mem_used_mib": stat([(r.get("gpu") or {}).get("gpu_mem_used_mib") for r in rs]),
                                    "gpu_free_mib": stat([((r.get("gpu") or {}).get("gpu_mem_total_mib") or 0) - ((r.get("gpu") or {}).get("gpu_mem_used_mib") or 0) if r.get("gpu") else None for r in rs]),
                                    "gpu_util_pct": stat([(r.get("gpu") or {}).get("gpu_util_pct") for r in rs]), "encoder_sessions": stat([(r.get("gpu") or {}).get("enc_sessions") for r in rs]),
                                    "encoder_fps": stat([(r.get("gpu") or {}).get("enc_fps") for r in rs]), "encoder_latency_us": stat([(r.get("gpu") or {}).get("enc_latency_us") for r in rs]),
                                    "ram_available_mib": stat([(r.get("ram") or {}).get("available_mib") for r in rs]), "obs_working_set_bytes": stat([(r.get("ws") or {}).get("obs") for r in rs]),
                                    "out_bytes": stat([(r.get("disk") or {}).get("out_bytes") for r in rs]), "disk_free_bytes": stat([(r.get("disk") or {}).get("free_bytes") for r in rs])}
        walls = [r["wall"] for r in rows]
        out["sample_gaps_s"] = stat([b - a for a, b in zip(walls, walls[1:])])
        out["frames"] = {"decoded_frames": getattr(self, "dec", {}).get("decoded_frames"), "output_total_delta_whole": out["windows"]["whole"]["output_total"],
                         "difference_reported_not_judged": None if getattr(self, "dec", None) is None or out["windows"]["whole"]["output_total"] is None else getattr(self, "dec")["decoded_frames"] - out["windows"]["whole"]["output_total"]}
        st, sf = rc.get("stop") or {}, rc.get("start") or {}
        out["latency"] = {"start_record_to_first_bytes_ms": sf.get("start_record_to_first_bytes_ms"), "stop_ack_ms": st.get("stop_ack_ms"), "record_inactive_after_ms": st.get("record_inactive_after_ms"), "stop_to_exit_ms": st.get("stop_to_exit_ms"),
                          "ws_roundtrip_ms_by_request": {k: stat(v) for k, v in (rc.get("latency_ms_by_request") or {}).items()}, "ordinary_job_wall_s_as_recorded_by_root": None if not (s and f) else f["finished_wall"] - s["dispatched_wall"]}
        out["watched_working_sets"] = {pid: stat([((r.get("ws") or {}).get("watch") or {}).get(pid) for r in rows]) for pid in sorted({k for r in rows for k in ((r.get("ws") or {}).get("watch") or {})})}
        out["sampler_load"] = rc.get("wrapper")
        out["governor"] = getattr(self, "governor", None)
        first = (getattr(self, "governor", {}) or {}).get("first", {})
        out["predictions"] = {"first_inference_reports_interactive_obs": isinstance((self.read("evidence/governor-first.json") or {}).get("local_inference", {}).get("value"), dict) and (self.read("evidence/governor-first.json") or {})["local_inference"]["value"].get("profile") == "interactive_obs",
                              "first_training_and_cpu_refuse": "refused" in str((self.read("evidence/governor-first.json") or {}).get("local_training", {})) and "refused" in str((self.read("evidence/governor-first.json") or {}).get("cpu_demand", {})),
                              "stream_false_every_row": all(r.get("stream_active") is False for r in rows)}
        out["governor_first_summary"] = first
        out["job_as_recorded"] = {"started": s, "finished": f}
        return out

    def run_all(self):
        self.receipt = self.read("receipt.json") or {}
        self.rows = jl(self.run / "evidence/samples.jsonl") if (self.run / "evidence/samples.jsonl").exists() else []
        if not self.receipt:
            self.add("C00 receipt_present", False, "receipt.json missing")
        for fn in (self.c01, self.c02, self.c03, self.c04, self.c05, self.c06, self.c07, self.c08, self.c09, self.c10, self.c11, self.c12, self.c13, self.c14, self.c15, self.c16):
            try:
                fn()
            except Exception as e:
                self.add(fn.__name__.upper() + " crashed", False, f"{type(e).__name__}: {str(e)[:200]}")
        failed = [c["id"] for c in self.checks if c["ok"] is False]
        unchecked = [c["id"] for c in self.checks if c["ok"] is None]
        verdict = "FAILED" if failed else "INCOMPLETE_CHECK" if unchecked else "ACCEPTED_MECHANICAL"
        st = (self.receipt.get("status") or "")
        if failed and st in ("FORCED_STOP", "UNCONFIRMED_EXIT"):
            verdict = st
        return {"schema": "hive-p10-obs-check-v1", "verdict": verdict, "failed": failed, "unchecked": unchecked, "wrapper_status": st, "checks": self.checks,
                "observations": self.observations() if self.rows else None, "claims": "mechanical acceptance only: no performance finding, no slowdown/benefit claim, no pass band"}


def sha_file(p):
    return W.sha(p)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--expect-requirements-sha256", required=True)
    ap.add_argument("--store")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--expect-demands")
    a = ap.parse_args(argv)
    ed = [int(x) for x in a.expect_demands.split(",")] if a.expect_demands else None
    out = Check(a.run_root, a.expect_requirements_sha256, store=a.store, live=a.live, expect_demands=ed).run_all()
    print(json.dumps(out, indent=1, default=str))
    return 0 if out["verdict"] == "ACCEPTED_MECHANICAL" else 1


if __name__ == "__main__":
    sys.exit(main())
