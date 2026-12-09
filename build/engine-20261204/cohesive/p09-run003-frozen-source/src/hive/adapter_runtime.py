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
  scratch-run  hold a measured disk reservation while a command (e.g. pytest with --basetemp) runs, inside a kill-on-close Job Object
  host         print the measured host sample and the CPU plan
  identity     print the runtime identity (package versions + engine hash) WITHOUT importing torch or touching CUDA or loading a model
  train/serve  worker entry points (soup env)
"""
from __future__ import annotations

import argparse, ctypes, hashlib, itertools, json, math, os, subprocess, sys, threading, time, uuid
from pathlib import Path

try:
    from . import model_registry as MR
except ImportError:  # run as a script by the worker interpreter
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from hive import model_registry as MR

SOUP_PYTHON = "D:/envs/soup-p02-gpu/Scripts/python.exe"
SNAPSHOT = "D:/hf-cache/hub/models--Qwen--Qwen3-0.6B/snapshots/c1899de289a04d12100db370d81485cdf75e47ca"
MODEL_ID = "Qwen/Qwen3-0.6B"
TEMPLATE_KWARGS = {"add_generation_prompt": True, "enable_thinking": False}
PACKAGES = ("torch", "transformers", "peft", "safetensors", "accelerate", "numpy")
BINDING_KEYS = MR.BINDING_KEYS
CHILD_CUDA_VISIBLE = "-1"
MIB = 1 << 20
BELOW_NORMAL, NO_WINDOW, CREATE_SUSPENDED = 0x00004000, 0x08000000, 0x00000004
MAX_BODY = 1 << 20
FIXTURE = {"id": "p09-plumbing-fixture-v1", "data_kind": "controlled_plumbing_fixture", "claim": "none: interface plumbing only, not learning evidence",
           "messages": [{"role": "user", "content": "P09 plumbing fixture. Reply with the marker only."}], "target": "P09-PLUMBING-MARKER-7"}
RETENTION = [{"role": "user", "content": "What is 2+2? Answer with one word."}]


class Refused(RuntimeError):
    """A physical-resource refusal (before any native work). `wake` states what must become true to retry."""
    def __init__(self, reason, wake=None): super().__init__(reason); self.wake = wake


# ----------------------------------------------------------------------------------------------------------------------- identity / binding
validate_binding = MR.validate_binding  # one definition (model_registry); m2_model.Model validates its pin through this name


def make_binding(base, adapter, runtime_sha256):
    """Pin one request to base record id + base + tokenizer + template + runtime + (adapter | none). `base`/`adapter` are registry records."""
    return validate_binding({"base_id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
                             "runtime_sha256": runtime_sha256, "adapter_id": adapter["id"] if adapter else None, "adapter_sha256": adapter["adapter_sha256"] if adapter else None})


def binding_mismatch(requested, served_constants, served_adapters):
    """Keys where the pin differs from what the server actually holds. served_adapters maps adapter_id -> adapter_sha256."""
    bad = [k for k in ("base_id", "base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256") if requested[k] != served_constants[k]]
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
    run(adapter_id|None, messages, params) -> {content, prompt_tokens, completion_tokens, finish[, state_during]}; reset_base(); state() -> 'base' | adapter_id | other (PHYSICAL
    state read from the model's LoRA layers, never a label the engine wrote itself); optional layers() -> {lora_layers, enabled}.
    identity() may carry `dispatch_label`: ONE generic model id that dispatches ANY exactly pinned base/adapter this engine holds (checkpoint-selected serving). The
    adapter-specific aliases in `labels` stay strict; a request on the generic label still needs a full validated binding."""

    def __init__(self, engine, allow_faults=False):
        self.engine, self.allow_faults = engine, allow_faults
        self.ident = engine.identity()
        self.lock, self.poisoned, self.count, self.last_key = threading.Lock(), None, 0, None

    def models(self):
        ids = list(self.ident["labels"]) + ([self.ident["dispatch_label"]] if self.ident.get("dispatch_label") else [])
        return {"object": "list", "data": [{"id": label, "object": "model"} for label in ids]}

    def info(self):
        layers = self.engine.layers() if hasattr(self.engine, "layers") else None
        return {"identity": {k: v for k, v in self.ident.items()}, "state": self.engine.state(), "layers": layers, "poisoned": self.poisoned, "requests": self.count, "peak_rss_mib": peak_rss_mib()}

    def _bound(self, body):
        """-> (binding, adapter_id, error(status, message)). Refuses unpinned or mismatched requests before any generation."""
        try: b = validate_binding(body.get("hive_binding"))
        except (ValueError, TypeError) as e: return None, None, (400, "request is not explicitly pinned: " + str(e))
        bad = binding_mismatch(b, self.ident, self.ident["adapters"])
        if bad: return None, None, (409, "binding mismatch: " + ",".join(bad))
        label = body.get("model")
        if self.ident.get("dispatch_label") and label == self.ident["dispatch_label"]: return b, b["adapter_id"], None  # generic label: the validated exact pin selects the adapter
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
                reset_ok = self.engine.state() == "base"  # PHYSICAL state (LoRA layers), so an unverifiable engine poisons instead of passing
            except Exception as e:
                reset_ok = False; failure = (failure or "") + f" | reset failed: {type(e).__name__}: {e}"
            if not reset_ok: self.poisoned = failure or "reset to base unverified"
            self.count += 1
            key = MR.digest({"b": b, "p": MR.digest(messages)})
            cache, self.last_key = cache_decision(self.last_key, key), key
        info = {"adapter_state_before": before, "adapter_state_during": (out or {}).get("state_during"), "adapter_state_after": "base" if reset_ok else "UNKNOWN",
                "lock_wait_s": round(wait, 4), "wall_s": round(time.monotonic() - t0, 4)}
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


STEP_NUMBERS = ("loss_before_update", "loss_after_update", "grad_norm", "update_l2")


def _finite_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def run_steps(step_fn, target, steps_path, *, max_steps=None, deadline_epoch=None, yield_flag=None, clock=time.time):
    """The trainer's stop logic, engine-free (tested without torch). `step_fn(step) -> {loss_before_update, loss_after_update, grad_norm, update_l2, greedy, wall_s}`.
    Every finished step is appended to `steps_path` and fsynced BEFORE the next one starts, so a yield, a kill or a crash keeps the per-step evidence. Stops, in order of
    checking: `yielded` (flag file exists), `lease_deadline` (the next step, estimated by the slowest step so far, would not finish before `deadline_epoch`), `diverged` (a
    non-finite loss/gradient/update: a failure guard, not a target), `criterion_met` (greedy output equals the target), `guard_reached` (only when a caller passed a finite
    `max_steps`). `max_steps=None` is criterion-or-lease-deadline only, so it needs a deadline: no deadline and no step cap would never stop. -> (steps, status)."""
    if max_steps is None and deadline_epoch is None: raise ValueError("max_steps=None needs a lease deadline: the loop would have no stop")
    path = Path(steps_path); path.parent.mkdir(parents=True, exist_ok=True)
    steps, status, slowest = [], "guard_reached", 0.0
    with open(path, "ab") as f:
        for step in (itertools.count(1) if max_steps is None else range(1, max_steps + 1)):
            if yield_flag and Path(yield_flag).exists(): status = "yielded"; break
            if deadline_epoch is not None and clock() + slowest >= deadline_epoch: status = "lease_deadline"; break
            rec = dict(step_fn(step), step=step)
            steps.append(rec)
            f.write(json.dumps(rec, sort_keys=True).encode("utf-8") + b"\n"); f.flush(); os.fsync(f.fileno())
            slowest = max(slowest, float(rec.get("wall_s") or 0.0))
            if not all(_finite_number(rec.get(k)) for k in STEP_NUMBERS): status = "diverged"; break
            if str(rec.get("greedy", "")).strip() == target: status = "criterion_met"; break
    return steps, status


