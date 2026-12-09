"""P09 adapter plumbing: train -> export -> serve ONE LoRA adapter on an existing local HF snapshot, bound by exact identity.

Scope (explicit): this is a *plumbing* boundary. It proves that a real optimizer update produces a versioned PEFT artifact, that the artifact changes
served behaviour through an ordinary HIVE request (m2_model.Model with an adapter_binding), and that the base is restored and requests are isolated.
It never claims a useful specialist. The serving process below is a TEMPORARY stdlib+PEFT process justified by one missing control: LM Studio's current
SDK exposes no exercised per-request adapter selection. It is started and stopped by the operation that owns the resource leases (PID + start token),
joins the same disk/resource admission as every other local operation, and is not a permanent engine.

Two interpreters: the parent (HIVE, this module as `hive.adapter_runtime`) is stdlib-only; the `train` / `serve` workers run this same file as a script
under the training environment (torch/transformers/peft), CPU only here, never touching the GPU.

CLI (all Python: -B -X utf8, PYTHONDONTWRITEBYTECODE=1):
  fixture      run the whole controlled plumbing fixture under admission (parent)
  scratch-run  hold a measured disk reservation while a command (e.g. pytest with --basetemp) runs
  host         print the measured host sample and the CPU plan
  train/serve  worker entry points (soup env)
"""
from __future__ import annotations

import argparse, ctypes, hashlib, json, os, subprocess, sys, threading, time
from pathlib import Path

try:
    from . import model_registry as MR
except ImportError:  # run as a script by the worker interpreter
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from hive import model_registry as MR

SOUP_PYTHON = "D:/envs/soup-p02-gpu/Scripts/python.exe"
SNAPSHOT = "D:/hf-cache/hub/models--Qwen--Qwen3-0.6B/snapshots/c1899de289a04d12100db370d81485cdf75e47ca"
PACKAGES = ("torch", "transformers", "peft", "safetensors", "accelerate", "numpy")
BINDING_KEYS = ("base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256", "adapter_id", "adapter_sha256")
MIB = 1 << 20
BELOW_NORMAL, NO_WINDOW = 0x00004000, 0x08000000
MAX_BODY = 1 << 20
FIXTURE = {"id": "p09-plumbing-fixture-v1", "data_kind": "controlled_plumbing_fixture", "claim": "none: interface plumbing only, not learning evidence",
           "messages": [{"role": "user", "content": "P09 plumbing fixture. Reply with the marker only."}], "target": "P09-PLUMBING-MARKER-7"}
RETENTION = [{"role": "user", "content": "What is 2+2? Answer with one word."}]


class Refused(RuntimeError):
    """A physical-resource refusal (before any native work). `wake` states what must become true to retry."""
    def __init__(self, reason, wake=None): super().__init__(reason); self.wake = wake


# ----------------------------------------------------------------------------------------------------------------------- identity / binding
def validate_binding(b):
    if not isinstance(b, dict) or set(b) != set(BINDING_KEYS): raise ValueError("adapter binding must carry exactly " + ", ".join(BINDING_KEYS))
    if not all(MR.is_sha256(b[k]) for k in ("base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256")):
        raise ValueError("binding base/tokenizer/template/runtime identities must be SHA256 values")
    if (b["adapter_id"] is None) != (b["adapter_sha256"] is None) or (b["adapter_id"] is not None and not (MR.is_sha256(b["adapter_id"]) and MR.is_sha256(b["adapter_sha256"]))):
        raise ValueError("binding adapter_id and adapter_sha256 are both SHA256 values (adapter) or both null (base)")
    return dict(b)


def make_binding(base, adapter, runtime_sha256):
    """Pin one request to base + tokenizer + template + runtime + (adapter | none). `base`/`adapter` are registry records."""
    return validate_binding({"base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
                             "runtime_sha256": runtime_sha256, "adapter_id": adapter["id"] if adapter else None, "adapter_sha256": adapter["adapter_sha256"] if adapter else None})


def binding_mismatch(requested, served_constants, served_adapters):
    """Keys where the pin differs from what the server actually holds. served_adapters maps adapter_id -> adapter_sha256."""
    bad = [k for k in ("base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256") if requested[k] != served_constants[k]]
    if requested["adapter_id"] is None:
        if requested["adapter_sha256"] is not None: bad.append("adapter_sha256")
    elif served_adapters.get(requested["adapter_id"]) is None: bad.append("adapter_id")
    elif served_adapters[requested["adapter_id"]] != requested["adapter_sha256"]: bad.append("adapter_sha256")
    return bad


def cache_decision(previous_key, key, native_cache_proof=False):
    """Prefix/KV reuse needs matching base, adapter, tokenizer, template, runtime AND a native cache proof; otherwise fresh prefill. Never claims reuse."""
    return {"reuse": False, "prefill": "fresh", "cached_tokens": None, "native_cache_proof": bool(native_cache_proof),
            "invalidated_previous": previous_key is not None and previous_key != key,
            "reason": "runtime exposes no native prefix cache" if not native_cache_proof else "cache identity mismatch"}


def runtime_identity():
    """Digest of the serving/training runtime (interpreter, packages, device, dtype, this engine file). Needs the worker interpreter's packages."""
    from importlib import metadata
    pk = {}
    for n in PACKAGES:
        try: pk[n] = metadata.version(n)
        except metadata.PackageNotFoundError: pk[n] = None
    rec = {"python": sys.version.split()[0], "packages": pk, "device": "cpu", "dtype": "float32", "engine_sha256": MR.sha256_file(__file__)}
    return dict(rec, sha256=MR.digest(rec))


