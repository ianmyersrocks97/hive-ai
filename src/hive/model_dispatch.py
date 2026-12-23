"""C5 active dispatch for ONE task class (c3-proposal). The routing decision here is executed, not just logged.

Modes (configs/model_dispatch.json, default shadow): shadow = execute the requested model (if qualified); canary = execute
the routed model for the first ``canary_limit`` dispatches (count persisted in the store), then shadow; active = always the
routed model. Only models with MEASURED evidence in ``qualified`` are ever executed. Fallback P0 = no model: the caller
ends the experiment MODEL_UNAVAILABLE. Append-only record per dispatch: <model dir>/model_dispatch.jsonl."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

CFG = Path(__file__).resolve().parents[2] / "configs" / "model_dispatch.json"
STATE = "model-dispatch-state.json"
MODES = ("shadow", "canary", "active")


def load(cfg=None):
    return cfg if isinstance(cfg, dict) else json.loads(Path(cfg or CFG).read_text(encoding="utf-8-sig"))


def _count(root, cls):
    try:
        return int(json.loads((Path(root) / STATE).read_text(encoding="utf-8")).get(cls, 0))
    except (OSError, ValueError):
        return 0


def _bump(root, cls):
    p, n = Path(root) / STATE, _count(root, cls) + 1
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({cls: n}), encoding="utf-8", newline="\n")  # ponytail: single class; widen to a dict merge for more
    os.replace(tmp, p)
    return n


def plan(store_root, cls, requested, cfg=None):
    """Decide (and, for canary, count) one dispatch. executed None = fallback P0. Never raises on bad config: that is P0 too."""
    d = {"class": cls, "requested_model": requested, "routed_model": None, "executed_model": None, "mode": "shadow", "reason_codes": []}
    try:
        cfg = load(cfg)
        c = cfg["classes"][cls]
        mode = c.get("mode", "shadow")
        if mode not in MODES:
            d["reason_codes"].append("BAD_MODE")
            mode = "shadow"
        d["mode"] = mode
        ok = [m for m, e in cfg["qualified"].items() if isinstance(e, dict) and e.get("measured") is True and e.get("evidence")]
        from . import roster  # a team member (pins, approval, load check) needs no measured score
        ok += [m for m in roster.joined_ids(cfg) if m not in ok and m in cfg["qualified"]]
        d["context"] = {m: cfg["qualified"][m].get("context") for m in ok}
        d["routed_model"] = requested if requested in ok else (ok[0] if ok else None)
        if d["routed_model"] is None:
            d["reason_codes"].append("NO_QUALIFIED_MODEL")
        elif requested not in ok:
            d["reason_codes"].append("REQUESTED_UNQUALIFIED")
        use_routed = mode == "active" or (mode == "canary" and _count(store_root, cls) < int(c.get("canary_limit", 0)))
        if mode == "canary":
            d["reason_codes"].append("CANARY_ROUTED" if use_routed else "CANARY_SPENT")
            if use_routed and d["routed_model"]:
                _bump(store_root, cls)
        want = d["routed_model"] if use_routed else requested
        if want in ok:
            d["executed_model"] = want
        elif d["routed_model"]:
            d["reason_codes"].append("EXECUTED_UNQUALIFIED_REFUSED")  # shadow/spent canary with an unmeasured request: never run it
    except Exception as e:
        d["reason_codes"].append(f"CONFIG_ERROR:{type(e).__name__}")
    d["switch_executed"] = d["executed_model"] is not None and d["executed_model"] != requested
    return d


def record(model_dir, d, **extra):
    """Append one dispatch record (cost is 0.0: local models only). Returns the record."""
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cost_usd": 0.0, **d, **extra}
    Path(model_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(model_dir) / "model_dispatch.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def loaded(endpoint, model):
    """LM Studio lists every downloaded model on /v1/models (and JIT-loads on a call), so ask /api/v0 for the real state.
    True/False when the endpoint reports it; None when it cannot say (stub or other server): the /v1/models listing stands."""
    import urllib.request
    from urllib.parse import urlparse
    if urlparse(endpoint).hostname not in ("127.0.0.1", "localhost", "::1"): return None  # a hosted endpoint has no LM Studio state API (and gets no extra request)
    try:
        from .m2_model import _local_response
        req = urllib.request.Request(endpoint.rstrip("/").rsplit("/v1", 1)[0] + "/api/v0/models/" + model)
        return json.loads(_local_response(req, 15)).get("state") == "loaded"
    except Exception:
        return None


def lifecycle(operation, *, source=None, target=None, context=None, parallel=None, timeout_s=300, operation_key=None,
              sdk_root=None, target_config=None, retained_models=None):
    """Run an explicitly requested LM Studio lifecycle operation under the canonical GPU lease.

    `operation` is load, unload, cold-reload or switch; model IDs must be registered
    local backends. Return a durable receipt; uncertain mutations leave the lease and
    persistent unknown latch in place for operator reconciliation. This does no inference.
    sdk_root (or HIVE_LMSTUDIO_SDK_ROOT) selects the pinned exact-config bridge.
    cold-reload captures its own original config; load/switch may specify a target_config.
    retained_models explicitly permits known idle residents during SDK load/unload only.
    """
    import re
    import shutil
    import subprocess
    import uuid
    from . import resource_leases as RL, local_profile as LP
    from . import operator_runtime as O

    sdk_root = sdk_root or os.environ.get("HIVE_LMSTUDIO_SDK_ROOT")
    sdk_mode = bool(sdk_root) or target_config is not None
    if retained_models is not None:
        if (not sdk_mode or operation not in {"load", "unload"} or not isinstance(retained_models, list)
                or any(not isinstance(x, str) or not x for x in retained_models)
                or len(set(retained_models)) != len(retained_models)
                or source in retained_models or target in retained_models
                or operation == "load" and source is not None or operation == "unload" and target is not None):
            raise ValueError("retained_models requires SDK load/unload and distinct explicit model identifiers")
    retained_ids = set(retained_models or [])
    if target_config is not None:
        if operation == "cold-reload":
            raise ValueError("cold reload captures its current configuration; a caller override is refused")
        if not isinstance(target_config, dict):
            raise ValueError("target_config must be an explicit JSON object")
        target_config = json.loads(json.dumps(target_config, allow_nan=False))
        if ("engineConfigFileContents" in target_config or "engineCwd" in target_config
                or (target_config.get("llamaCppArgumentsOverride") or {}).get("enabled")):
            raise ValueError("engine files, working directories and argument overrides are not supported")
        for key, value in (("contextLength", context), ("maxParallelPredictions", parallel)):
            if value is not None and target_config.get(key, value) != value:
                raise ValueError("target_config disagrees with explicit " + key)
        context = target_config.get("contextLength", context)
        parallel = target_config.get("maxParallelPredictions", parallel)
        target_config.update(contextLength=context, maxParallelPredictions=parallel)

    if operation not in {"load", "unload", "cold-reload", "switch"}:
        raise ValueError("unknown lifecycle operation")
    if type(timeout_s) is not int or not 1 <= timeout_s <= 300:
        raise ValueError("timeout_s must be an integer from 1 to 300")
    if operation in {"unload", "cold-reload", "switch"} and not source:
        raise ValueError("source identifier required")
    if operation in {"load", "switch"} and not target:
        raise ValueError("target identifier required")
    if operation == "cold-reload":
        if target and target != source:
            raise ValueError("cold reload target must equal source")
        target = source
    if operation == "switch" and source == target:
        raise ValueError("switch requires different models")
    if operation in {"load", "switch"} and (type(context) is not int or context < 1 or type(parallel) is not int or parallel < 1):
        raise ValueError("explicit positive context and parallel required")
    entries = {x["id"]: x for x in load()["backends"]["list"]}
    for name in (source, target, *retained_ids):
        if name and (name not in entries or entries[name].get("class") == "hosted"):
            raise ValueError("model is not a registered local backend: " + name)
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
    node = shutil.which("node")
    bridge_path = Path(__file__).resolve().parents[2] / "scripts" / "lmstudio_lifecycle.mjs"
    if sdk_mode and (not node or not bridge_path.is_file()):
        raise RL.Refused("exact lifecycle requires Node and the SDK bridge; source retained")
    if not RL.status(None).get("campaign_authorization"):
        raise RL.Refused("active local campaign authorization required")
    key = operation_key or "model-lifecycle:" + uuid.uuid4().hex
    ticket = RL.reserve(None, key, 0, 0, timeout_s, category="local_inference")
    if ticket.get("reused"):
        raise RL.Refused("lifecycle operation key already used")
    start = time.monotonic()
    record = {"operation_key": key, "operation": operation, "source": source, "target": target,
              "lease": ticket["rid"], "state": "started", "phases": [], "snapshots": [],
              "phase_detail": {"file_read": None, "deserialize": None, "gpu_transfer": None},
              "detail_unavailable": "LM Studio CLI does not expose these phases"}
    record["backend"] = "sdk-exact" if sdk_mode else "legacy-cli"
    store, owned, _ = RL._anchor(None, False)
    unknown = False
    mutated = False
    source_unloaded = False
    original_config = None
    original_estimate = None
    target_known = False
    retained = {}
    def persist(*, latch=False):
        with O._txn(store):
            if latch:
                if store.get("model-lifecycle/unknown") not in (None, key):
                    raise RL.Refused("unreconciled lifecycle operation")
                store.set("model-lifecycle/unknown", key)
            ref = store.put_artifact(record)
            store.set("model-lifecycle/operation/" + key, ref)
            ids = store.get("model-lifecycle/events", [])
            store.set("model-lifecycle/events", ids + [ref])
    def run(args, phase, mutation=False, *, command=None):
        nonlocal unknown, mutated
        remaining = timeout_s - (time.monotonic() - start)
        if remaining <= 0:
            raise TimeoutError("lifecycle deadline reached before " + phase)
        t = time.monotonic()
        argv = command if command is not None else [lms, *args]
        if mutation:
            from .experiment_compare import _new_job
            from .storage import _start_token
            import signal
            import tempfile
            entry = {"phase": phase, "status": "starting", "child": None}
            record["phases"].append(entry)
            # The latch and pre-spawn receipt share a transaction. A crash in
            # the spawn/attach window is intentionally not reconcilable by guess.
            persist(latch=True)
            unknown = True
            guard = proc = None
            try:
                guard = _new_job() if os.name == "nt" else None
                with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
                    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                            start_new_session=os.name != "nt",
                                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                    attached = bool(guard[0](proc)) if guard else True
                    entry["child"] = {"pid": proc.pid, "token": _start_token(proc.pid), "guarded": attached, "reaped": False}
                    entry["status"] = "running"
                    persist()
                    if not attached:
                        raise RuntimeError("could not attach lifecycle child to process-tree guard")
                    remaining = timeout_s - (time.monotonic() - start)
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, timeout_s)
                    proc.wait(timeout=remaining)
                    if proc.returncode:
                        # A completed child that reports failure: keep its words (diagnosis) and its exit code (reconcile evidence).
                        out.seek(0); err.seek(0)
                        entry["exit"] = {"returncode": proc.returncode,
                                         "stdout": out.read(8192).decode("utf-8", errors="replace"),
                                         "stderr": err.read(8192).decode("utf-8", errors="replace")}
                        raise subprocess.CalledProcessError(proc.returncode, argv, entry["exit"]["stdout"], entry["exit"]["stderr"])
                    out.seek(0)
                    stdout = out.read(1048577).decode("utf-8", errors="replace")
                    if len(stdout.encode("utf-8")) > 1048576:
                        raise ValueError("lifecycle child response exceeds 1 MiB")
            finally:
                if guard:
                    guard[1]()
                elif proc and os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if proc:
                    if proc.poll() is None:
                        proc.kill()
                    try:
                        proc.wait(timeout=5)
                        if entry["child"]:
                            entry["child"]["reaped"] = True
                    finally:
                        entry["elapsed_s"] = round(time.monotonic() - t, 3)
                        entry["status"] = "finished" if proc.returncode == 0 else "unknown"
                        persist()
            mutated = True
            if command is None:
                record["phases"][-1]["server_ack"] = {"action": phase,
                    "response_ref": store.put_artifact({"transport": "legacy-cli", "returncode": 0, "stdout": stdout})}
                persist()
            return stdout
        try:
            out = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=remaining, check=True)
        except (subprocess.SubprocessError, OSError):
            record["phases"].append({"phase": phase, "elapsed_s": round(time.monotonic() - t, 3), "status": "error"})
            raise
        record["phases"].append({"phase": phase, "elapsed_s": round(time.monotonic() - t, 3), "status": "ok"})
        if phase == "estimate" and command is None:
            # lms writes its human-readable estimate to stderr even on success.
            output = out.stdout + getattr(out, "stderr", "")
            record["estimate_output"] = output[:8192]
            return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
        return out.stdout
    def sdk(action, model, config=None, *, phase=None, mutation=False):
        import tempfile
        request = {"action": action, "model": model, "sdk_root": str(sdk_root) if sdk_root else None,
                   "timeout_ms": max(1, int((timeout_s - (time.monotonic() - start)) * 1000)),
                   "allow_mutation": mutation}
        if config is not None:
            request["config"] = config
        with tempfile.TemporaryDirectory(prefix="hive-lifecycle-") as folder:
            path = Path(folder) / "request.json"
            path.write_text(json.dumps(request, allow_nan=False), encoding="utf-8")
            reply = json.loads(run([], phase or action, mutation, command=[node, str(bridge_path), "--request", str(path)]))
        if (reply.get("ok") is not True or reply.get("model") != model
                or reply.get("action") != action or reply.get("sdk_version") != "2.1.0"):
            raise RuntimeError("invalid pinned SDK lifecycle response")
        if mutation:
            if (action == "load" and not isinstance(reply.get("config"), dict)
                    or action == "unload" and reply.get("unloaded") != model):
                raise RuntimeError("SDK mutation completion acknowledgement missing")
            # A dead/reaped CLI child does not prove its remote server request
            # completed. Only this validated SDK response acknowledges that.
            record["phases"][-1]["server_ack"] = {"action": action, "model": model,
                "response_ref": store.put_artifact(reply)}
            persist()
        record["sdk_version"] = reply["sdk_version"]
        return reply
    def estimate_config(model, config, phase):
        result = sdk("estimate", model, config, phase=phase)
        if result.get("config") != config:
            raise ValueError("SDK estimate changed the requested configuration")
        import math
        memory = result["estimate"]["memory"]
        values = [memory["totalVramBytes"], memory["totalBytes"]]
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in values):
            raise ValueError("invalid SDK memory estimate")
        return {"gpu": values[0] / 1048576, "total": values[1] / 1048576, "raw": result["estimate"]}
    def matches_config(actual, expected, *, exact=False):
        if isinstance(expected, dict):
            return (isinstance(actual, dict) and (not exact or set(actual) == set(expected))
                    and all(k in actual and matches_config(actual[k], v, exact=exact) for k, v in expected.items()))
        if isinstance(expected, list):
            return (isinstance(actual, list) and len(actual) == len(expected)
                    and all(matches_config(a, b, exact=exact) for a, b in zip(actual, expected)))
        return type(actual) is type(expected) and actual == expected
    def verify_model(model, config, *, exact=False):
        rows = current()
        verify_inventory(rows, retained_ids | {model})
        actual = sdk("capture", model, phase="verify_config")["config"]
        if not matches_config(actual, config, exact=exact):
            raise RuntimeError("loaded model configuration differs from the requested configuration")
        return actual
    def verify_inventory(rows, expected):
        if (len(rows) != len(expected) or {x["identifier"] for x in rows} != expected
                or any(x["modelKey"] != x["identifier"] for x in rows)):
            raise RL.Refused("model inventory does not exactly match the requested models")
    def identity(row):
        return {k: row[k] for k in ("identifier", "modelKey", "contextLength", "parallel", "path",
                "selectedVariant", "sizeBytes", "engineConfigFileEnabled") if k in row}
    def verify_retained(rows):
        nonlocal unknown
        try:
            for model, saved in retained.items():
                row = next((x for x in rows if x["identifier"] == model), {})
                if not matches_config(identity(row), saved["identity"], exact=True):
                    raise RL.Refused("retained model identity changed: " + model)
                actual = sdk("capture", model, phase="verify_retained")["config"]
                if not matches_config(actual, saved["config"], exact=True):
                    raise RL.Refused("retained model configuration changed: " + model)
        except BaseException:
            if mutated:
                unknown = True
            raise
    def memory_gate(sample, estimate):
        cfg = json.loads(LP.CONFIG.read_text())
        if sample["gpu_free_mib"] < estimate["gpu"] + cfg["gpu_reserve_mib"] + cfg["incremental_request_mib"]:
            raise RL.Refused("insufficient measured GPU headroom for estimated model load")
        if sample["ram_available_mib"] < estimate["total"] + cfg["ram_reserve_mib"]:
            raise RL.Refused("insufficient measured RAM headroom for estimated model load")
    def current():
        rows = json.loads(run(["ps", "--json"], "inspect"))
        if not isinstance(rows, list):
            raise ValueError("invalid LM Studio session response")
        if any(not isinstance(x, dict) or x.get("status") != "idle" or x.get("queued") != 0 or not x.get("identifier") or not x.get("modelKey") for x in rows):
            raise RL.Refused("unknown or active LM Studio session")
        return rows
    def snapshot(label):
        sample = LP.measure(store.root)
        record["snapshots"].append({"label": label, **sample})
        return sample
    def clear_latch(*, final=False):
        nonlocal unknown
        with O._txn(store):
            if store.get("model-lifecycle/unknown") != key:
                raise RL.Refused("lifecycle latch ownership changed")
            # SDK switches keep the gate owned even between acknowledged
            # phases, so a Python crash cannot admit work into a half-switch.
            if final or not sdk_mode:
                store.set("model-lifecycle/unknown", None)
        unknown = False
    try:
        if not ticket.get("campaign_authorization_id"):
            raise RL.Refused("campaign authorization changed before reservation")
        if store.get("model-lifecycle/unknown"):
            raise RL.Refused("unreconciled lifecycle operation")
        rows = current()
        expected = retained_ids | (set() if operation == "load" else {source})
        verify_inventory(rows, expected)
        for model in sorted(retained_ids):
            row = next(x for x in rows if x["identifier"] == model)
            config = sdk("capture", model, phase="capture_retained")["config"]
            if (not isinstance(config, dict) or type(row.get("contextLength")) is not int
                    or type(row.get("parallel")) is not int or config.get("contextLength") != row["contextLength"]
                    or config.get("maxParallelPredictions") != row["parallel"]
                    or "engineConfigFileContents" in config or "engineCwd" in config
                    or (config.get("llamaCppArgumentsOverride") or {}).get("enabled")):
                raise RL.Refused("retained configuration is incomplete or unsupported: " + model)
            retained[model] = {"config": config, "identity": identity(row)}
        if retained_models is not None:
            record["retained_models"] = retained
        if source:
            original = next(x for x in rows if x["identifier"] == source)
            if type(original.get("contextLength")) is not int or type(original.get("parallel")) is not int:
                raise RL.Refused("original context and parallel are unavailable")
            record["original"] = {k: original[k] for k in ("identifier", "modelKey", "contextLength", "parallel")}
            if sdk_mode:
                original_config = sdk("capture", source, phase="capture_original")["config"]
                if (not isinstance(original_config, dict)
                        or original_config.get("contextLength") != original["contextLength"]
                        or original_config.get("maxParallelPredictions") != original["parallel"]
                        or "engineConfigFileContents" in original_config or "engineCwd" in original_config
                        or (original_config.get("llamaCppArgumentsOverride") or {}).get("enabled")):
                    raise RL.Refused("original configuration is incomplete or unsupported; source retained")
                record["original_config"] = original_config
            if operation == "cold-reload":
                context, parallel = original["contextLength"], original["parallel"]
                if sdk_mode:
                    target_config = original_config
        if sdk_mode and target and target_config is None:
            target_config = {"contextLength": context, "maxParallelPredictions": parallel,
                             "gpu": {"ratio": 1}, "useUnifiedKvCache": True,
                             "offloadKVCacheToGpu": True, "flashAttention": True}
        record["load_config"] = {"context": context, "parallel": parallel, "gpu": "max"} if target else None
        if sdk_mode:
            record["load_config"] = target_config
        before = snapshot("before")
        persist()
        if target:
            if sdk_mode:
                record["estimate_mib"] = estimate_config(target, target_config, "estimate")
                if original_config:
                    original_estimate = (record["estimate_mib"] if operation == "cold-reload"
                                         else estimate_config(source, original_config, "estimate_restore"))
                    record["restore_estimate_mib"] = original_estimate
            else:
                opts = [target, "--identifier", target, "--context-length", str(context), "--parallel", str(parallel), "--gpu", "max", "--no-engine-config-file", "-y"]
                estimate = run(["load", *opts, "--estimate-only"], "estimate")
                match = re.search(r"Estimated GPU Memory:\s*([0-9.]+)\s*(GiB|MiB)", estimate, re.I)
                total = re.search(r"Estimated Total Memory:\s*([0-9.]+)\s*(GiB|MiB)", estimate, re.I)
                if not match or not total:
                    raise ValueError("LM Studio memory estimate unavailable")
                mib = lambda m: float(m.group(1)) * (1024 if m.group(2).lower() == "gib" else 1)
                record["estimate_mib"] = {"gpu": mib(match), "total": mib(total)}
            cfg = json.loads(LP.CONFIG.read_text())
            # A replacement that cannot fit even on an otherwise empty GPU
            # must be refused while the current working model is still loaded.
            required = max(record["estimate_mib"]["gpu"], (original_estimate or {}).get("gpu", 0)) + cfg["gpu_reserve_mib"] + cfg["incremental_request_mib"]
            if required > before["gpu_total_mib"]:
                raise RL.Refused("estimated model plus desktop/request reserve exceeds physical GPU memory; source retained")
        if source:
            # Estimation may take time: an external client could have started
            # inference since the first idle snapshot.
            fresh = current()
            verify_inventory(fresh, retained_ids | {source})
            verify_retained(fresh)
            if sdk_mode:
                sdk("unload", source, phase="unload", mutation=True)
            else:
                run(["unload", source], "unload", mutation=True)
            remaining = current()
            verify_inventory(remaining, retained_ids)
            verify_retained(remaining)
            clear_latch()
            source_unloaded = True
            snapshot("after_unload")
            persist()
        if target:
            if retained_ids:
                fresh = current()
                verify_inventory(fresh, retained_ids)
                verify_retained(fresh)
            sample = snapshot("before_load")
            memory_gate(sample, record["estimate_mib"])
            if sdk_mode:
                sdk("load", target, target_config, phase="load", mutation=True)
            else:
                run(["load", *opts], "load", mutation=True)
            rows = current()
            verify_inventory(rows, retained_ids | {target})
            loaded_target = next(x for x in rows if x["identifier"] == target)
            if loaded_target.get("contextLength") != context or loaded_target.get("parallel") != parallel:
                raise RuntimeError("target load could not be verified")
            verify_retained(rows)
            clear_latch()
            target_known = True
            if sdk_mode:
                record["verified_config"] = verify_model(target, target_config, exact=operation == "cold-reload")
            snapshot("after_load")
        record["state"] = "complete"
    except BaseException as exc:
        record["state"] = "unknown" if unknown else "failed"
        record["error"] = f"{type(exc).__name__}: {str(exc)[:400]}"
        # Never turn an uncertain child/SDK result into a second load. A known
        # post-unload failure can attempt one original-model restore under the
        # same lease, original deadline and unchanged headroom gates.
        if sdk_mode and source_unloaded and original_config and original_estimate and not unknown:
            record["restore"] = {"attempted": True, "state": "started"}
            try:
                rows = current()
                if rows:
                    if not target_known or len(rows) != 1 or rows[0]["identifier"] != target or rows[0]["modelKey"] != target:
                        raise RL.Refused("restoration requires conclusively empty or known target inventory")
                    sdk("unload", target, phase="unload", mutation=True)
                    if current():
                        raise RuntimeError("target unload before restoration could not be verified")
                    clear_latch()
                memory_gate(snapshot("before_restore"), original_estimate)
                sdk("load", source, original_config, phase="load", mutation=True)
                record["restore"]["verified_config"] = verify_model(source, original_config, exact=True)
                clear_latch()
                record["restore"]["state"] = "complete"
                record["state"] = "failed_restored"
                snapshot("after_restore")
            except BaseException as restore_error:
                record["restore"].update(state="unknown" if unknown else "failed", error=f"{type(restore_error).__name__}: {str(restore_error)[:400]}")
                record["state"] = "unknown" if unknown else "failed_restore"
                # A known empty model set still needs operator recovery if the
                # original could not be restored. Preserve the gate and lease.
                unknown = True
    finally:
        record["elapsed_s"] = round(time.monotonic() - start, 3)
        record["mutated"] = mutated
        try:
            persist()
            if not unknown:
                if sdk_mode and store.get("model-lifecycle/unknown") == key:
                    clear_latch(final=True)
                RL.settle(None, ticket["rid"], 0, 0, record["elapsed_s"], "ok" if record["state"] == "complete" else "error")
        finally:
            if owned:
                store.close()
    return record


def reconcile_lifecycle(operation_key, *, expected_sessions):
    """Reconcile one latched lifecycle operation after inspecting exact idle inventory.

    expected_sessions is the operator's list of {identifier, modelKey,
    contextLength, parallel} dictionaries; an empty list means no models loaded.
    HIVE's gate does not control independent LM Studio clients.
    """
    import shutil
    import subprocess
    from . import resource_leases as RL
    from . import operator_runtime as O
    if not isinstance(operation_key, str) or not operation_key or not isinstance(expected_sessions, list):
        raise ValueError("operation key and expected session list required")
    fields = ("identifier", "modelKey", "contextLength", "parallel")
    if any(not isinstance(x, dict) or set(x) != set(fields) or not isinstance(x['identifier'], str) or not x['identifier'] or not isinstance(x['modelKey'], str) or not x['modelKey'] or type(x['contextLength']) is not int or x['contextLength'] < 1 or type(x['parallel']) is not int or x['parallel'] < 1 for x in expected_sessions):
        raise ValueError("each expected session needs exact identifier, modelKey, contextLength and parallel")
    store, owned, _ = RL._anchor(None, False)
    try:
        if store.get("model-lifecycle/unknown") != operation_key:
            raise RL.Refused("lifecycle latch does not match operation")
        ref = store.get("model-lifecycle/operation/" + operation_key)
        if not ref:
            raise RL.Refused("lifecycle operation receipt missing")
        original = store.read_artifact(ref)
        lease = RL.operation(None, operation_key)
        if not lease or lease['rid'] != original['lease']:
            raise RL.Refused("original lease missing or mismatched")
        from .storage import _alive, _start_token
        owner_pid, owner_token = lease.get("pid"), lease.get("token")
        if type(owner_pid) is not int or owner_pid <= 0 or not owner_token:
            raise RL.Refused("original lifecycle owner identity unavailable; inspect it before reconciliation")
        if _alive(owner_pid):
            owner_now = _start_token(owner_pid)
            if not owner_now or owner_now == owner_token:
                raise RL.Refused("original lifecycle owner is alive or unverifiable; wait and inspect before reconciliation")
        phases = [p for p in original.get("phases", []) if p.get("phase") in ("load", "unload")]
        if not phases:
            raise RL.Refused("mutation phase evidence missing; inspect the process tree before manual reconciliation")
        for phase in phases:
            if original.get("backend") == "sdk-exact":
                ack = phase.get("server_ack") or {}
                try:
                    response = store.read_artifact(ack.get("response_ref"))
                except (OSError, ValueError, TypeError):
                    response = {}
                if (ack.get("action") != phase["phase"] or not ack.get("model")
                        or response.get("ok") is not True or response.get("sdk_version") != "2.1.0"
                        or response.get("action") != phase["phase"] or response.get("model") != ack["model"]
                        or phase["phase"] == "load" and not isinstance(response.get("config"), dict)
                        or phase["phase"] == "unload" and response.get("unloaded") != ack["model"]):
                    raise RL.Refused("SDK server completion acknowledgement missing; idle inventory cannot reconcile a pending server mutation")
            elif phase is phases[-1] and phase.get("status") == "unknown" and not phase.get("server_ack") and (
                    type((phase.get("exit") or {}).get("returncode")) is int and phase["exit"]["returncode"] != 0
                    or "exit" not in phase and str(original.get("error", "")).startswith("CalledProcessError:")):
                pass  # the CLI child completed and reported failure (not a timeout); the exact idle inventory below proves the result
            else:
                ack = phase.get("server_ack") or {}
                try:
                    response = store.read_artifact(ack.get("response_ref"))
                except (OSError, ValueError, TypeError):
                    response = {}
                if (phase.get("status") != "finished" or ack.get("action") != phase["phase"]
                        or response.get("transport") != "legacy-cli" or type(response.get("returncode")) is not int
                        or response["returncode"] != 0 or not isinstance(response.get("stdout"), str)):
                    raise RL.Refused("legacy CLI phase completion acknowledgement missing; child exit and idle inventory cannot prove server completion")
            child = phase.get("child")
            if not isinstance(child, dict):
                raise RL.Refused("child identity and reap proof missing; inspect the process tree before manual reconciliation")
            if child.get("guarded") is not True:
                raise RL.Refused("child process guard proof missing; inspect the process tree before manual reconciliation")
            if child.get("reaped") is True:
                continue
            pid, token = child.get("pid"), child.get("token")
            if type(pid) is not int or pid <= 0 or not token:
                raise RL.Refused("child identity or process guard proof missing; inspect the process tree before manual reconciliation")
            if _alive(pid):
                current_token = _start_token(pid)
                if not current_token or current_token == token:
                    raise RL.Refused("original lifecycle child is alive or unverifiable; wait and inspect before reconciliation")
        lms = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
        rows = json.loads(subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, timeout=15, check=True).stdout)
        if not isinstance(rows, list) or any(not isinstance(x, dict) or x.get("status") != "idle" or x.get("queued") != 0 for x in rows):
            raise RL.Refused("unknown or active LM Studio session")
        actual = [{k: x.get(k) for k in fields} for x in rows]
        sort = lambda xs: sorted(xs, key=lambda x: x['identifier'])
        if sort(actual) != sort(expected_sessions):
            raise RL.Refused("LM Studio inventory differs from expected sessions")
        elapsed = original.get("elapsed_s")
        if not isinstance(elapsed, (float, int)) or elapsed < 0:
            elapsed = lease['timeout_s']  # crash before final receipt: charge the reservation
        settled = RL.settle(None, lease['rid'], 0, 0, elapsed, "error")
        result = {"operation_key": operation_key, "original_ref": ref, "lease": lease['rid'],
                  "lease_state": settled['state'], "verified_sessions": actual, "reconciled_at": time.time(),
                  "limitation": "external LM Studio clients are not controlled by HIVE"}
        with O._txn(store):
            if store.get("model-lifecycle/unknown") != operation_key:
                raise RL.Refused("lifecycle latch changed during reconciliation")
            receipt = store.put_artifact(result)
            store.set("model-lifecycle/reconciliation/" + operation_key, receipt)
            store.set("model-lifecycle/events", store.get("model-lifecycle/events", []) + [receipt])
            store.set("model-lifecycle/unknown", None)
        return {**result, "receipt_ref": receipt}
    finally:
        if owned:
            store.close()