def train_worker(spec):
    """One real LoRA fit of the controlled fixture on CPU. Steps continue only until the fixture's own greedy criterion holds, the lease deadline is reached, the loss/gradient
    goes non-finite, or a yield flag appears (`run_steps`; a finite `max_steps` is optional and never defaulted); the adapter is saved on EVERY stop so nothing is lost, and the
    caller refuses to register one unless the status is `criterion_met`. Every step's loss, gradient norm and parameter delta is recorded as DIAGNOSTIC evidence (and fsynced
    per step to steps.jsonl). A falling loss is not a specialist claim."""
    import torch
    from peft import LoraConfig, get_peft_model
    t0, out = time.monotonic(), Path(spec["out"]); out.mkdir(parents=True, exist_ok=True)
    if MR.base_identity(spec["snapshot"], spec["model_id"], spec["template_kwargs"], spec.get("revision"))["id"] != spec["expect"]["id"]:
        raise RuntimeError("training base physical identity differs from the registered base record")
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
    def do_step(step):
        ts = time.monotonic(); peft.train(); opt.zero_grad()
        loss = peft(input_ids=ids, labels=labels).loss
        loss.backward()
        gnorm = float(torch.sqrt(sum((p.grad.detach() ** 2).sum() for p in params.values() if p.grad is not None)))
        rec = {"loss_before_update": float(loss), "grad_norm": gnorm}
        if not (math.isfinite(rec["loss_before_update"]) and math.isfinite(gnorm)):  # never step on a non-finite loss/gradient: the weights keep their last finite values
            return dict(rec, loss_after_update=None, update_l2=None, greedy="", skipped_update=True, wall_s=round(time.monotonic() - ts, 2))
        prev = {n: p.detach().clone() for n, p in params.items()}
        opt.step()
        delta = float(torch.sqrt(sum(((params[n].detach() - prev[n]) ** 2).sum() for n in params)))
        peft.eval()
        with torch.no_grad(): after = float(peft(input_ids=ids, labels=labels).loss)
        text = _greedy(peft, tok, prompt, len(target) + 2)
        return dict(rec, loss_after_update=after, update_l2=delta, greedy=text, wall_s=round(time.monotonic() - ts, 2))
    steps, status = run_steps(do_step, spec["target"], out / "steps.jsonl", max_steps=spec.get("max_steps"), deadline_epoch=spec.get("deadline_epoch"), yield_flag=out.parent / "yield.flag")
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
    res = {"schema": "hive-p09-train-result-v2", "status": status, "steps": steps, "step_count": len(steps), "criterion": "greedy fixture output equals target (fixture-only, not a quality metric)",
           "max_steps": spec.get("max_steps"), "deadline_epoch": spec.get("deadline_epoch"), "steps_file": str(out / "steps.jsonl"),
           "base_greedy_before": base_text, "final_greedy": steps[-1]["greedy"] if steps else None, "target": spec["target"],
           "trainable_params": sum(p.numel() for p in params.values()), "lora_tensors": len(params), "lora_tensors_changed": sum(1 for v in changed.values() if v > 0),
           "lora_B_tensors_changed": sum(1 for n, v in changed.items() if ".lora_B." in n and v > 0), "total_param_delta_l2": float(sum(v * v for v in changed.values()) ** 0.5),
           "base_state_digest_before": plain_before, "base_state_digest_after": base_after, "base_weights_unchanged": plain_before == base_after,
           "saved_tensors_equal_live": saved_matches, "adapter_files": files, "adapter_sha256": MR.digest(sorted(files, key=lambda f: f["name"])),
           "optimizer": {"name": "AdamW", "lr": spec["lr"], "weight_decay": 0.0, "seed": spec["seed"]}, "lora": {"r": spec["rank"], "alpha": spec["alpha"], "targets": spec["targets"], "dropout": 0.0},
           "threads": spec["threads"], "cuda_available": torch.cuda.is_available(), "peak_rss_mib": peak_rss_mib(), "wall_s": round(time.monotonic() - t0, 2), "runtime": ident}
    (out / "train_result.json").write_text(json.dumps(res, indent=1, sort_keys=True), encoding="utf-8")
    return res


def lora_layer_state(modules, names):
    """PHYSICAL adapter state from PEFT LoRA layers (any object with `lora_A`, `disable_adapters`, `active_adapters`): 'base' only when layers exist and EVERY one is
    disabled; the adapter id when all enabled layers have exactly that one adapter active; 'mixed:...' otherwise; 'unverifiable' with no LoRA layer at all.
    `names` maps PEFT adapter name -> adapter id."""
    enabled, layers = set(), 0
    for m in modules:
        if not (hasattr(m, "lora_A") and hasattr(m, "disable_adapters")): continue
        layers += 1
        if m.disable_adapters: continue
        act = getattr(m, "active_adapters", None)
        enabled.update(act if isinstance(act, (list, tuple)) else [act])
    if layers == 0: return "unverifiable"
    if not enabled: return "base"
    if len(enabled) == 1 and next(iter(enabled)) in names: return names[next(iter(enabled))]
    return "mixed:" + ",".join(sorted(str(x) for x in enabled))


class PeftEngine:
    def __init__(self, spec):
        from peft import PeftModel
        expect = spec["expect"]
        # PHYSICAL base identity is recomputed here from the snapshot (weights, full tokenizer files incl. tokenizer_config/generation_config, template + render kwargs,
        # config); the whole record id must equal the registered one. Nothing but the id is taken from the spec.
        base = MR.base_identity(spec["snapshot"], spec["model_id"], spec["template_kwargs"], spec.get("revision"))
        if base["id"] != expect["id"]: raise RuntimeError("served base physical identity differs from the registered base record")
        self.tok, model = _load_base(spec["snapshot"], spec["threads"])
        self.kwargs, self.peft, self.names, self.by_name = spec["template_kwargs"], None, {}, {}
        loaded = getattr(self.tok, "chat_template", None)
        loaded_sha = MR.template_digest(loaded, self.kwargs) if isinstance(loaded, str) else None
        rt = runtime_identity()
        label = spec["label"]
        dispatch = spec.get("dispatch_label")
        if dispatch is not None and (not isinstance(dispatch, str) or not dispatch.strip() or dispatch == label or dispatch.startswith(label + "@")):
            raise ValueError("dispatch_label must be a distinct non-empty model id")
        self.ident = {"base_id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
                      "config_sha256": base["config_sha256"], "runtime_sha256": rt["sha256"], "loaded_template_sha256": loaded_sha, "loaded_template_matches": loaded_sha == base["template_sha256"],
                      "adapters": {}, "labels": {label: None}, "dispatch_label": dispatch, "runtime": rt}
        for a in spec["adapters"]:
            files = MR.file_entries(a["dir"], [p.name for p in Path(a["dir"]).iterdir() if p.is_file()])
            if MR.digest(sorted(files, key=lambda f: f["name"])) != a["adapter_sha256"]: raise RuntimeError("adapter artifact bytes differ from its registered identity: " + a["id"])
            name = "a" + a["id"][:16]
            if self.peft is None: self.peft = PeftModel.from_pretrained(model, a["dir"], adapter_name=name, is_trainable=False)
            else: self.peft.load_adapter(a["dir"], adapter_name=name, is_trainable=False)
            self.names[a["id"]] = name; self.by_name[name] = a["id"]
            self.ident["adapters"][a["id"]] = a["adapter_sha256"]; self.ident["labels"][label + "@" + a["id"][:12]] = a["id"]
        self.model = self.peft or model
        self.model.eval(); self.reset_base()

    def identity(self): return self.ident

    def state(self):
        """Physical: derived from the LoRA layers' own enabled/active state (a plain model with no adapter loaded is trivially base)."""
        return "base" if self.peft is None else lora_layer_state(self.model.modules(), self.by_name)

    def layers(self):
        if self.peft is None: return {"lora_layers": 0, "enabled": 0}
        mods = [m for m in self.model.modules() if hasattr(m, "lora_A") and hasattr(m, "disable_adapters")]
        return {"lora_layers": len(mods), "enabled": sum(1 for m in mods if not m.disable_adapters)}

    def reset_base(self):
        if self.peft is not None: self.peft.base_model.disable_adapter_layers()

    def _select(self, adapter_id):
        if adapter_id is None: return self.reset_base()
        self.peft.set_adapter(self.names[adapter_id], inference_mode=True)
        self.peft.base_model.enable_adapter_layers()

    def run(self, adapter_id, messages, params):
        import torch
        ids = _prompt_ids(self.tok, messages, self.kwargs)
        if ids.shape[1] > 2048: raise ValueError("prompt over the 2048 token plumbing cap")
        self._select(adapter_id)
        during = self.state()  # the physical state this request actually runs under
        if params.get("fault") == "after_set_adapter": raise RuntimeError("injected fault after adapter selection")
        if params.get("score_text") is not None:
            tgt = self.tok(params["score_text"], add_special_tokens=False, return_tensors="pt")["input_ids"]
            full = torch.cat([ids, tgt], 1)
            with torch.no_grad(): lp = torch.log_softmax(self.model(input_ids=full).logits[0, ids.shape[1] - 1:-1].double(), -1)
            per = lp.gather(1, tgt[0].unsqueeze(1)).squeeze(1)
            return {"score": {"token_logprobs": [float(x) for x in per], "sum": float(per.sum()), "tokens": int(tgt.shape[1])}, "state_during": during}
        n = max(1, min(int(params.get("max_tokens") or 64), 512))
        temp = float(params.get("temperature") or 0.0)
        gen = dict(max_new_tokens=n, do_sample=temp > 0, pad_token_id=self.tok.pad_token_id or self.tok.eos_token_id)
        if temp > 0:
            torch.manual_seed(int(params.get("seed") or 0)); gen.update(temperature=temp, top_p=float(params.get("top_p") or 1.0), top_k=int(params.get("top_k") or 50))
        with torch.no_grad(): out = self.model.generate(input_ids=ids, **gen)
        new = out[0, ids.shape[1]:]
        stop = new.numel() > 0 and int(new[-1]) in (self.tok.eos_token_id, self.tok.convert_tokens_to_ids("<|im_end|>"))
        return {"content": self.tok.decode(new, skip_special_tokens=True), "prompt_tokens": int(ids.shape[1]), "completion_tokens": int(new.numel()), "finish": "stop" if stop else "length", "state_during": during}