def peak_rss_mib():
    """Peak working set of this process (Windows); None when unavailable."""
    class C(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    try:
        c = C(); c.cb = ctypes.sizeof(c)
        h = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(C), ctypes.c_ulong]
        return round(c.PeakWorkingSetSize / MIB, 1) if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(h), ctypes.byref(c), c.cb) else None
    except (OSError, AttributeError): return None


# ----------------------------------------------------------------------------------------------------------------------- serving (engine-agnostic, tested with a fake)
class Serving:
    """Serializes every request under ONE lock (PEFT set_adapter state is process-global), always returns the engine to the base state afterwards, and
    resets to base when a request fails. Engine contract: identity() -> {base_sha256, tokenizer_sha256, template_sha256, runtime_sha256, labels, adapters{id: sha}};
    run(adapter_id|None, messages, params) -> {content, prompt_tokens, completion_tokens, finish}; reset_base(); state() -> 'base' | adapter_id."""

    def __init__(self, engine, allow_faults=False):
        self.engine, self.allow_faults = engine, allow_faults
        self.ident = engine.identity()
        self.lock, self.poisoned, self.count, self.last_key = threading.Lock(), None, 0, None

    def models(self):
        return {"object": "list", "data": [{"id": label, "object": "model"} for label in self.ident["labels"]]}

    def info(self):
        return {"identity": {k: v for k, v in self.ident.items()}, "state": self.engine.state(), "poisoned": self.poisoned, "requests": self.count, "peak_rss_mib": peak_rss_mib()}

    def _bound(self, body):
        """-> (binding, adapter_id, error(status, message)). Refuses unpinned or mismatched requests before any generation."""
        try: b = validate_binding(body.get("hive_binding"))
        except (ValueError, TypeError) as e: return None, None, (400, "request is not explicitly pinned: " + str(e))
        bad = binding_mismatch(b, self.ident, self.ident["adapters"])
        if bad: return None, None, (409, "binding mismatch: " + ",".join(bad))
        label = body.get("model")
        if label not in self.ident["labels"] or self.ident["labels"][label] != b["adapter_id"]: return None, None, (409, "binding mismatch: model label does not name the pinned adapter")
        return b, b["adapter_id"], None

    def chat(self, body, score_text=None):
        """-> (http_status, payload)."""
        b, adapter_id, err = self._bound(body)
        if err: return err[0], {"error": err[1]}
        messages, params = body.get("messages"), {k: body.get(k) for k in ("temperature", "top_p", "top_k", "max_tokens", "seed")}
        if not (isinstance(messages, list) and messages and all(isinstance(m, dict) and m.get("role") in ("system", "user", "assistant") and isinstance(m.get("content"), str) for m in messages)):
            return 400, {"error": "messages must be a non-empty list of {role, content}"}
        fault = body.get("hive_fault")
        if fault and not self.allow_faults: return 400, {"error": "fault injection is disabled"}
        params["fault"], params["score_text"] = fault, score_text
        t0 = time.monotonic()
        with self.lock:
            wait = time.monotonic() - t0
            if self.poisoned: return 503, {"error": "engine poisoned (adapter state not provably base): " + self.poisoned}
            before = self.engine.state()
            try:
                out = self.engine.run(adapter_id, messages, params)
                failure = None
            except Exception as e:  # any failure: the request fails, the engine goes back to the base
                out, failure = None, f"{type(e).__name__}: {e}"
            reset_ok = True
            try:
                self.engine.reset_base()
                reset_ok = self.engine.state() == "base"
            except Exception as e:
                reset_ok = False; failure = (failure or "") + f" | reset failed: {type(e).__name__}: {e}"
            if not reset_ok: self.poisoned = failure or "reset to base unverified"
            self.count += 1
            key = MR.digest({"b": b, "p": MR.digest(messages)})
            cache, self.last_key = cache_decision(self.last_key, key), key
        info = {"adapter_state_before": before, "adapter_state_after": "base" if reset_ok else "UNKNOWN", "lock_wait_s": round(wait, 4), "wall_s": round(time.monotonic() - t0, 4)}
        if failure: return 500, {"error": failure, "hive_engine": dict(info, reset_to_base=reset_ok)}
        if score_text is not None: return 200, {"hive_binding": b, "hive_score": out["score"], "hive_engine": info}
        return 200, {"id": "p09-" + MR.digest([key, self.count])[:16], "object": "chat.completion", "model": body["model"], "hive_binding": b,
                     "choices": [{"index": 0, "message": {"role": "assistant", "content": out["content"]}, "finish_reason": out["finish"]}],
                     "usage": {"prompt_tokens": out["prompt_tokens"], "completion_tokens": out["completion_tokens"], "total_tokens": out["prompt_tokens"] + out["completion_tokens"]},
                     "hive_cache": cache, "hive_engine": info}


