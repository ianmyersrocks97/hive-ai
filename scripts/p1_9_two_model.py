"""P1-9 receipt: one two-model task inside 16 GB VRAM by rotation (Build Path §5).

Builder (gpt-oss-20b, 12.1 GB) writes a function; the governed lifecycle switches to the verifier
(ornith-1.0-9b, 5.6 GB); the verifier reviews; the verdict comes from the test's exit code (P1-5).
Both models together (17.7 GB) do not fit, so rotation is required. VRAM is sampled every 0.5 s.

usage: python scripts/p1_9_two_model.py --store C:/hive-work/demo/p1-9
Loads/unloads go through `hive work model-lifecycle` (canonical GPU lease); no fixture mode.
"""
import argparse, json, os, re, subprocess, sys, threading, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from hive import run_ledger as RL  # noqa: E402

BUILDER, VERIFIER = "openai/gpt-oss-20b", "ornith-1.0-9b"
API = "http://127.0.0.1:1234/v1/chat/completions"
VRAM_LIMIT_MIB = 16 * 1024


def vram_mib():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout
    return int(out.split()[0])


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.phase, self.peaks, self.stop = "start", {}, threading.Event()

    def run(self):
        while not self.stop.is_set():
            v = vram_mib()
            self.peaks[self.phase] = max(self.peaks.get(self.phase, 0), v)
            time.sleep(0.5)


def hive(store, *args):
    args = tuple(args)
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    env.pop("HIVE_RESOURCE_FIXTURE", None)  # fixture accounting never authorises a live model call
    env.setdefault("HIVE_LMSTUDIO_SDK_ROOT", "C:/hive-tools")  # pinned SDK bridge (sdk-exact), as in the 4 Dec gpt->ornith switch
    r = subprocess.run([sys.executable, "-m", "hive", "--store", store, *args], capture_output=True, text=True, env=env, timeout=900)
    if r.returncode:
        raise RuntimeError(f"hive {' '.join(args)} failed: {r.stderr.strip()[:800]}")
    out = json.loads(r.stdout)
    if args[:2] == ("work", "model-lifecycle") and out.get("state") != "complete":
        raise RuntimeError(f"lifecycle {args[2]} not complete (state {out.get('state')}): {str(out.get('error'))[:600]}")
    return out


def loaded():
    lms = str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
    return [x["identifier"] for x in json.loads(subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, timeout=15).stdout or "[]")]


def chat(model, prompt, max_tokens):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "temperature": 0}).encode()
    req = urllib.request.Request(API, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.load(r)
    return d["choices"][0]["message"]["content"] or "", d.get("usage", {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True)
    a = ap.parse_args()
    Path(a.store).mkdir(parents=True, exist_ok=True)
    now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    s = Sampler(); s.peaks["idle_before"] = vram_mib(); s.start()
    t0, start, usage, receipt = time.time(), now(), {"in": 0, "out": 0}, {"builder": BUILDER, "verifier": VERIFIER}
    try:
        for m in loaded():  # start from an empty GPU through the governed path
            s.phase = "unload_" + m; hive(a.store, "work", "model-lifecycle", "unload", "--source", m)
        s.phase = "load_builder"; receipt["load"] = hive(a.store, "work", "model-lifecycle", "load", "--target", BUILDER, "--context", "8192", "--parallel", "1")
        s.phase = "builder"
        text, u = chat(BUILDER, "Write a Python function add(a, b) that returns a + b. Reply with only one ```python code block.", 2048)
        usage["in"] += u.get("prompt_tokens", 0); usage["out"] += u.get("completion_tokens", 0)
        m = re.search(r"```(?:python)?\n(.*?)```", text, re.S)
        code = (m.group(1) if m else text).strip()
        s.phase = "switch"; receipt["switch"] = hive(a.store, "work", "model-lifecycle", "switch", "--source", BUILDER, "--target", VERIFIER, "--context", "4096", "--parallel", "1")
        s.phase = "verifier"
        review, u = chat(VERIFIER, f"Does add(2, 3) return 5 for this code? Answer PASS or FAIL, then one sentence.\n\n```python\n{code}\n```", 1024)
        usage["in"] += u.get("prompt_tokens", 0); usage["out"] += u.get("completion_tokens", 0)
        s.phase = "test"
        test = subprocess.run([sys.executable, "-I", "-c", code + "\nassert add(2, 3) == 5 and add(-1, 1) == 0"], capture_output=True, text=True, timeout=60)
        s.phase = "unload"; receipt["unload"] = hive(a.store, "work", "model-lifecycle", "unload", "--source", VERIFIER)
    finally:
        s.stop.set(); s.join(2)
    peak = max(s.peaks.values())
    receipt.update(code=code, verifier_review=review.strip()[:400], test_exit=test.returncode, vram_peak_mib_by_phase=s.peaks,
                   vram_peak_mib=peak, vram_limit_mib=VRAM_LIMIT_MIB, inside_16gb=peak < VRAM_LIMIT_MIB, wall_clock_s=round(time.time() - t0, 1))
    receipt["passed"] = test.returncode == 0 and receipt["inside_16gb"]
    (Path(a.store) / "p1_9_receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    RL.append_row(a.store, {**{k: None for k in RL.FIELDS}, "task_id": "p1-9-two-model-" + start, "family": "p1-9", "run_type": "probe",
                            "builder_model": BUILDER, "verifier_model": VERIFIER, "start": start, "end": now(), "wall_clock_s": receipt["wall_clock_s"],
                            "interventions": 0, "intervention_reasons": [], "retries": 0, "tokens_in_local": usage["in"], "tokens_out_local": usage["out"],
                            "tokens_in_paid": 0, "tokens_out_paid": 0, "paid_cost": 0, "tests_passed": int(test.returncode == 0), "tests_total": 1,
                            "vram_peak": peak, "outcome": "COMPLETE" if receipt["passed"] else "FAILED"})
    print(json.dumps({k: receipt[k] for k in ("passed", "vram_peak_mib", "vram_peak_mib_by_phase", "test_exit", "wall_clock_s")}, indent=2))
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