def serve_worker(spec):
    port = spec.get("port", 0)
    if type(port) is not int or not 0 <= port <= 65535: raise ValueError("server port must be an integer 0-65535 (0 = any free loopback port)")
    serving = Serving(PeftEngine(spec), allow_faults=bool(spec.get("allow_faults")))
    server = make_server(serving, port=port)
    Path(spec["ready"]).write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid(), "peak_rss_mib": peak_rss_mib(), "identity": serving.ident}), encoding="utf-8")
    server.serve_forever()


# ----------------------------------------------------------------------------------------------------------------------- parent side: measurement + admission wrapper
def _mem():
    class Mem(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
    m = Mem(); m.length = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)): raise OSError("RAM measurement failed")
    return m


def quick_sample():
    """RAM + OBS only (no CPU interval): what the periodic yield monitor reads. Raises when OBS/RAM cannot be measured (the monitor then fails CLOSED)."""
    m = _mem()
    obs = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10, check=True).stdout.lower()
    return {"at": time.time(), "ram_total_mib": m.total // MIB, "ram_available_mib": m.available // MIB, "obs_running": '"obs64.exe"' in obs}


def gpu_observation():
    """Observed GPU memory (nvidia-smi query only; never initializes CUDA in this process). {used_mib,total_mib} or {error}."""
    try:
        raw = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, check=True, timeout=10).stdout.strip().splitlines()
        used, total = [int(x.strip()) for x in raw[0].split(",")]
        return {"used_mib": used, "total_mib": total, "at": time.time()}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e: return {"error": f"{type(e).__name__}: {e}", "at": time.time()}


def host_sample(interval=0.5):
    from .local_profile import cpu_sample  # one CPU sampler for the whole engine
    c = cpu_sample(interval)
    q = quick_sample()
    return {**q, "cpu_logical": c["cpu_logical"], "cpu_idle_cores": round(c["cpu_idle_cores"], 3),
            "cpu_busy": round(max(0.0, min(1.0, 1 - c["cpu_idle_cores"] / c["cpu_logical"])), 3),
            "gpu": f"not used by this run: children get CUDA_VISIBLE_DEVICES={CHILD_CUDA_VISIBLE}", "gpu_observed": gpu_observation()}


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


def _resume_process(p):
    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.argtypes, nt.NtResumeProcess.restype = [ctypes.c_void_p], ctypes.c_long
    if nt.NtResumeProcess(ctypes.c_void_p(int(p._handle))) != 0: raise OSError("could not resume the suspended child")


def worker_argv(python, args):
    return [python, "-B", "-X", "utf8", "-I", str(Path(__file__).resolve())] + list(args)


class ChildJob:
    """ONE Windows Job Object (existing repo helper experiment_compare._new_job: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, no breakaway) for every child of one operation.
    Each child is created SUSPENDED, assigned to the job, its identity (pid + start token + argv digest + CUDA env) appended to the evidence file, and only then resumed, so it
    executes nothing outside the job and descendants inherit membership. Closing the handle (explicitly, or by the OS when the owner dies) kills the whole tree: owner death
    means child death. Fails closed (OSError, child killed and never run) when assignment fails. Windows only."""
    def __init__(self, evidence_path=None):
        if os.name != "nt": raise OSError("kill-on-close job objects need Windows: refusing to spawn unconfined children")
        from .experiment_compare import _new_job
        self._assign, self._close = _new_job()
        self.evidence_path, self.records_, self._procs, self.closed, self._lock = evidence_path, [], [], False, threading.Lock()

    def _evidence(self, rec):
        if not self.evidence_path: return
        path = Path(self.evidence_path); path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as f:
            f.write(MR.canonical(rec) + b"\n"); f.flush(); os.fsync(f.fileno())

    def start(self, argv, env, log=None, role="child"):
        """-> (proc, logfile|None). log: a path (append), subprocess.PIPE (stdout+stderr piped), or None (inherit)."""
        from .storage import _start_token
        with self._lock:
            if self.closed: raise OSError("job object already closed: no new children")
            f = open(log, "ab") if isinstance(log, (str, os.PathLike)) else None
            piped = isinstance(log, int) and log == subprocess.PIPE
            p, rec = None, {"role": role, "argv_sha256": MR.digest([str(x) for x in argv]), "env_CUDA_VISIBLE_DEVICES": (env or {}).get("CUDA_VISIBLE_DEVICES"), "created_suspended": True, "at": time.time()}
            try:
                out = f if f else (subprocess.PIPE if piped else None)
                p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT if out is not None else None,
                                     creationflags=BELOW_NORMAL | NO_WINDOW | CREATE_SUSPENDED)
                rec.update(pid=p.pid, start_token=_start_token(p.pid))
                if not self._assign(p): raise OSError("child could not be assigned to the job object; it never ran")
                rec["job_assigned_before_resume"] = True
                self._evidence(dict(rec, event="assigned"))   # identity on disk BEFORE the child executes one instruction
                _resume_process(p)
                rec["resumed"] = True
                self.records_.append(rec); self._procs.append(p)
                return p, f
            except BaseException as e:
                if p is not None:
                    p.kill(); p.wait()
                if f: f.close()
                try: self._evidence(dict(rec, event="refused", error=f"{type(e).__name__}: {e}"))
                except OSError: pass
                raise

    def kill(self):
        """Close the job handle: the OS kills every process in it, descendants included. Idempotent; safe from the yield-monitor thread."""
        with self._lock:
            if not self.closed:
                self.closed = True; self._close()

    def confirm_exited(self, timeout=60):
        """Kill, then wait for every direct child; records each exit code. True only when all exited (descendants die with the job)."""
        self.kill()
        for p, rec in zip(self._procs, self.records_):
            try: rec["exit_code"] = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired: rec.setdefault("exit_code", None)
        return all(r.get("exit_code") is not None for r in self.records_)

    def records(self): return [dict(r) for r in self.records_]