def make_server(serving, host="127.0.0.1", port=0):
    import http.server

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def _send(self, status, obj):
            raw = json.dumps(obj, sort_keys=True).encode("utf-8")
            self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self):
            if self.path == "/v1/models": self._send(200, serving.models())
            elif self.path == "/hive/identity": self._send(200, serving.info())
            else: self._send(404, {"error": "not found"})
        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= MAX_BODY: return self._send(413, {"error": "bad body size"})
                body = json.loads(self.rfile.read(n))
                if not isinstance(body, dict): return self._send(400, {"error": "body must be an object"})
            except (ValueError, OSError): return self._send(400, {"error": "unreadable body"})
            if self.path == "/v1/chat/completions": status, obj = serving.chat(body)
            elif self.path == "/hive/score" and isinstance(body.get("text"), str): status, obj = serving.chat(body, score_text=body["text"])
            else: status, obj = 404, {"error": "not found"}
            self._send(status, obj)

    class S(http.server.ThreadingHTTPServer): daemon_threads = True
    if host not in ("127.0.0.1", "localhost", "::1"): raise ValueError("adapter server is loopback only")
    return S((host, port), H)


# ----------------------------------------------------------------------------------------------------------------------- worker side (torch / transformers / peft)
def _tensors_digest(tensors):
    h = hashlib.sha256()
    for name, t in tensors:
        h.update(name.encode("utf-8")); h.update(t.detach().contiguous().cpu().numpy().tobytes())
    return h.hexdigest()


def _base_digest(state):
    """Digest of base tensors only: PEFT wrapper names (base_model.model., .base_layer) are normalised and lora_ tensors excluded, so a plain model and a wrapped one compare."""
    items = {k.replace("base_model.model.", "", 1).replace(".base_layer", ""): v for k, v in state.items() if "lora_" not in k}
    return _tensors_digest(sorted(items.items()))


def _load_base(snapshot, threads):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    torch.set_num_threads(threads)
    if torch.cuda.is_available(): raise RuntimeError("CUDA is visible: this plumbing run must be CPU only (CUDA_VISIBLE_DEVICES='-1')")
    tok = AutoTokenizer.from_pretrained(snapshot, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(snapshot, torch_dtype=torch.float32, local_files_only=True, low_cpu_mem_usage=True)
    return tok, model


def _prompt_ids(tok, messages, kwargs):
    text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, **{k: v for k, v in kwargs.items() if k != "add_generation_prompt"})
    return tok(text, add_special_tokens=False, return_tensors="pt")["input_ids"]


