"""Measure the quantities of the P10 incremental disk plan with the INSTALLED runtime and tools (no OBS launch, no capture, no model, no download):

  runtime       exact bytes/files of the P07 portable runtime from its binding, re-summed from the files now (the copy a P10 run makes)
  config_logs   bytes of the installed runtime's generated P07 config tree after its prior launches (what a fresh P10 config + logs can be expected to resemble)
  row           mean/max bytes of a real sample row (from a retained fake-run samples.jsonl that used the real nvidia-smi/RAM readers)
  proxy         bytes/second of a synthetic 720x1280x30 x264 crf23 veryfast stream encoded by the installed ffmpeg for each synthetic content (a PROXY for the OBS recording,
                labelled as such: it is not OBS output). Contents: scene (color + scrolling text like the P10 scene), testsrc2 (busy), noise (incompressible extreme, reported, NOT used)

  python p10-obs-measure.py --out-dir C:/hive-work/p10-obs-prep/measure --samples <samples.jsonl> [--seconds 10]
Writes only inside --out-dir (admitted scratch) and prints JSON."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

P07 = Path("C:/hive-work/p07-apps/obs")
RUNTIME_JSON = Path("C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203/runtime.json")
FONT = "C\\:/Windows/Fonts/arialbd.ttf"
SIZE, FPS = "720x1280", 30

CONTENT = {
    "scene": f"color=c=0x402060:s={SIZE}:r={FPS},drawtext=fontfile='{FONT}':text='HIVE P10 OBS REHEARSAL':fontsize=110:fontcolor=white:x=w-mod(t*120\\,w+tw):y=h/2,"
             f"drawtext=fontfile='{FONT}':text='SEQ %{{n}}':fontsize=60:fontcolor=yellow:x=40:y=60",
    "testsrc2": f"testsrc2=size={SIZE}:rate={FPS}",
    "noise": f"color=c=black:s={SIZE}:r={FPS},noise=alls=100:allf=t+u",
}


def runtime_bytes():
    b = json.loads((P07 / "source-binding-v2.json").read_bytes())["files"]
    base = P07 / "portable"
    now = sum((base / r).stat().st_size for r in b)
    return {"files": len(b), "bytes_binding": sum(m["bytes"] for m in b.values()), "bytes_resummed_now": now}


def tree(p):
    files = [f for f in Path(p).rglob("*") if f.is_file()]
    return {"files": len(files), "bytes": sum(f.stat().st_size for f in files)}


def row_bytes(path):
    n = [len(x.encode("utf-8")) + 1 for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    return {"rows": len(n), "mean": round(sum(n) / len(n), 1), "max": max(n), "source": str(path)}


def proxy(ffmpeg, name, out_dir, seconds):
    out = Path(out_dir) / f"proxy-{name}.mkv"
    t = time.time()
    r = subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", CONTENT[name], "-t", str(seconds), "-c:v", "libx264", "-crf", "23", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out)],
                       capture_output=True, text=True)
    if r.returncode or not out.exists():
        return {"content": name, "error": r.stderr[-300:]}
    size = out.stat().st_size
    return {"content": name, "seconds": seconds, "bytes": size, "bytes_per_s": round(size / seconds, 1), "encode_wall_s": round(time.time() - t, 2), "file": str(out)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--samples", required=True)
    ap.add_argument("--seconds", type=float, default=10)
    a = ap.parse_args()
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    ffmpeg = json.loads(RUNTIME_JSON.read_bytes())["ffmpeg"]
    res = {"schema": "hive-p10-obs-measure-v1", "at": time.time(), "ffmpeg": ffmpeg, "runtime": runtime_bytes(), "p07_config_tree_after_prior_launches": tree(P07 / "portable/config"),
           "p07_logs": tree(P07 / "portable/config/obs-studio/logs"), "row": row_bytes(a.samples), "proxy": [proxy(ffmpeg, n, a.out_dir, a.seconds) for n in CONTENT],
           "p07_real_obs_static_recording_reference": {"bytes": 71975, "seconds": 8.166, "bytes_per_s": round(71975 / 8.166, 1), "note": "static image, real OBS x264 Small; a lower reference only"},
           "proxy_note": "ffmpeg libx264 crf23 veryfast is a proxy for OBS Simple x264 'Small'; real OBS output is not measured here because no OBS is launched"}
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