class YieldMonitor:
    """Periodic OBS/RAM yield control for a running operation. `start()` takes a first sample at once, then a daemon thread samples every `interval` s. OBS appearing, RAM
    available below the reserve floor, OR an unmeasurable host (sampler error: fail closed) writes `yield.flag` (which the trainer polls every step), calls `on_yield`
    (the owner kills its job) and stays recorded. The report states samples/failures, so an absent or failing monitor is visible, never silently claimed.
    `deadline` (a time.monotonic() value derived from the owner's lease) is a WATCHDOG on the same thread: at that instant it trips `lease_deadline` and kills the job, whatever
    the main thread is doing (a hung probe, a request that never answers). The wait is cut short for it, so a slow sampler cannot delay it by more than its own call."""
    def __init__(self, flag_path, ram_floor_mib, interval=5.0, sampler=None, on_yield=None, deadline=None):
        self.flag, self.floor, self.interval, self.sampler, self.on_yield, self.deadline = Path(flag_path), ram_floor_mib, interval, sampler or quick_sample, on_yield, deadline
        self.samples = self.failures = 0; self.triggered = self.last = self.started_at = None
        self._stop, self._thread = threading.Event(), None

    def _trip(self, reason):
        if self.triggered: return
        self.triggered = {"reason": reason, "at": time.time()}
        try:
            self.flag.parent.mkdir(parents=True, exist_ok=True); self.flag.write_text(json.dumps(self.triggered), encoding="utf-8")
        except OSError as e: self.triggered["flag_write_error"] = str(e)
        if self.on_yield: self.on_yield(reason)

    def check(self):
        if self.deadline is not None and time.monotonic() >= self.deadline: return self._trip("lease_deadline")  # first: the watchdog never waits on a sampler
        try: s = self.sampler()
        except Exception as e:  # fail closed: an unmeasurable host is a reason to stop, not to keep claiming the monitor works
            self.failures += 1; return self._trip(f"monitor_failed: {type(e).__name__}: {e}")
        self.samples += 1; self.last = s
        if s.get("obs_running"): self._trip("obs_running")
        elif s["ram_available_mib"] < self.floor: self._trip(f"ram_available_mib {s['ram_available_mib']} below floor {self.floor}")

    def start(self):
        self.started_at = time.time(); self.check()
        def loop():
            while not self.triggered:
                wait = self.interval if self.deadline is None else max(0.0, min(self.interval, self.deadline - time.monotonic()))
                if self._stop.wait(wait): return
                self.check()
        self._thread = threading.Thread(target=loop, daemon=True, name="p09-yield-monitor"); self._thread.start()
        return self

    def halt(self):
        """Stop sampling at once (no join): the work is over, so nothing may trip a spurious yield between its end and the confirmed exit."""
        self._stop.set()

    def stop(self):
        self._stop.set()
        if self._thread: self._thread.join(timeout=self.interval + 15)
        return {"monitor": "active" if self.samples else "absent", "interval_s": self.interval, "ram_floor_mib": self.floor, "samples": self.samples, "failures": self.failures,
                "triggered": self.triggered, "flag": str(self.flag), "first_sample_at": self.started_at, "last_sample": self.last, "watchdog_armed": self.deadline is not None}


class Operation:
    """One owning process: canonical disk reservation + resource lease + ONE kill-on-close job for its children, released only after every child has exited.
    The lease holds `hold_model` (exactly "peft:" + base record id) with occupancy 'until_completion': an `unknown` outcome, owner death or expiry keeps the physical slot
    occupied (UNKNOWN, still live for admission) until a positive owner response; the disk record stays UNCERTAIN. store_root=None books the real canonical accounting;
    tests pass a fixture store. `physical_demand` ({device, ram_mib, cpu_threads}) is passed to the lease when given."""

    def __init__(self, op_key, demands, timeout_s, store_root=None, category="local_training", hold_model=None, physical_demand=None, evidence_path=None):
        if not (isinstance(hold_model, str) and hold_model.startswith("peft:") and MR.is_sha256(hold_model[5:])): raise ValueError('operation needs hold_model "peft:" + base record id')
        self.op_key, self.demands, self.timeout_s, self.store_root, self.category = op_key, demands, timeout_s, store_root, category
        self.hold_model, self.physical_demand, self.evidence_path = hold_model, physical_demand, evidence_path
        self.disk = self.lease = self.job = None; self.t0 = None; self.closed = False; self.active_s = None; self.problems, self.joined_settled = [], []

    def __enter__(self):
        from . import disk_admission as DA, resource_leases as RL
        disk = DA.reserve(self.store_root, self.op_key + ":disk", self.demands)
        if disk.get("reused"): raise RL.Refused(f"operation key {self.op_key!r} already holds a live disk reservation {disk['rid']}: never joined or released by a second entry; use a fresh operation key")
        self.disk = disk
        try:
            extra = {"physical_demand": self.physical_demand} if self.physical_demand else {}
            lease = RL.reserve(self.store_root, self.op_key, 0, 0, self.timeout_s, category=self.category, hold_model=self.hold_model, **extra)
            # RL.reserve hands back an EARLIER reservation for the same key (reused=True: RESERVED, SETTLED or UNKNOWN). That lease is dead or another run's: native children must never
            # run under it, and it is not ours to settle. Only a fresh RESERVED lease of this call is accepted.
            if lease.get("reused") or lease.get("state") != "RESERVED":
                raise RL.Refused(f"operation key {self.op_key!r} already has a {lease.get('state')} lease {lease.get('rid')} (reused): a reused reservation is never dispatched on; use a fresh operation key")
            self.lease = lease
            self.job = ChildJob(self.evidence_path)
        except BaseException:
            if self.lease is not None: RL.settle(self.store_root, self.lease["rid"], 0, 0, 0.0, "error")  # nothing was spawned: no child can be running
            DA.release(self.store_root, self.disk["rid"], "error"); raise
        self.t0 = time.monotonic()
        return self

    def _settle_joined(self):
        """After every job child is confirmed gone: settle this process's OWN joined requests (occupancy_parent == this lease; RESERVED or UNKNOWN, e.g. a timed-out gated request whose
        server the job has now killed) at their FULL charge through resource_leases.settle, so the parent can settle. Only leases whose recorded owner is this very process (pid + start
        token) and whose held model is this operation's are touched; a foreign joined child raises RL.Refused and is never settled here. Writes nothing but through RL.settle."""
        from . import resource_leases as RL
        from .storage import _start_token
        parent = self.lease["rid"]
        s, owned, k = RL._anchor(self.store_root, parent.startswith("rf-"))
        try: rows = [s.get(k.LEASE + rid) for rid in s.get(k.IDX, [])]
        finally: RL._release(s, owned)
        me, done = (os.getpid(), _start_token(os.getpid())), []
        for l in rows:
            if not l or l.get("occupancy_parent") != parent or l["state"] not in ("RESERVED", "UNKNOWN"): continue
            if (l.get("pid"), l.get("token")) != me or l.get("occupancy_model") != self.hold_model:
                raise RL.Refused(f"joined request {l['rid']} is not this operation's own (owner pid {l.get('pid')}): it is not settled here")
            RL.settle(self.store_root, l["rid"], l["in"], l["out"], l["timeout_s"], "error")  # the server is gone: nothing can still run; charge the whole reservation
            done.append({"rid": l["rid"], "was": l["state"], "charged": {"in": l["in"], "out": l["out"], "active_s": l["timeout_s"]}})
        self.joined_settled = done
        return done

    def _settle_parent(self, outcome):
        from . import resource_leases as RL
        rid = self.lease["rid"]
        if outcome != "unknown":
            try:
                RL.settle(self.store_root, rid, 0, 0, self.active_s, "error" if outcome == "timeout" else outcome)  # 'timeout' would hold the slot; exits are confirmed
                return outcome
            except RL.Refused as e:
                self.problems.append(f"parent settle refused: {e}")
        RL.settle(self.store_root, rid, 0, 0, self.active_s, "unknown")  # keep the slot held and the full charge: never free what could not be proven gone
        return "unknown"

    def close(self, outcome, finalize=None):
        """Kill the job and confirm every child exited; compute active_s; settle this process's own joined requests; call `finalize({exited, active_s, outcome, joined_children,
        joined_error})` (the final report is written there, ATOMICALLY, while the disk reservation is still held and the lease is still RESERVED); settle the lease with exactly that
        active_s; and release the disk in a `finally`, so a failing finalizer or settle can never strand the reservation. Unconfirmed exits, a foreign joined request or a refused
        settle make the outcome 'unknown' (lease UNKNOWN + slot held, disk UNCERTAIN). A finalizer failure settles 'error' and is re-raised AFTER the release. Runs once."""
        from . import disk_admission as DA
        if self.closed: return self.active_s
        self.closed = True
        final, failure = "unknown", None  # anything unexpected before a proven state keeps everything held
        try:
            exited = self.job.confirm_exited()
            final = outcome if exited else "unknown"
            self.active_s = round(time.monotonic() - self.t0, 2)
            joined, joined_error = [], None
            if exited:
                try: joined = self._settle_joined()
                except Exception as e:  # RL.Refused (foreign child) or any store error: the parent must not settle positively
                    joined_error = f"{type(e).__name__}: {e}"; final = "unknown"; self.problems.append("joined settle: " + joined_error)
            if finalize is not None:
                try: finalize({"exited": exited, "active_s": self.active_s, "outcome": final, "joined_children": joined, "joined_error": joined_error})
                except BaseException as e:
                    failure = e
                    if final != "unknown": final = "error"
            try: final = self._settle_parent(final)
            except BaseException: final = "unknown"; raise  # lease state unproven: hold the bytes too
        finally:
            DA.release(self.store_root, self.disk["rid"], final)
        if failure is not None: raise failure
        return self.active_s

    def __exit__(self, et, ev, tb):
        if self.lease is not None and not self.closed: self.close("error" if et else "ok")
        return False