def _greedy(model, tok, ids, n):
    import torch
    with torch.no_grad():
        out = model.generate(input_ids=ids, max_new_tokens=n, do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
    return tok.decode(out[0, ids.shape[1]:], skip_special_tokens=True)


def train_worker(spec):
    """One real LoRA fit of the controlled fixture on CPU. Steps continue only until the fixture's own greedy criterion holds (or the guard / a yield flag stops
    it); every step's loss, gradient norm and parameter delta is recorded as DIAGNOSTIC evidence. A falling loss is not a specialist claim."""
    import torch
    from peft import LoraConfig, get_peft_model
    t0, out = time.monotonic(), Path(spec["out"]); out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(spec["seed"])
    tok, model = _load_base(spec["snapshot"], spec["threads"])
    kwargs = spec["template_kwargs"]
    prompt = _prompt_ids(tok, spec["messages"], kwargs)
    target = tok(spec["target"], add_special_tokens=False)["input_ids"] + [tok.convert_tokens_to_ids("<|im_end|>")]
    ids = torch.cat([prompt, torch.tensor([target])], 1)
    labels = ids.clone(); labels[:, :prompt.shape[1]] = -100
    base_before = _base_digest(model.state_dict())
    base_text = _greedy(model, tok, prompt, len(target) + 2)
    peft = get_peft_model(model, LoraConfig(r=spec["rank"], lora_alpha=spec["alpha"], lora_dropout=0.0, target_modules=spec["targets"], task_type="CAUSAL_LM"))
    params = {n: p for n, p in peft.named_parameters() if p.requires_grad}
    before = {n: p.detach().clone() for n, p in params.items()}
    opt = torch.optim.AdamW(list(params.values()), lr=spec["lr"], weight_decay=0.0)
    steps, status = [], "guard_reached"
    for step in range(1, spec["max_steps"] + 1):
        if (out.parent / "yield.flag").exists(): status = "yielded"; break
        ts = time.monotonic(); peft.train(); opt.zero_grad()
        loss = peft(input_ids=ids, labels=labels).loss
        loss.backward()
        gnorm = float(torch.sqrt(sum((p.grad.detach() ** 2).sum() for p in params.values() if p.grad is not None)))
        prev = {n: p.detach().clone() for n, p in params.items()}
        opt.step()
        delta = float(torch.sqrt(sum(((params[n].detach() - prev[n]) ** 2).sum() for n in params)))
        peft.eval()
        with torch.no_grad(): after = float(peft(input_ids=ids, labels=labels).loss)
        text = _greedy(peft, tok, prompt, len(target) + 2)
        steps.append({"step": step, "loss_before_update": float(loss), "loss_after_update": after, "grad_norm": gnorm, "update_l2": delta, "greedy": text, "wall_s": round(time.monotonic() - ts, 2)})
        if text.strip() == spec["target"]: status = "criterion_met"; break
    adapter_dir = out / "adapter"
    peft.save_pretrained(str(adapter_dir))
    base_after, plain_before = _base_digest(peft.state_dict()), base_before
    changed = {n: float(torch.linalg.vector_norm(params[n].detach() - before[n])) for n in params}
    from safetensors.torch import load_file
    saved = load_file(str(adapter_dir / "adapter_model.safetensors"))
    live = {n.replace(".default", ""): p for n, p in params.items()}
    saved_matches = all(torch.equal(saved[k], live[k].detach()) for k in saved) and len(saved) == len(live)
    files = MR.file_entries(adapter_dir, [p.name for p in adapter_dir.iterdir() if p.is_file()])
    ident = runtime_identity()
    res = {"schema": "hive-p09-train-result-v1", "status": status, "steps": steps, "step_count": len(steps), "criterion": "greedy fixture output equals target (fixture-only, not a quality metric)",
           "base_greedy_before": base_text, "final_greedy": steps[-1]["greedy"] if steps else None, "target": spec["target"],
           "trainable_params": sum(p.numel() for p in params.values()), "lora_tensors": len(params), "lora_tensors_changed": sum(1 for v in changed.values() if v > 0),
           "lora_B_tensors_changed": sum(1 for n, v in changed.items() if ".lora_B." in n and v > 0), "total_param_delta_l2": float(sum(v * v for v in changed.values()) ** 0.5),
           "base_state_digest_before": plain_before, "base_state_digest_after": base_after, "base_weights_unchanged": plain_before == base_after,
           "saved_tensors_equal_live": saved_matches, "adapter_files": files, "adapter_sha256": MR.digest(sorted(files, key=lambda f: f["name"])),
           "optimizer": {"name": "AdamW", "lr": spec["lr"], "weight_decay": 0.0, "seed": spec["seed"]}, "lora": {"r": spec["rank"], "alpha": spec["alpha"], "targets": spec["targets"], "dropout": 0.0},
           "threads": spec["threads"], "cuda_available": torch.cuda.is_available(), "peak_rss_mib": peak_rss_mib(), "wall_s": round(time.monotonic() - t0, 2), "runtime": ident}
    (out / "train_result.json").write_text(json.dumps(res, indent=1, sort_keys=True), encoding="utf-8")
    return res


class PeftEngine:
    def __init__(self, spec):
        from peft import PeftModel
        self.tok, model = _load_base(spec["snapshot"], spec["threads"])
        self.kwargs, self.peft, self.names = spec["template_kwargs"], None, {}
        rt = runtime_identity()
        w = sorted(Path(spec["snapshot"]).glob("*.safetensors"))
        wfiles = MR.file_entries(spec["snapshot"], [p.name for p in w])
        base_sha = wfiles[0]["sha256"] if len(wfiles) == 1 else MR.digest(wfiles)
        if base_sha != spec["expect"]["base_sha256"]: raise RuntimeError("served base weights differ from the registered base identity")
        self.ident = {"base_sha256": base_sha, "tokenizer_sha256": spec["expect"]["tokenizer_sha256"], "template_sha256": spec["expect"]["template_sha256"], "runtime_sha256": rt["sha256"],
                      "adapters": {}, "labels": {spec["label"]: None}, "runtime": rt}
        for a in spec["adapters"]:
            files = MR.file_entries(a["dir"], [p.name for p in Path(a["dir"]).iterdir() if p.is_file()])
            if MR.digest(sorted(files, key=lambda f: f["name"])) != a["adapter_sha256"]: raise RuntimeError("adapter artifact bytes differ from its registered identity: " + a["id"])
            name = "a" + a["id"][:16]
            if self.peft is None: self.peft = PeftModel.from_pretrained(model, a["dir"], adapter_name=name, is_trainable=False)
            else: self.peft.load_adapter(a["dir"], adapter_name=name, is_trainable=False)
            self.names[a["id"]] = name
            self.ident["adapters"][a["id"]] = a["adapter_sha256"]; self.ident["labels"][spec["label"] + "@" + a["id"][:12]] = a["id"]
        self.model = self.peft or model
        self.model.eval(); self.reset_base()

    def identity(self): return self.ident

    def state(self): return self._state

    def reset_base(self):
        if self.peft is not None: self.peft.base_model.disable_adapter_layers()
        self._state = "base"

    def _select(self, adapter_id):
        if adapter_id is None: return self.reset_base()
        self.peft.set_adapter(self.names[adapter_id], inference_mode=True)
        self.peft.base_model.enable_adapter_layers()
        self._state = adapter_id

    def run(self, adapter_id, messages, params):
        import torch
        ids = _prompt_ids(self.tok, messages, self.kwargs)
        if ids.shape[1] > 2048: raise ValueError("prompt over the 2048 token plumbing cap")
        self._select(adapter_id)
        if params.get("fault") == "after_set_adapter": raise RuntimeError("injected fault after adapter selection")
        if params.get("score_text") is not None:
            tgt = self.tok(params["score_text"], add_special_tokens=False, return_tensors="pt")["input_ids"]
            full = torch.cat([ids, tgt], 1)
            with torch.no_grad(): lp = torch.log_softmax(self.model(input_ids=full).logits[0, ids.shape[1] - 1:-1].double(), -1)
            per = lp.gather(1, tgt[0].unsqueeze(1)).squeeze(1)
            return {"score": {"token_logprobs": [float(x) for x in per], "sum": float(per.sum()), "tokens": int(tgt.shape[1])}}
        n = max(1, min(int(params.get("max_tokens") or 64), 512))
        temp = float(params.get("temperature") or 0.0)
        gen = dict(max_new_tokens=n, do_sample=temp > 0, pad_token_id=self.tok.pad_token_id or self.tok.eos_token_id)
        if temp > 0:
            torch.manual_seed(int(params.get("seed") or 0)); gen.update(temperature=temp, top_p=float(params.get("top_p") or 1.0), top_k=int(params.get("top_k") or 50))
        with torch.no_grad(): out = self.model.generate(input_ids=ids, **gen)
        new = out[0, ids.shape[1]:]
        stop = new.numel() > 0 and int(new[-1]) in (self.tok.eos_token_id, self.tok.convert_tokens_to_ids("<|im_end|>"))
        return {"content": self.tok.decode(new, skip_special_tokens=True), "prompt_tokens": int(ids.shape[1]), "completion_tokens": int(new.numel()), "finish": "stop" if stop else "length"}


def serve_worker(spec):
    serving = Serving(PeftEngine(spec), allow_faults=bool(spec.get("allow_faults")))
    server = make_server(serving)
    Path(spec["ready"]).write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid(), "peak_rss_mib": peak_rss_mib(), "identity": serving.ident}), encoding="utf-8")
    server.serve_forever()


# ----------------------------------------------------------------------------------------------------------------------- parent side: measurement + admission wrapper
def host_sample(interval=0.5):
    class Mem(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
    class FT(ctypes.Structure): _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]
    m = Mem(); m.length = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)): raise OSError("RAM measurement failed")
    idle, kern, user = FT(), FT(), FT()
    def read():
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
        v = lambda f: (f.hi << 32) | f.lo
        return v(idle), v(kern) + v(user)
    i1, t1 = read(); time.sleep(interval); i2, t2 = read()
    obs = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10).stdout.lower()
    return {"at": time.time(), "ram_total_mib": m.total // MIB, "ram_available_mib": m.available // MIB, "cpu_logical": os.cpu_count(),
            "cpu_busy": round(max(0.0, min(1.0, 1 - (i2 - i1) / max(1, t2 - t1))), 3), "obs_running": '"obs64.exe"' in obs, "gpu": "not used: CUDA_VISIBLE_DEVICES empty"}


def cpu_plan(sample, ram_need_mib, want_threads=4, ram_reserve_mib=None):
    """Measured CPU/RAM demand check (never a GPU estimate). Threads are bounded by the idle cores observed now; workers also run below normal priority."""
    if ram_reserve_mib is None:
        try: ram_reserve_mib = int(json.loads((Path(__file__).resolve().parents[2] / "configs/local_profile.json").read_text(encoding="utf-8-sig"))["ram_reserve_mib"])
        except (OSError, ValueError, KeyError): ram_reserve_mib = 2048
    if sample["obs_running"]: raise Refused("interactive OBS profile excludes concurrent training", {"wake": "OBS (obs64.exe) is not running"})
    need = ram_need_mib + ram_reserve_mib
    if sample["ram_available_mib"] < need:
        raise Refused(f"host RAM available {sample['ram_available_mib']} MiB below demand {ram_need_mib} + reserve {ram_reserve_mib}", {"wake": f"ram_available_mib >= {need}"})
    free = sample["cpu_logical"] * (1 - sample["cpu_busy"])
    if free < 2.0: raise Refused(f"measured idle CPU {free:.2f} logical cores below the 2.0 floor (busy {sample['cpu_busy']})", {"wake": "idle logical cores >= 2.0 (cpu_busy <= %.2f)" % (1 - 2.0 / sample["cpu_logical"])})
    return {"threads": max(1, min(want_threads, int(free))), "idle_cores": round(free, 2), "ram_need_mib": ram_need_mib, "ram_reserve_mib": ram_reserve_mib, "priority": "below_normal"}


class Operation:
    """One owning process: canonical disk reservation + resource lease, released only after native effects are confirmed finished.
    store_root=None books the real canonical accounting; tests pass a fixture store. outcome 'unknown' keeps both holds UNCERTAIN (a child may still run)."""

    def __init__(self, op_key, demands, timeout_s, store_root=None, category="local_training"):
        self.op_key, self.demands, self.timeout_s, self.store_root, self.category = op_key, demands, timeout_s, store_root, category
        self.disk = self.lease = None; self.t0 = None

    def __enter__(self):
        from . import disk_admission as DA, resource_leases as RL
        self.disk = DA.reserve(self.store_root, self.op_key + ":disk", self.demands)
        try: self.lease = RL.reserve(self.store_root, self.op_key, 0, 0, self.timeout_s, category=self.category)
        except BaseException:
            DA.release(self.store_root, self.disk["rid"], "error"); raise
        self.t0 = time.monotonic()
        return self

    def close(self, outcome):
        from . import disk_admission as DA, resource_leases as RL
        active = time.monotonic() - self.t0
        RL.settle(self.store_root, self.lease["rid"], 0, 0, active, outcome)
        DA.release(self.store_root, self.disk["rid"], outcome)
        return round(active, 2)

    def __exit__(self, et, ev, tb):
        if self.lease is not None and not getattr(self, "closed", False): self.close("error" if et else "ok")
        return False


def child_env(root, threads):
    tmp = str(Path(root) / "tmp"); Path(tmp).mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
    env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, HF_HOME=tmp + "/hf", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="-1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               OMP_NUM_THREADS=str(threads), MKL_NUM_THREADS=str(threads), TOKENIZERS_PARALLELISM="false", XDG_CACHE_HOME=tmp + "/xdg")
    return env