def child_env(root, threads):
    tmp = str(Path(root) / "tmp"); Path(tmp).mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
    env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, HF_HOME=tmp + "/hf", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES=CHILD_CUDA_VISIBLE, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
               OMP_NUM_THREADS=str(threads), MKL_NUM_THREADS=str(threads), TOKENIZERS_PARALLELISM="false", XDG_CACHE_HOME=tmp + "/xdg")
    return env


def _netstat_listeners(port):
    """-> [(local address, pid)] for every LISTENING TCP socket (IPv4 and IPv6, any bind address) on `port`, from `netstat -ano`. Raises when it cannot be read (fail closed)."""
    raw = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=30, check=True).stdout
    rows = []
    for line in raw.splitlines():
        p = line.split()
        if len(p) >= 5 and p[0] == "TCP" and p[3] == "LISTENING" and p[1].rsplit(":", 1)[-1] == str(port): rows.append((p[1], int(p[4])))
    return rows


def _process_parents():
    """{pid: parent pid} from a Toolhelp32 snapshot (ctypes; no extra package)."""
    from ctypes import wintypes as w
    class PE(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD), ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", w.DWORD), ("cntThreads", w.DWORD),
                    ("th32ParentProcessID", w.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", w.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype, k.CreateToolhelp32Snapshot.argtypes = ctypes.c_void_p, [w.DWORD, w.DWORD]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PE)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    snap = k.CreateToolhelp32Snapshot(2, 0)
    if snap is None or snap == ctypes.c_void_p(-1).value: raise OSError("process snapshot failed")
    try:
        e = PE(); e.dwSize = ctypes.sizeof(e); out = {}
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = e.th32ParentProcessID; ok = k.Process32NextW(snap, ctypes.byref(e))
        return out
    finally: k.CloseHandle(snap)


def owned_listener(port, owner_pid, owner_token, ready_pid=None, *, listeners=None, parents=None, token_of=None):
    """Per-run proof that EVERY TCP listener on loopback `port` belongs to this run's own server child: its pid is `owner_pid` (the spawned child, whose creation token must still be
    `owner_token`) or a descendant of it (a venv launcher may spawn the real interpreter), and, when given, the listening pid is the one the server reported in its ready file
    (`ready_pid`). Any other listener on the port (a same-user impostor, an earlier process that kept the fixed port, a second socket) fails the proof. Observation only: it never
    signals, kills or connects to anything. -> {ok, reason?, port, owner_pid, owner_token, ready_pid, listeners:[{addr, pid, token, chain, owned}]}. Fails closed on any read error."""
    from .storage import _start_token
    rec = {"ok": False, "port": port, "owner_pid": owner_pid, "owner_token": owner_token, "ready_pid": ready_pid, "listeners": [], "at": time.time()}
    try:
        rows = _netstat_listeners(port) if listeners is None else list(listeners)
        parents = _process_parents() if parents is None else parents
        token_of = token_of or _start_token
    except Exception as e:
        return dict(rec, reason=f"listener ownership unreadable: {type(e).__name__}: {e}")
    if token_of(owner_pid) != owner_token: return dict(rec, reason="the spawned server child is not the process recorded for this run (pid/start token)")
    for addr, pid in rows:
        chain, cur = [pid], pid
        while cur != owner_pid and cur in parents and len(chain) < 16 and parents[cur] not in chain: cur = parents[cur]; chain.append(cur)
        token = token_of(pid)
        owned = cur == owner_pid and token is not None and (pid == owner_pid or int(token) >= int(owner_token))  # a descendant was created after its ancestor
        rec["listeners"].append({"addr": addr, "pid": pid, "token": token, "chain": chain, "owned": owned})
    if not rec["listeners"]: return dict(rec, reason=f"nothing is listening on port {port}")
    if not all(x["owned"] for x in rec["listeners"]): return dict(rec, reason=f"a listener on port {port} is not this run's server: " + str([x["pid"] for x in rec["listeners"] if not x["owned"]]))
    if ready_pid is not None and ready_pid not in [x["pid"] for x in rec["listeners"]]: return dict(rec, reason="the server's own reported pid is not the listening process")
    return dict(rec, ok=True)


def _atomic_write_json(path, obj):
    """tmp file + fsync + os.replace in the same directory: a reader sees the old file or the whole new one, never a torso."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(json.dumps(obj, indent=1, sort_keys=True, default=str).encode("utf-8")); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def _tail(path, n=2000):
    try: return Path(path).read_bytes()[-n:].decode("utf-8", "replace")
    except OSError as e: return f"unreadable: {e}"


def _guard(fn, *a):
    """Run a measurement; a failure becomes {'error': ...} in the report instead of losing it."""
    try: return fn(*a)
    except Exception as e: return {"error": f"{type(e).__name__}: {e}"}


def run_identity(python=SOUP_PYTHON, timeout=60):
    """Runtime identity of the PINNED training environment, from a short job-confined `-B -X utf8 -I adapter_runtime.py identity` subprocess with CUDA_VISIBLE_DEVICES=-1.
    The command imports no torch, initializes no CUDA, loads no model and writes no file. -> identity dict, or {"error": ...} (never raises)."""
    if not Path(python).is_file(): return {"error": f"training interpreter missing: {python}"}
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
    env.update(CUDA_VISIBLE_DEVICES=CHILD_CUDA_VISIBLE, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    job = None
    try:
        job = ChildJob()
        p, _ = job.start(worker_argv(python, ["identity"]), env, subprocess.PIPE, "identity")
        try: out, _e = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            job.kill(); p.communicate(); return {"error": f"identity command exceeded {timeout}s"}
        if p.returncode != 0: return {"error": f"identity command exited {p.returncode}", "output": out.decode("utf-8", "replace")[-400:]}
        ident = json.loads(out.decode("utf-8"))
        body = {k: v for k, v in ident.items() if k != "sha256"}
        if ident.get("sha256") != MR.digest(body) or not isinstance(ident.get("packages"), dict): return {"error": "identity output failed its own digest check"}
        return dict(ident, python_path=str(python))
    except (OSError, ValueError) as e: return {"error": f"{type(e).__name__}: {e}"}
    finally:
        if job: job.confirm_exited(10)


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


DISPATCH_LABEL = "hive/qwen3-0.6b-peft"
RAM_FACTOR = 1.75  # training peaked at 4223 MiB RSS vs a 4300 MiB estimate (1.5x): a 77 MiB margin was too thin; the measured peak is still recorded in the report


TRAIN_SAVE_GRACE_S = 30  # the parent's backstop kill waits this long (at most half the margin) past the trainer's own lease deadline so it can save; the trainer stops itself first


def _raise_for_monitor(monitor):
    """The monitor tripped: OBS/RAM yield = a Refused with its wake; the lease watchdog (or a failed sampler) = a plain failure. Called only when monitor.triggered is set."""
    reason = monitor.triggered["reason"]
    if reason == "lease_deadline": raise RuntimeError("the lease deadline watchdog terminated the owned job (lease_deadline): the run did not finish inside its own reservation")
    if reason == "obs_running" or reason.startswith("ram_available_mib"): raise Refused("yield to the host monitor: " + reason, {"wake": "OBS closed and host RAM above the reserve"})
    raise RuntimeError("the host monitor stopped the run: " + reason)


def run_fixture(root, store_root=None, snapshot=SNAPSHOT, python=SOUP_PYTHON, lr=3e-3, rank=8, alpha=16, max_steps=None, seed=7, sample=None, want_threads=4, timeout_s=1700, op_key=None,
                port=0, monitor_interval=5.0, gated_probe=None, margin_s=120, monitor_sampler=None):
    """The whole controlled plumbing fixture under ONE owning process. Returns the report (written ATOMICALLY to root/out/report.json). Raises Refused / RL.Refused / DiskRefused
    BEFORE any native work when admission fails (nothing is written; the exception carries the wake condition). Every child lives in the operation's kill-on-close job.
    * No step target is invented: `max_steps=None` trains to the fixture's own greedy criterion or the lease-derived deadline (the lease's reserved active_s minus `margin_s`, which
      keeps room for the server load and probes); a finite max_steps is an explicit caller guard. An adapter is built only from a `criterion_met` training.
    * `op_key` defaults to a fresh nonce; a reused or non-RESERVED lease and a non-empty root/out are refused (a rerun never runs under a dead lease or over earlier evidence).
    * The report is finalized INSIDE Operation.close (children confirmed gone, active_s computed, disk still held, lease still RESERVED); it carries `closing` (exited, active_s,
      outcome) but cannot, and does not, claim the final SETTLED/RELEASED states: the qualifier reads those from the canonical records afterwards.
    * The monitor thread is also a watchdog: at the lease deadline it kills the owned job even if the main thread is stuck in a probe.
    * `gated_probe` (optional) is called IN THIS PROCESS, after server ready and the stub probes, while the Operation and the server are alive:
      gated_probe(op=op, base=base, adapter=adapter, ready=ready, root=root, report=report) -> JSON-compatible result, recorded as report["stages"]["gated"]["result"] (an exception
      is recorded as ["error"] and fails the run). `op.lease["rid"]` is the occupancy_parent; `ready["port"]`/`ready["identity"]` name the server; `report` is the live report dict
      (read it; it is finalized later). This module makes no gate, selection, dispatch-config or approval write; the caller owns what it does there. The listener is re-proven
      to be this run's own server before and after the callback."""
    from . import m2_model as M, m2_workflow as W
    from .storage import _start_token
    root = Path(root).resolve()
    out = root / "out"
    if out.exists() and any(out.iterdir()):
        raise Refused(f"output directory is not empty: {out}", {"wake": "use a fresh root (or move the earlier run's out/ away): a rerun never overwrites evidence"})
    sample = sample or host_sample()
    kwargs = dict(TEMPLATE_KWARGS)
    base = MR.base_identity(snapshot, MODEL_ID, kwargs)  # read-only physical identity BEFORE any admission or write
    weights_bytes = sum(p.stat().st_size for p in Path(snapshot).glob("*.safetensors"))
    ram_need = int(weights_bytes * 2 * RAM_FACTOR / MIB)  # fp32 copy of bf16 weights x working overhead: an ESTIMATE; the measured peak is recorded in the report
    plan = cpu_plan(sample, ram_need, want_threads)
    demand = {"device": "cpu", "ram_mib": ram_need, "cpu_threads": plan["threads"]}
    op_key = op_key or f"p09-adapter-fixture-{root.name}-{uuid.uuid4().hex[:10]}"
    report = {"schema": "hive-p09-plumbing-report-v3", "scope": "plumbing_fixture", "useful_specialist_claim": False, "engine": {"sha256": MR.sha256_file(__file__)}, "sample": sample, "plan": plan,
              "training": {"max_steps": max_steps, "stop": "greedy fixture criterion or the lease-derived deadline" if max_steps is None else f"criterion, deadline or the caller's guard of {max_steps} steps"},
              "paths": {"snapshot": str(snapshot), "registry": str(root / "registry"), "adapter_dir": str(out / "train" / "adapter"), "children_evidence": str(out / "children.jsonl")},
              "physical_demand": demand, "registry_root": str(root / "registry"), "stages": {}, "failure": None}
    state = {"monitor": None}
    with Operation(op_key, _demands(root), timeout_s, store_root, hold_model="peft:" + base["id"], physical_demand=demand, evidence_path=out / "children.jsonl") as op:
        report["admission"] = {"disk_rid": op.disk["rid"], "lease_rid": op.lease["rid"], "disk_admission": op.disk["admission"], "owner_pid": os.getpid(), "owner_token": _start_token(os.getpid()),
                               "hold_model": op.hold_model, "lease_occupancy": op.lease.get("occupancy"), "op_key": op_key}

        def finalize(closing):
            """Runs inside Operation.close: every child is gone, active_s is final, the disk reservation is held, the lease is not yet settled."""
            report["closing"] = {"exited": closing["exited"], "active_s": closing["active_s"], "outcome": closing["outcome"], "joined_children": closing["joined_children"], "joined_error": closing["joined_error"]}
            report["finalized_before_release"] = True
            report["yield_control"] = _guard(state["monitor"].stop) if state["monitor"] else {"monitor": "not_started"}
            report["children"], report["children_exited"] = op.job.records(), closing["exited"]  # exit codes are recorded evidence; qualification re-derives liveness itself
            after = {"gpu_observed": _guard(gpu_observation), "taken_after": "all children exited" if closing["exited"] else "children NOT confirmed exited"}
            q = _guard(quick_sample) if closing["exited"] else {}
            after.update({"sample_error": q["error"]} if "error" in q else q)
            report["sample_after"] = after
            report["owner_pid"] = os.getpid()
            if report["failure"]:
                report["failure"]["logs"] = {n: _tail(out / (n + ".log")) for n in ("train", "serve")}  # a failed run keeps its evidence
            _atomic_write_json(out / "report.json", report)

        outcome = "error"
        try:
            out.mkdir(parents=True, exist_ok=True); (root / "registry").mkdir(parents=True, exist_ok=True)
            env = child_env(root, plan["threads"])
            hard = time.monotonic() + max(1.0, min(op.t0 + timeout_s - time.monotonic(), op.lease["expires_at"] - time.time()))  # the lease's own reserved time / expiry
            deadline = hard - margin_s                                                                                       # training must end here: serve load + probes keep the rest
            report["limits"] = {"timeout_s": timeout_s, "margin_s": margin_s, "train_deadline_in_s": round(deadline - time.monotonic(), 1), "watchdog_in_s": round(hard - time.monotonic(), 1),
                                "train_save_grace_s": min(TRAIN_SAVE_GRACE_S, margin_s / 2)}
            state["monitor"] = monitor = YieldMonitor(out / "yield.flag", plan["ram_reserve_mib"], monitor_interval, sampler=monitor_sampler, on_yield=lambda reason: op.job.kill(), deadline=hard)
            monitor.start()
            if monitor.triggered: _raise_for_monitor(monitor)
            reg = MR.Registry(root / "registry")
            t = time.monotonic(); reg.put(base)
            report["stages"]["base_identity"] = {"id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
                                                 "config_sha256": base["config_sha256"], "wall_s": round(time.monotonic() - t, 2)}
            spec = {"snapshot": snapshot, "model_id": MODEL_ID, "revision": base["revision"], "expect": {"id": base["id"]}, "out": str(out / "train"), "threads": plan["threads"], "seed": seed, "lr": lr,
                    "rank": rank, "alpha": alpha, "max_steps": max_steps, "deadline_epoch": time.time() + (deadline - time.monotonic()), "targets": ["q_proj", "k_proj", "v_proj", "o_proj"],
                    "template_kwargs": kwargs, "messages": FIXTURE["messages"], "target": FIXTURE["target"]}
            (out / "train_spec.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
            t = time.monotonic(); proc, f = op.job.start(worker_argv(python, ["train", "--spec", str(out / "train_spec.json")]), env, out / "train.log", "train")
            report["stages"]["train_process"] = {"pid": proc.pid}
            try: rc = proc.wait(timeout=max(1, deadline - time.monotonic() + min(TRAIN_SAVE_GRACE_S, margin_s / 2)))
            except subprocess.TimeoutExpired: op.job.kill(); proc.wait(); f.close(); raise RuntimeError("training exceeded its lease; its job was killed")
            f.close()
            result = out / "train" / "train_result.json"
            tr = json.loads(result.read_text(encoding="utf-8")) if rc == 0 and result.is_file() else None
            report["stages"]["train"] = {"returncode": rc, "wall_s": round(time.monotonic() - t, 2), "result": tr, "steps_file": str(out / "train" / "steps.jsonl")}
            if tr is None:
                if monitor.triggered: _raise_for_monitor(monitor)
                raise RuntimeError("trainer exited %s without a result (see out/train.log; per-step evidence in out/train/steps.jsonl)" % rc)
            if tr["status"] == "yielded": raise Refused("training yielded to the host monitor: " + str((monitor.triggered or {}).get("reason")), {"wake": "OBS closed and host RAM above the reserve"})
            if tr["status"] != "criterion_met":  # lease_deadline / diverged / a caller's guard: the adapter was saved for diagnosis but is never registered or served as a plumbing success
                raise RuntimeError(f"training ended {tr['status']} after {tr['step_count']} steps without meeting the fixture criterion: no adapter was registered or served (adapter dir and steps.jsonl are kept)")
            adapter = MR.adapter_record(base, tr["adapter_files"], spec["targets"], rank, alpha, {"name": "peft", "optimizer": tr["optimizer"], "runtime": tr["runtime"]["packages"]},
                                        {"id": FIXTURE["id"], "kind": FIXTURE["data_kind"], "sha256": MR.digest(FIXTURE), "claim": FIXTURE["claim"]}, "plumbing_fixture", tr["runtime"]["sha256"],
                                        evidence={"steps": tr["step_count"], "status": tr["status"], "lora_tensors_changed": tr["lora_tensors_changed"], "base_weights_unchanged": tr["base_weights_unchanged"]})
            reg.put(adapter)
            report["stages"]["adapter"] = {"id": adapter["id"], "adapter_sha256": adapter["adapter_sha256"], "files": adapter["files"]}
            serve = {"snapshot": snapshot, "model_id": MODEL_ID, "revision": base["revision"], "threads": plan["threads"], "template_kwargs": kwargs, "label": "qwen3-0.6b", "dispatch_label": DISPATCH_LABEL,
                     "allow_faults": True, "ready": str(out / "ready.json"), "port": port, "expect": {"id": base["id"]},
                     "adapters": [{"id": adapter["id"], "dir": str(out / "train" / "adapter"), "adapter_sha256": adapter["adapter_sha256"]}]}
            (out / "serve_spec.json").write_text(json.dumps(serve, indent=1), encoding="utf-8")
            t = time.monotonic(); sproc, sf = op.job.start(worker_argv(python, ["serve", "--spec", str(out / "serve_spec.json")]), env, out / "serve.log", "serve")
            report["stages"]["serve_process"] = {"pid": sproc.pid}
            try:
                while not (out / "ready.json").exists():
                    if sproc.poll() is not None or time.monotonic() > hard or monitor.triggered: raise RuntimeError("server did not become ready (see out/serve.log)")
                    time.sleep(0.5)
                ready = json.loads((out / "ready.json").read_text(encoding="utf-8"))
                url = f"http://127.0.0.1:{ready['port']}"
                stoken = next(r["start_token"] for r in op.job.records() if r["pid"] == sproc.pid)
                checks = []
                report["stages"]["serve"] = {"load_wall_s": round(time.monotonic() - t, 2), "port": ready["port"], "peak_rss_after_load_mib": ready["peak_rss_mib"], "ready_identity": ready["identity"], "listener_checks": checks}

                def verify_listener(label="gated"):
                    """Every call re-proves that what listens on the port is THIS run's server child (never stops anything on failure; the run just fails)."""
                    c = dict(owned_listener(ready["port"], sproc.pid, stoken, ready.get("pid")), label=label); checks.append(c)
                    if not c["ok"]: raise RuntimeError("server listener ownership not proven: " + str(c.get("reason")))
                    return c
                verify_listener("ready")
                report["stages"]["probes"] = probe_all(url, ready["identity"], base, adapter, reg, root, M, W)
                if monitor.triggered: _raise_for_monitor(monitor)  # first: a probe that returned only because the watchdog/yield killed the server is not a pass
                verify_listener("after_stub_probes")
                if gated_probe is not None:
                    g = report["stages"]["gated"] = {"executed": True, "at": time.time()}
                    try: g["result"] = gated_probe(op=op, base=base, adapter=adapter, ready=ready, root=root, report=report)
                    except BaseException as e: g["error"] = f"{type(e).__name__}: {e}"; raise
                    if monitor.triggered: _raise_for_monitor(monitor)
                    verify_listener("after_gated")
                report["stages"]["serve"]["identity_after"] = _get(f"{url}/hive/identity")
                if monitor.triggered: _raise_for_monitor(monitor)
            finally:
                op.job.kill()  # stops the server (and any descendant); the exit is confirmed in Operation.close before anything is released
                try: sproc.wait(timeout=60)
                except subprocess.TimeoutExpired: pass
                sf.close()
                report["stages"].setdefault("serve", {})["exit_code"] = sproc.returncode
            outcome = "ok"
        except BaseException as e:
            report["failure"] = {"type": type(e).__name__, "message": str(e)[:2000], "wake": getattr(e, "wake", None)}; raise
        finally:
            if state["monitor"]: state["monitor"].halt()  # the work is over: nothing may trip a spurious yield between here and the confirmed exit
            op.close(outcome, finalize)
    return report


def probe_all(url, ident, base, adapter, reg, root, M, W):
    """Ordinary-shaped HIVE requests (m2_model.Model, stub client against the loopback server: body/echo machinery + the real PEFT HTTP boundary, NOT the gated normal
    request path) pinned to exact base/adapter identity, plus isolation, dispatch-label and failure probes. Raw contents and engine-reported states are recorded so
    qualification derives its verdicts instead of trusting flags."""
    rt = ident["runtime_sha256"]
    bind_base, bind_ad = make_binding(base, None, rt), make_binding(base, adapter, rt)
    label, dispatch = "qwen3-0.6b", ident["dispatch_label"]
    def client(binding, model_id, tag):
        pol = W.load_policy(); pol["model"] = {"id": model_id, "endpoint": url + "/v1", "context": 4096, "adapter_binding": binding}
        pol["sampling"] = dict(pol["sampling"], temperature=0.0, top_p=1.0, top_k=1, max_tokens=24, repeat_penalty=1.0)
        pol.update(transport_retries=0, call_timeout_s=900, max_model_calls=1000, max_tokens_total=10**7)
        return M.Model(root / "out" / ("client-" + tag), stub=True, endpoint=url + "/v1", pol=pol)
    ids = {"base": (bind_base, label), "adapter": (bind_ad, label + "@" + adapter["id"][:12])}
    def ask(which, messages, tag, model_id=None):
        b, mid = ids[which]; return client(b, model_id or mid, tag + "-" + which).call("p09_probe", messages, seed=1)
    def row(tag, which, r):
        return {"tag": tag, "which": which, "status": r["status"], "content": r["content"], "usage": r["usage"], "adapter_binding_verified": r.get("adapter_binding_verified"),
                "cache_count_available": r["cache_count_available"], "hive_cache": r.get("hive_cache"), "hive_engine": r.get("hive_engine")}
    out, results = {"probe_kind": "stub_client_real_http_boundary_NOT_the_gated_request_path", "bindings": {"base": bind_base, "adapter": bind_ad}, "models": _get(url + "/v1/models")}, []
    for tag, which, msgs in (("fixture-base-1", "base", FIXTURE["messages"]), ("fixture-adapter-1", "adapter", FIXTURE["messages"]), ("fixture-base-2", "base", FIXTURE["messages"]),
                             ("fixture-adapter-2", "adapter", FIXTURE["messages"]), ("retention-base", "base", RETENTION), ("retention-adapter", "adapter", RETENTION)):
        results.append(row(tag, which, ask(which, msgs, tag)))
    out["sequential"] = results
    out["dispatch"] = [row("dispatch-" + w, w, ask(w, FIXTURE["messages"], "dispatch", model_id=dispatch)) for w in ("adapter", "base")]  # generic label + full pin
    sc = {}
    for which, (b, _) in ids.items():
        s, o = _post(url + "/hive/score", {"model": ids[which][1], "messages": FIXTURE["messages"], "text": FIXTURE["target"], "hive_binding": b}); sc[which] = {"http": s, **o}
    out["target_logprob"] = {w: v.get("hive_score", {}).get("sum") for w, v in sc.items()}
    import concurrent.futures as cf
    order = ["base", "adapter", "adapter", "base", "adapter", "base", "base", "adapter"]
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(8) as ex: conc = list(ex.map(lambda i: (order[i], ask(order[i], FIXTURE["messages"], f"conc{i}")), range(len(order))))
    out["concurrent"] = {"wall_s": round(time.monotonic() - t0, 2), "results": [{"which": w, "content": r["content"], "state_during": r["hive_engine"].get("adapter_state_during"),
                                                                                 "state_after": r["hive_engine"]["adapter_state_after"], "lock_wait_s": r["hive_engine"]["lock_wait_s"]} for w, r in conc]}
    post = lambda body: _post(url + "/v1/chat/completions", body)[0]
    m = FIXTURE["messages"]
    out["refusals_http"] = {
        "wrong_adapter_sha256": post({"model": ids["adapter"][1], "messages": m, "hive_binding": dict(bind_ad, adapter_sha256="0" * 64)}),
        "wrong_base": post({"model": label, "messages": m, "hive_binding": dict(bind_base, base_sha256="1" * 64)}),
        "wrong_base_id": post({"model": label, "messages": m, "hive_binding": dict(bind_base, base_id="3" * 64)}),
        "wrong_runtime": post({"model": label, "messages": m, "hive_binding": dict(bind_base, runtime_sha256="2" * 64)}),
        "label_names_other_adapter": post({"model": ids["adapter"][1], "messages": m, "hive_binding": bind_base}),
        "unpinned": post({"model": label, "messages": m}),
        "dispatch_label_wrong_adapter_sha256": post({"model": dispatch, "messages": m, "hive_binding": dict(bind_ad, adapter_sha256="0" * 64)}),
        "dispatch_label_unpinned": post({"model": dispatch, "messages": m})}
    fs, fo = _post(url + "/v1/chat/completions", {"model": ids["adapter"][1], "messages": m, "hive_binding": bind_ad, "hive_fault": "after_set_adapter"})
    after = ask("base", m, "after-fault")
    out["fault"] = {"http": fs, "engine": fo.get("hive_engine"), "after_fault_content": after["content"], "after_fault_engine": after.get("hive_engine")}
    out["registry"] = {"candidates": reg.candidates()}
    return out


# ----------------------------------------------------------------------------------------------------------------------- CLI
def scratch_run(op_key, path, mib, command, store_root=None, store_mib=16):
    """Hold a measured canonical DISK reservation (scratch path + canonical record growth; no model lease) while `command` runs INSIDE a kill-on-close job, then release
    only after the command and every descendant are gone. If exit cannot be confirmed the reservation is left UNCERTAIN ('unknown'), never released on a guess."""
    from . import disk_admission as DA, resource_leases as RL
    p = Path(path).resolve()
    demands = [{"path": str(p), "bytes": mib * MIB, "kind": "temp"}]
    if store_root is None: demands.append({"path": str(RL.canonical_root()), "bytes": store_mib * MIB, "kind": "output", "observe_growth": False})
    disk = DA.reserve(store_root, op_key, demands)
    rc, job, exited = None, None, False
    try:
        (p / "tmp").mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, TEMP=str(p / "tmp"), TMP=str(p / "tmp"), TMPDIR=str(p / "tmp"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", HF_HUB_OFFLINE="1", CUDA_VISIBLE_DEVICES=CHILD_CUDA_VISIBLE)
        job = ChildJob(p / "children.jsonl")
        proc, _ = job.start(list(command), env, None, "scratch")
        rc = proc.wait()
    finally:
        exited = job.confirm_exited() if job else True
        DA.release(store_root, disk["rid"], "unknown" if not exited else "ok" if rc == 0 else "error")
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="adapter_runtime"); sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("train", "serve"): sub.add_parser(n).add_argument("--spec", required=True)
    f = sub.add_parser("fixture"); f.add_argument("--root", required=True); f.add_argument("--max-steps", type=int, default=None); f.add_argument("--lr", type=float, default=3e-3); f.add_argument("--dry", action="store_true"); f.add_argument("--port", type=int, default=0)
    s = sub.add_parser("scratch-run"); s.add_argument("--op", required=True); s.add_argument("--path", required=True); s.add_argument("--mib", type=int, default=128); s.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("host"); sub.add_parser("identity")
    a = ap.parse_args(argv)
    if a.cmd == "identity": print(json.dumps(runtime_identity(), sort_keys=True)); return 0  # no torch import, no CUDA, no model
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
        rep = run_fixture(a.root, max_steps=a.max_steps, lr=a.lr, port=a.port)
        print(json.dumps({"status": "complete", "report": str(Path(a.root) / "out" / "report.json")})); return 0
    except (Refused, RL.Refused) as e:
        print(json.dumps({"status": "REFUSED", "type": type(e).__name__, "reason": str(e), "wake": getattr(e, "wake", None)}, indent=1, default=str)); return 3


if __name__ == "__main__":
    sys.exit(main())