def spawn(python, args, env, log):
    f = open(log, "ab")
    return subprocess.Popen([python, "-B", "-X", "utf8", "-I", str(Path(__file__).resolve())] + args, env=env, stdout=f, stderr=f, creationflags=BELOW_NORMAL | NO_WINDOW), f


def _demands(root, out_mib=64, tmp_mib=192, reg_mib=4):
    r = Path(root)
    return [{"path": str(r / "out"), "bytes": out_mib * MIB, "kind": "output"}, {"path": str(r / "tmp"), "bytes": tmp_mib * MIB, "kind": "temp"},
            {"path": str(r / "registry"), "bytes": reg_mib * MIB, "kind": "export"}]


def _get(url, timeout=60):
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as r: return json.loads(r.read())


def _post(url, body, timeout=600):
    import urllib.error, urllib.request
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")


def run_fixture(root, store_root=None, snapshot=SNAPSHOT, python=SOUP_PYTHON, lr=3e-3, rank=8, alpha=16, max_steps=48, seed=7, sample=None, want_threads=4, timeout_s=1700, op_key=None):
    """The whole controlled plumbing fixture under ONE owning process. Returns the report (also written to root/out/report.json). Raises Refused / RL.Refused / DiskRefused
    BEFORE any native work when admission fails (nothing is written); the exception carries the wake condition."""
    from . import m2_model as M, m2_workflow as W
    root = Path(root).resolve()
    sample = sample or host_sample()
    weights_bytes = sum(p.stat().st_size for p in Path(snapshot).glob("*.safetensors"))
    ram_need = int(weights_bytes * 2 * 1.5 / MIB)  # fp32 copy of bf16 weights x1.5 working overhead: an ESTIMATE; the measured peak is recorded in the report
    plan = cpu_plan(sample, ram_need, want_threads)
    op_key = op_key or "p09-adapter-fixture-" + root.name
    report = {"schema": "hive-p09-plumbing-report-v1", "scope": "plumbing_fixture", "useful_specialist_claim": False, "sample": sample, "plan": plan, "stages": {}}
    with Operation(op_key, _demands(root), timeout_s, store_root) as op:
        report["admission"] = {"disk_rid": op.disk["rid"], "lease_rid": op.lease["rid"], "disk_admission": op.disk["admission"], "owner_pid": os.getpid()}
        outcome, procs = "error", []
        try:
            (root / "out").mkdir(parents=True, exist_ok=True); (root / "registry").mkdir(parents=True, exist_ok=True)
            env, deadline = child_env(root, plan["threads"]), time.monotonic() + timeout_s - 120
            reg = MR.Registry(root / "registry")
            kwargs = {"add_generation_prompt": True, "enable_thinking": False}
            t = time.monotonic(); base = MR.base_identity(snapshot, "Qwen/Qwen3-0.6B", kwargs); reg.put(base)
            report["stages"]["base_identity"] = {"id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"], "wall_s": round(time.monotonic() - t, 2)}
            spec = {"snapshot": snapshot, "out": str(root / "out" / "train"), "threads": plan["threads"], "seed": seed, "lr": lr, "rank": rank, "alpha": alpha, "max_steps": max_steps,
                    "targets": ["q_proj", "k_proj", "v_proj", "o_proj"], "template_kwargs": kwargs, "messages": FIXTURE["messages"], "target": FIXTURE["target"]}
            (root / "out" / "train_spec.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
            t = time.monotonic(); proc, f = spawn(python, ["train", "--spec", str(root / "out" / "train_spec.json")], env, root / "out" / "train.log")
            procs.append(proc); report["stages"]["train_process"] = {"pid": proc.pid}
            try: rc = proc.wait(timeout=max(1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired: proc.kill(); proc.wait(); f.close(); raise RuntimeError("training exceeded its lease; its own process was stopped")
            f.close()
            tr = json.loads((root / "out" / "train" / "train_result.json").read_text(encoding="utf-8")) if rc == 0 else None
            report["stages"]["train"] = {"returncode": rc, "wall_s": round(time.monotonic() - t, 2), "result": tr}
            if tr is None: raise RuntimeError("trainer exited %s (see out/train.log)" % rc)
            adapter = MR.adapter_record(base, tr["adapter_files"], spec["targets"], rank, alpha, {"name": "peft", "optimizer": tr["optimizer"], "runtime": tr["runtime"]["packages"]},
                                        {"id": FIXTURE["id"], "kind": FIXTURE["data_kind"], "sha256": MR.digest(FIXTURE), "claim": FIXTURE["claim"]}, "plumbing_fixture", tr["runtime"]["sha256"],
                                        evidence={"steps": tr["step_count"], "status": tr["status"], "lora_tensors_changed": tr["lora_tensors_changed"], "base_weights_unchanged": tr["base_weights_unchanged"]})
            reg.put(adapter)
            report["stages"]["adapter"] = {"id": adapter["id"], "adapter_sha256": adapter["adapter_sha256"], "files": adapter["files"], "incumbent": reg.incumbent("p09-plumbing")}
            serve = {"snapshot": snapshot, "threads": plan["threads"], "template_kwargs": kwargs, "label": "qwen3-0.6b", "allow_faults": True, "ready": str(root / "out" / "ready.json"),
                     "expect": {k: base[k] for k in ("base_sha256", "tokenizer_sha256", "template_sha256")},
                     "adapters": [{"id": adapter["id"], "dir": str(root / "out" / "train" / "adapter"), "adapter_sha256": adapter["adapter_sha256"]}]}
            (root / "out" / "serve_spec.json").write_text(json.dumps(serve, indent=1), encoding="utf-8")
            t = time.monotonic(); sproc, sf = spawn(python, ["serve", "--spec", str(root / "out" / "serve_spec.json")], env, root / "out" / "serve.log")
            procs.append(sproc); report["stages"]["serve_process"] = {"pid": sproc.pid}
            try:
                while not (root / "out" / "ready.json").exists():
                    if sproc.poll() is not None or time.monotonic() > deadline: raise RuntimeError("server did not become ready (see out/serve.log)")
                    time.sleep(0.5)
                ready = json.loads((root / "out" / "ready.json").read_text(encoding="utf-8"))
                report["stages"]["serve"] = {"load_wall_s": round(time.monotonic() - t, 2), "port": ready["port"], "peak_rss_after_load_mib": ready["peak_rss_mib"]}
                report["stages"]["probes"] = probe_all(f"http://127.0.0.1:{ready['port']}", ready["identity"], base, adapter, reg, root, M, W)
                report["stages"]["serve"]["identity_after"] = _get(f"http://127.0.0.1:{ready['port']}/hive/identity")
            finally:
                if sproc.poll() is None: sproc.terminate()
                try: sproc.wait(timeout=60)
                except subprocess.TimeoutExpired: sproc.kill(); sproc.wait()
                sf.close()
                report["stages"]["serve"]["exit_code"] = sproc.returncode
            outcome = "ok"
        finally:
            report["owner_pid"], report["children_exited"] = os.getpid(), all(p.poll() is not None for p in procs)
            if not report["children_exited"]: outcome = "unknown"  # a native child may still run: keep both holds UNCERTAIN, never release on a guess
            report["active_s"] = op.close(outcome)
            op.closed = True
            (root / "out").mkdir(parents=True, exist_ok=True)
            (root / "out" / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    return report


def probe_all(url, ident, base, adapter, reg, root, M, W):
    """Ordinary HIVE requests (m2_model.Model, stub client against the loopback server) pinned to exact base/adapter identity, plus isolation and failure probes."""
    rt = ident["runtime_sha256"]
    bind_base, bind_ad = make_binding(base, None, rt), make_binding(base, adapter, rt)
    label = "qwen3-0.6b"
    def client(binding, model_id, tag):
        pol = W.load_policy(); pol["model"] = {"id": model_id, "endpoint": url + "/v1", "context": 4096, "adapter_binding": binding}
        pol["sampling"] = dict(pol["sampling"], temperature=0.0, top_p=1.0, top_k=1, max_tokens=24, repeat_penalty=1.0)
        pol.update(transport_retries=0, call_timeout_s=900, max_model_calls=1000, max_tokens_total=10**7)
        return M.Model(root / "out" / ("client-" + tag), stub=True, endpoint=url + "/v1", pol=pol)
    ids = {"base": (bind_base, label), "adapter": (bind_ad, label + "@" + adapter["id"][:12])}
    def ask(which, messages, tag):
        b, mid = ids[which]; r = client(b, mid, tag + "-" + which).call("p09_probe", messages, seed=1)
        return r
    out, results = {}, []
    for tag, which, msgs in (("fixture-base-1", "base", FIXTURE["messages"]), ("fixture-adapter-1", "adapter", FIXTURE["messages"]), ("fixture-base-2", "base", FIXTURE["messages"]),
                             ("fixture-adapter-2", "adapter", FIXTURE["messages"]), ("retention-base", "base", RETENTION), ("retention-adapter", "adapter", RETENTION)):
        r = ask(which, msgs, tag)
        results.append({"tag": tag, "which": which, "status": r["status"], "content": r["content"], "usage": r["usage"], "adapter_binding_verified": r.get("adapter_binding_verified"),
                        "cache_count_available": r["cache_count_available"], "hive_cache": r.get("hive_cache"), "hive_engine": r.get("hive_engine")})
    out["sequential"] = results
    by = {r["tag"]: r["content"] for r in results}
    out["base_restored_equal"] = by["fixture-base-1"] == by["fixture-base-2"]
    out["adapter_repeatable"] = by["fixture-adapter-1"] == by["fixture-adapter-2"]
    out["served_text_differs_base_vs_adapter"] = by["fixture-base-1"] != by["fixture-adapter-1"]
    out["adapter_matches_fixture_target"] = by["fixture-adapter-1"].strip() == FIXTURE["target"]
    sc = {}
    for which, (b, _) in ids.items():
        s, o = _post(url + "/hive/score", {"model": ids[which][1], "messages": FIXTURE["messages"], "text": FIXTURE["target"], "hive_binding": b}); sc[which] = {"http": s, **o}
    out["target_logprob"] = {w: v.get("hive_score", {}).get("sum") for w, v in sc.items()}
    out["effective_logit_change"] = out["target_logprob"]["adapter"] is not None and out["target_logprob"]["adapter"] != out["target_logprob"]["base"]
    import concurrent.futures as cf
    order = ["base", "adapter", "adapter", "base", "adapter", "base", "base", "adapter"]
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(8) as ex: conc = list(ex.map(lambda i: (order[i], ask(order[i], FIXTURE["messages"], f"conc{i}")), range(len(order))))
    out["concurrent"] = {"wall_s": round(time.monotonic() - t0, 2), "all_match_sequential": all(r["content"] == by["fixture-" + w + "-1"] for w, r in conc),
                         "lock_wait_s": [r["hive_engine"]["lock_wait_s"] for _, r in conc], "adapter_state_after": sorted({r["hive_engine"]["adapter_state_after"] for _, r in conc})}
    refusals = {}
    wrong = dict(bind_ad, adapter_sha256="0" * 64); refusals["wrong_adapter_sha256"] = _post(url + "/v1/chat/completions", {"model": ids["adapter"][1], "messages": FIXTURE["messages"], "hive_binding": wrong})[0]
    refusals["wrong_base"] = _post(url + "/v1/chat/completions", {"model": label, "messages": FIXTURE["messages"], "hive_binding": dict(bind_base, base_sha256="1" * 64)})[0]
    refusals["wrong_runtime"] = _post(url + "/v1/chat/completions", {"model": label, "messages": FIXTURE["messages"], "hive_binding": dict(bind_base, runtime_sha256="2" * 64)})[0]
    refusals["label_names_other_adapter"] = _post(url + "/v1/chat/completions", {"model": ids["adapter"][1], "messages": FIXTURE["messages"], "hive_binding": bind_base})[0]
    refusals["unpinned"] = _post(url + "/v1/chat/completions", {"model": label, "messages": FIXTURE["messages"]})[0]
    out["refusals_http"] = refusals
    fs, fo = _post(url + "/v1/chat/completions", {"model": ids["adapter"][1], "messages": FIXTURE["messages"], "hive_binding": bind_ad, "hive_fault": "after_set_adapter"})
    after = ask("base", FIXTURE["messages"], "after-fault")
    out["fault"] = {"http": fs, "reset_to_base": (fo.get("hive_engine") or {}).get("reset_to_base"), "state_after": (fo.get("hive_engine") or {}).get("adapter_state_after"),
                    "next_base_request_equals_earlier_base": after["content"] == by["fixture-base-1"]}
    reg.activate("p09-plumbing", adapter["id"], None, {"scope_ack": "plumbing_only", "probe": "fixture"})
    reg.restore("p09-plumbing", {"reason": "plumbing fixture complete: incumbent base restored"})
    out["registry"] = {"incumbent_after_restore": reg.incumbent("p09-plumbing"), "events": [e["event"] for e in reg.events()], "candidates": reg.candidates()}
    return out


# ----------------------------------------------------------------------------------------------------------------------- CLI
def scratch_run(op_key, path, mib, command, store_root=None):
    """Hold a measured canonical DISK reservation (no model lease) while `command` runs, then release only after it exited."""
    from . import disk_admission as DA
    p = Path(path).resolve()
    disk = DA.reserve(store_root, op_key, [{"path": str(p), "bytes": mib * MIB, "kind": "temp"}])
    rc = None
    try:
        (p / "tmp").mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, TEMP=str(p / "tmp"), TMP=str(p / "tmp"), TMPDIR=str(p / "tmp"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", HF_HUB_OFFLINE="1", CUDA_VISIBLE_DEVICES="-1")
        rc = subprocess.run(command, env=env).returncode
    finally:
        DA.release(store_root, disk["rid"], "unknown" if rc is None else "ok" if rc == 0 else "error")
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="adapter_runtime"); sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("train", "serve"): sub.add_parser(n).add_argument("--spec", required=True)
    f = sub.add_parser("fixture"); f.add_argument("--root", required=True); f.add_argument("--max-steps", type=int, default=48); f.add_argument("--lr", type=float, default=3e-3); f.add_argument("--dry", action="store_true")
    s = sub.add_parser("scratch-run"); s.add_argument("--op", required=True); s.add_argument("--path", required=True); s.add_argument("--mib", type=int, default=128); s.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("host")
    a = ap.parse_args(argv)
    if a.cmd == "train": res = train_worker(json.loads(Path(a.spec).read_text(encoding="utf-8"))); print(json.dumps({"status": res["status"], "steps": res["step_count"]})); return 0
    if a.cmd == "serve": serve_worker(json.loads(Path(a.spec).read_text(encoding="utf-8"))); return 0
    if a.cmd == "host":
        s0 = host_sample(); print(json.dumps({"sample": s0, "plan": cpu_plan(s0, 4500)}, indent=1)); return 0
    if a.cmd == "scratch-run":
        cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
        return scratch_run(a.op, a.path, a.mib, cmd)
    from . import resource_leases as RL
    try:
        if a.dry:
            s0 = host_sample(); print(json.dumps({"sample": s0, "plan": cpu_plan(s0, 4500)}, indent=1)); return 0
        rep = run_fixture(a.root, max_steps=a.max_steps, lr=a.lr)
        print(json.dumps({"status": "complete", "report": str(Path(a.root) / "out" / "report.json")})); return 0
    except (Refused, RL.Refused) as e:
        print(json.dumps({"status": "REFUSED", "type": type(e).__name__, "reason": str(e), "wake": getattr(e, "wake", None)}, indent=1, default=str)); return 3


if __name__ == "__main__":
    sys.exit(main())
