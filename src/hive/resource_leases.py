"""Local-resource leases (amendment A1-resource-leases, canonical anchoring A2).

ALL LIVE accounting (local inference, training, maintenance) is booked in ONE canonical store named by configs/resource_amendment.json (`accounting.canonical_store`,
C:/hive-work/demo/c5d), whichever store/process a caller holds: copied, scratch or restarted stores can never mint a fresh envelope. Job data stays in the caller's store; there is no
second database (the canonical store is the existing c5d store, kv keys `resources/*`).
  resources/amendment   persisted, versioned amendment: finite ceilings, calibration record, canonical identity, history
  resources/usage       settled + reserved totals (+ imported actual usage, + stub counters kept apart)
  resources/lease/<rid> one reservation: RESERVED -> SETTLED | UNKNOWN (expired / owner dead by pid+start token; charged in full until reconciled)
  resources/ops/<op>    operation key -> reservation id (a repeated reserve returns the same reservation, never a second charge)
  resources/import/<id> an append-only record of usage migrated in from a scratch store (actual vs stub split by lease/receipt provenance)
FIXTURE mode (explicit: fixture=True, or env HIVE_RESOURCE_FIXTURE=1) books on the caller's own store under `resources/fx/*`, with its own small calibration; it NEVER authorises a live
LM Studio call (m2_model refuses live calls while fixture mode is on). Shared API (contract): status, reserve, settle. Also: eligible, reconcile, grant, ensure_amendment, migrate, operation,
validate_ticket, gate_state. Never call these inside an open store transaction (operator_runtime._txn is not re-entrant)."""
from __future__ import annotations

import hashlib, json, os, sqlite3, subprocess, time, uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from . import operator_runtime as O
from .storage import Store, _lease_alive, _start_token, open_store, peek_kv

ROOT = Path(__file__).resolve().parents[2]
AMEND_FILE = ROOT / "configs" / "resource_amendment.json"
CFG_SCHEMA = "hive-resource-amendment-v2"
LOCAL = ("local_inference", "local_training", "maintenance", "coding_harness")   # coding_harness: reserve_harness only   # draw on the token/active-second envelope
PAID = ("paid_implementation", "paid_teacher", "hosted_inference")   # blocked: no reconciled paid accounting exists at runtime
ROLE_IN, ROLE_OUT = 4096, 2048   # runtime role hard caps: one complete packet / one reply (also enforced at the Model dispatch boundary)
LIFECYCLE_UNKNOWN = "model-lifecycle/unknown"
RESIDENT_TRIAL = "resources/resident-trial"
# Every lease field a dispatch ticket copies; validate_ticket requires each to equal the canonical lease exactly (type included).
TICKET_BINDING = ("resident_trial_id", "model_id", "context_length", "resident_config_sha256", "resident_identity_sha256", "invocation_id",
                  "resident_context", "resident_capture_ref", "physical_demand", "occupancy_parent", "occupancy_model")
LMSTUDIO_SETTINGS = Path.home() / ".lmstudio" / "settings.json"
_BACKGROUND = ContextVar("hive_background", default=False)


@contextmanager
def background_work():
    token = _BACKGROUND.set(True)
    try:
        yield
    finally:
        _BACKGROUND.reset(token)


def _background_balance(s, k, a):
    if _campaign(a):
        return None
    window = a.get("validation_window")
    if not window:
        return None
    used = 0
    for rid in s.get(k.IDX, []):
        lease = s.get(k.LEASE + rid)
        if lease["category"] == "maintenance" and lease["reserved_at"] >= _ts(window["start"]):
            usage = lease["settled_usage"] if lease["state"] == "SETTLED" else lease
            used += usage["in"] + usage["out"]
    return window["tokens"] // 10 - used


class Refused(RuntimeError):
    """The gate said no; the message is the precise reason (exhausted dimension, live lease, missing/unmigrated accounting)."""


class _K:
    def __init__(self, fx):
        p = "resources/"   # same key names for both: a fixture store is a whole store of its own (flagged in the amendment, rf- lease ids); a LIVE amendment is never overwritten or mixed with
        self.fx, self.AMEND, self.USAGE, self.LEASE, self.OPS, self.IDX, self.IMPORT = fx, p + "amendment", p + "usage", p + "lease/", p + "ops/", p + "index", p + "import/"
        self.prefix = "rf-" if fx else "rl-"


LIVE, FX = _K(False), _K(True)
AMEND, USAGE, LEASE, OPS, IDX = LIVE.AMEND, LIVE.USAGE, LIVE.LEASE, LIVE.OPS, LIVE.IDX   # key names (kept for readers)


def _is_fx(fixture): return bool(fixture) if fixture is not None else os.environ.get("HIVE_RESOURCE_FIXTURE") == "1"
def _norm(p): return os.path.normcase(os.path.abspath(str(p)))
def _zero(): return {"in": 0, "out": 0, "active_s": 0.0, "calls": 0}
def _sha(x): return hashlib.sha256(x if isinstance(x, bytes) else str(x).encode("utf-8")).hexdigest()


def _cfg(path=None):
    """The versioned, validated accounting config. A malformed/unversioned config is a closed gate."""
    try: c = json.loads(Path(path or AMEND_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e: raise Refused(f"resource config unreadable: {type(e).__name__}: {str(e)[:100]}") from None
    a = c.get("accounting") or {}
    bad = [] if c.get("schema") == CFG_SCHEMA else [f"schema must be {CFG_SCHEMA}"]
    if a.get("mode") != "canonical" or not isinstance(a.get("canonical_store"), str) or not os.path.isabs(a["canonical_store"]): bad.append("accounting.mode=canonical and an absolute accounting.canonical_store are required")
    if a.get("campaign_id") != c.get("campaign_id"): bad.append("accounting.campaign_id must equal campaign_id")
    if bad: raise Refused("resource config invalid: " + "; ".join(bad))
    return c


def canonical_root(): return Path(_cfg()["accounting"]["canonical_store"])


def _real_canonical():
    try: return _norm(json.loads((ROOT / "configs" / "resource_amendment.json").read_text(encoding="utf-8-sig"))["accounting"]["canonical_store"])
    except Exception: return None


def _peek(root, *, passphrase=None, recovery_code=None):
    """Cheap read-only look at a store's live amendment (None when absent/locked/unreadable): never creates anything."""
    return peek_kv(root, LIVE.AMEND, passphrase=passphrase, recovery_code=recovery_code, timeout=5)


def gate_state(*, passphrase=None, recovery_code=None):
    """'fixture' (explicit isolated stubs: live calls refused) | 'active' (canonical amendment v2 recorded: every live dispatch must hold a lease) | 'legacy' (no current amendment, or a test
    process that would otherwise reach the real campaign store: other research sessions keep their old policy)."""
    if _is_fx(None): return "fixture"
    try: root = canonical_root()
    except Refused: return "legacy"
    if "PYTEST_CURRENT_TEST" in os.environ and _norm(root) == _real_canonical(): return "legacy"
    a = _peek(root, passphrase=passphrase, recovery_code=recovery_code)
    return "active" if a and a.get("version", 0) >= 2 and a.get("canonical") else "legacy"


def _open(store_root, *, passphrase=None, recovery_code=None):
    return store_root if hasattr(store_root, "db") else open_store(store_root, passphrase=passphrase, recovery_code=recovery_code)


def _anchor(store_root, fixture=None, key=None, *, passphrase=None, recovery_code=None):
    """-> (Store, owned, K). Live: the canonical store (validated: migrated, identity matches); fixture: the caller's own store."""
    fx = _is_fx(fixture)
    if fx:
        if store_root is None: raise Refused("fixture accounting needs the caller's store")
        s = _open(store_root, passphrase=passphrase, recovery_code=recovery_code)
        cur = s.get(FX.AMEND)
        if cur and not cur.get("fixture"):
            if s is not store_root: s.close()
            raise Refused("fixture/stub accounting refuses a store that holds live accounting (a canonical or copied live store): stubs book only on their own fixture store")
        return s, s is not store_root, FX
    cfg = _cfg(); root = Path(cfg["accounting"]["canonical_store"])
    if "PYTEST_CURRENT_TEST" in os.environ and _norm(root) == _real_canonical():
        raise Refused("tests must not touch the real canonical accounting store: pass fixture=True / set HIVE_RESOURCE_FIXTURE=1, or point AMEND_FILE at a temporary canonical store")
    if hasattr(store_root, "db") and _norm(store_root.root) == _norm(root): s, owned = store_root, False
    else:
        if not (root / "hive.sqlite3").is_file(): raise Refused(f"canonical accounting store {root} does not exist: a missing store is never replaced by a fresh one")
        s, owned = open_store(root, passphrase=passphrase, recovery_code=recovery_code), True
    return s, owned, LIVE


def _release(s, owned):
    if owned: s.close()


def _validate(s, k):
    a = s.get(k.AMEND)
    if not a: raise Refused("no resource amendment recorded in the accounting store: run `hive work resources-migrate`" if not k.fx else "fixture amendment missing")
    if not k.fx and a.get("fixture"): raise Refused("the canonical accounting store holds a FIXTURE amendment: refused")
    if not k.fx:
        c = _cfg()
        if a.get("version", 0) < 2 or not a.get("canonical"): raise Refused("accounting store holds the pre-canonical amendment: run `hive work resources-migrate` (nothing is reset)")
        if a["campaign_id"] != c["campaign_id"] or _norm(a["canonical"]["path"]) != _norm(s.root): raise Refused("accounting store identity mismatch (copied/moved store at the canonical path): refused")
    return a


def _ts(iso):
    import calendar
    return calendar.timegm(time.strptime(iso.replace("+00:00", "Z"), "%Y-%m-%dT%H:%M:%SZ"))


def _campaign(a):
    """An explicit local-only campaign authorization; malformed records fail closed."""
    record = a.get("campaign_authorization")
    if record is None:
        return None
    if (not isinstance(record, dict) or record.get("schema") != "hive-local-campaign-authorization-v1"
            or record.get("campaign_id") != a["campaign_id"]
            or not isinstance(record.get("authorization_id"), str) or not record["authorization_id"].strip()
            or not isinstance(record.get("authority"), str) or not record["authority"].strip()
            or record.get("scope") != "local_campaign" or record.get("aggregate_limits") != "unlimited"
            or type(record.get("paid_api_spend")) is not int or record["paid_api_spend"] != 0
            or type(record.get("planning_target_s")) is not int or record["planning_target_s"] <= 0
            or record.get("planning_target_is_limit") is not False
            or type(record.get("fixture")) is not bool or record["fixture"] != bool(a.get("fixture"))):
        raise Refused("invalid local campaign authorization")
    return None if record.get("closed_at") else record


def campaign_authorization(store_root=None, fixture=None):
    """Read the active authorization without reconciling leases or creating an allowance.

    This record changes only aggregate local campaign limits, never model context,
    per-operation timeouts, dispatch retry identity, hardware admission or spend.
    """
    s, owned, k = _anchor(store_root, fixture)
    try:
        a = s.get(k.AMEND) if k.fx else _validate(s, k)
        return _campaign(a) if a else None
    finally:
        _release(s, owned)


def authorize_campaign(store_root, authorization_id, authority, planning_target_s=14400, fixture=None, now=None):
    """Persist operator-authorized unlimited local campaign usage, preserving all history.

    The planning target is advisory, not an expiration or compute allowance.
    Authorization IDs are immutable and cannot reopen after explicit closure.
    No authorization is inferred from a config change, exhausted limit or restart.
    """
    if (not isinstance(authorization_id, str) or not authorization_id.strip()
            or not isinstance(authority, str) or not authority.strip()
            or type(planning_target_s) is not int or planning_target_s <= 0):
        raise ValueError("campaign authorization needs an id, authority and positive planning target")
    now = int(time.time() if now is None else now)
    s, owned, k = _anchor(store_root, fixture)
    try:
        _validate(s, k) if not k.fx else (s.get(k.AMEND) or _create(s, k, _fx_cfg()))
        with O._txn(s):
            a, u = s.get(k.AMEND), s.get(k.USAGE)
            prior = next((x for x in a.get("campaign_authorizations", []) if x["authorization_id"] == authorization_id), None)
            if prior:
                if (prior["authority"], prior["planning_target_s"]) != (authority, planning_target_s):
                    raise ValueError("authorization id already has different campaign terms")
                return prior
            if _campaign(a):
                raise Refused("a local campaign authorization is already active")
            if any(u["reserved"].values()):
                raise Refused("settle or reconcile outstanding reservations before authorizing a campaign")
            record = {"schema": "hive-local-campaign-authorization-v1", "campaign_id": a["campaign_id"],
                      "authorization_id": authorization_id, "authority": authority,
                      "start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                      "scope": "local_campaign", "aggregate_limits": "unlimited", "paid_api_spend": 0,
                      "planning_target_s": planning_target_s, "planning_target_is_limit": False,
                      "fixture": k.fx, "baseline": dict(u["settled"]), "operator_asserted": True}
            a["campaign_authorization"] = record
            a.setdefault("campaign_authorizations", []).append(record)
            a["history"].append({"at": O._now(), "event": "explicit-local-campaign-authorization", **record})
            s.set(k.AMEND, a)
            return record
    finally:
        _release(s, owned)


def close_campaign_authorization(store_root, authorization_id, reason, fixture=None, now=None):
    """Close the current campaign explicitly; retain original authority and usage."""
    if not authorization_id or not isinstance(reason, str) or not reason.strip():
        raise ValueError("campaign closure needs an authorization id and reason")
    now = int(time.time() if now is None else now)
    s, owned, k = _anchor(store_root, fixture)
    try:
        _validate(s, k)
        with O._txn(s):
            a, u = s.get(k.AMEND), s.get(k.USAGE)
            record = a.get("campaign_authorization")
            _campaign(a)
            if not record or record["authorization_id"] != authorization_id:
                raise Refused("closure does not match the current campaign authorization")
            if record.get("closed_at"):
                return record["closure"]
            if any(u["reserved"].values()):
                raise Refused("settle or reconcile outstanding reservations before closing a campaign")
            closed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            closure = {"authorization_id": authorization_id, "closed_at": closed_at,
                       "reason": reason.strip(), "settled": dict(u["settled"])}
            a["campaign_authorization"] = {**record, "closed_at": closed_at, "closure": closure}
            a["history"].append({"at": O._now(), "event": "local-campaign-authorization-closed", **closure})
            s.set(k.AMEND, a)
            return closure
    finally:
        _release(s, owned)


def _resident_snapshot(models, sdk_root, require_idle, *, capture_dir=None):
    """Read exact resident identity/config only; the existing SDK bridge cannot autoload."""
    import shutil, tempfile
    from . import m2_model as M
    if any(model not in M.list_backends() or M.is_hosted(model) for model in models):
        raise Refused("resident trial requires registered local models")
    settings = json.loads(LMSTUDIO_SETTINGS.read_text(encoding="utf-8-sig"))
    configured_root = settings.get("downloadsFolder")
    if not isinstance(configured_root, str) or not Path(configured_root).is_absolute():
        raise Refused("configured LM Studio model directory is unavailable")
    try: model_root = Path(configured_root).resolve(strict=True)
    except OSError: raise Refused("configured LM Studio model directory is missing") from None
    if not model_root.is_dir(): raise Refused("configured LM Studio model directory is invalid")
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
    node = shutil.which("node")
    sdk_root = sdk_root or os.environ.get("HIVE_LMSTUDIO_SDK_ROOT")
    if not node or not sdk_root:
        raise Refused("resident trial requires the pinned SDK capture bridge")
    rows = json.loads(subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, encoding="utf-8", check=True, timeout=15).stdout)
    if (not isinstance(rows, list) or len(rows) != len(models)
            or {x.get("identifier") for x in rows if isinstance(x, dict)} != set(models)):
        raise Refused("resident inventory does not exactly match the two authorized models")
    result = {}
    for row in rows:
        model = row["identifier"]
        registered = M.apply_backend(M.W.load_policy(), model)["model"]
        reported_path = row.get("path")
        if not isinstance(reported_path, str) or not reported_path or ".." in Path(reported_path).parts:
            raise Refused("resident GGUF path is missing or traverses the configured model root")
        candidate = Path(reported_path)
        if candidate.drive and not candidate.is_absolute(): raise Refused("ambiguous resident GGUF path")
        candidate = candidate if candidate.is_absolute() else model_root / candidate
        expected = Path(registered["file"])
        if not candidate.is_relative_to(model_root) or not expected.is_absolute() or not expected.is_relative_to(model_root):
            raise Refused("resident GGUF path is outside the configured model root")
        try:
            candidate, expected = candidate.resolve(strict=True), expected.resolve(strict=True)
        except OSError: raise Refused("resident GGUF path is missing or cannot be resolved") from None
        if (not candidate.is_relative_to(model_root) or _norm(candidate) != _norm(expected)
                or not candidate.is_file() or type(row.get("sizeBytes")) is not int
                or type(registered.get("bytes")) is not int or row["sizeBytes"] != registered["bytes"]
                or candidate.stat().st_size != registered["bytes"]):
            raise Refused("resident GGUF path/size differs from the registered weight file")
        # lms reports prompt processing and token generation as distinct active
        # states. Admission below still requires a matching live model lease.
        if (row.get("modelKey") != model or row.get("status") not in ("idle", "busy", "processingPrompt", "generating")
                or type(row.get("queued")) is not int or row["queued"] != 0
                or require_idle and row["status"] != "idle"):
            raise Refused("resident model is unknown, queued or not idle as required")
        request = {"action": "capture", "model": model, "sdk_root": str(sdk_root), "allow_mutation": False}
        with tempfile.TemporaryDirectory(prefix="hive-resident-capture-", dir=capture_dir) as folder:
            path = Path(folder) / "capture.json"
            path.write_text(json.dumps(request, allow_nan=False), encoding="utf-8")
            reply = json.loads(subprocess.run([node, str(ROOT / "scripts/lmstudio_lifecycle.mjs"), "--request", str(path)],
                capture_output=True, text=True, encoding="utf-8", check=True, timeout=15).stdout)
        config = reply.get("config")
        if (reply.get("ok") is not True or reply.get("sdk_version") != "2.1.0"
                or reply.get("action") != "capture" or reply.get("model") != model
                or not isinstance(config, dict) or type(row.get("contextLength")) is not int
                or row["contextLength"] < 1 or type(row.get("parallel")) is not int or row["parallel"] < 1
                or type(config.get("contextLength")) is not int or type(config.get("maxParallelPredictions")) is not int
                or config.get("contextLength") != row["contextLength"]
                or config.get("maxParallelPredictions") != row["parallel"]
                or "engineConfigFileContents" in config or "engineCwd" in config
                or (config.get("llamaCppArgumentsOverride") or {}).get("enabled")):
            raise Refused("resident configuration is incomplete or unsupported")
        result[model] = {"modelKey": model, "context_length": row["contextLength"], "parallel": row["parallel"],
                         "status": row["status"], "config": config,
                         "identity": {key: row[key] for key in ("identifier", "modelKey", "contextLength", "parallel", "path",
                                                               "selectedVariant", "sizeBytes", "engineConfigFileEnabled") if key in row},
                         "identity_proof": {"configured_root": str(model_root), "root_source": str(LMSTUDIO_SETTINGS),
                                            "registered_file": str(expected), "reported_file": str(candidate),
                                            "size_bytes": row["sizeBytes"], "pinned_sha256": registered["sha256"],
                                            "scope": "configured-root path/config/size binding; source gateway must verify file hash; not GPU byte attestation"},
                         "config_sha256": _sha(json.dumps(config, sort_keys=True, allow_nan=False))}
    return result


def _resident_uncertain(lease, now=None):
    now = time.time() if now is None else now
    return bool(lease.get("resident_trial_id") and (lease["state"] == "UNKNOWN" or lease.get("outcome") == "unknown"
                or lease["state"] == "RESERVED" and (lease["expires_at"] <= now or _dead(lease, now))))


def _resident_memory(root, count, minimums=None):
    from . import local_profile as LP
    cfg = json.loads(LP.CONFIG.read_text())
    keys = ("gpu_reserve_mib", "incremental_request_mib", "ram_reserve_mib", "disk_reserve_mib")
    if any(type(value) is not int or value <= 0 for source in (cfg, minimums or {}) for key, value in source.items() if key in keys):
        raise Refused("resident request reserves must be positive integers")
    limits = {key: max(cfg[key], (minimums or {}).get(key, 0)) for key in
              keys}
    sample = LP.measure(root)
    if any(type(sample.get(key)) is not int or sample[key] < 0 for key in ("gpu_free_mib", "ram_available_mib", "disk_free_mib")):
        raise Refused("resident memory sample is unavailable or invalid")
    # Count the request buffer conservatively for every outstanding request;
    # the measured resident weights/KV/desktop allocations are counted once.
    for dimension, required in (("gpu_free_mib", limits["gpu_reserve_mib"] + count * limits["incremental_request_mib"]),
                                ("ram_available_mib", limits["ram_reserve_mib"] + count * limits["incremental_request_mib"]),
                                ("disk_free_mib", limits["disk_reserve_mib"])):
        if sample[dimension] < required:
            raise Refused(f"resident trial {dimension} {sample[dimension]} below outstanding-request reserve {required}")
    return {"measured": sample, "limits": limits, "outstanding_requests": count}


def enable_resident_trial(store_root, trial_id, models, seconds, authority, sdk_root=None, now=None):
    """Explicit two-model shared-inference trial; default heavy work remains exclusive."""
    if (not isinstance(trial_id, str) or not trial_id.strip() or not isinstance(authority, str) or not authority.strip()
            or type(seconds) is not int or seconds <= 0 or not isinstance(models, list) or len(models) != 2
            or any(not isinstance(model, str) or not model for model in models) or len(set(models)) != 2):
        raise ValueError("trial needs an id, authority, two distinct models and positive finite seconds")
    now = time.time() if now is None else now
    s, owned, k = _anchor(store_root, False)
    try:
        _validate(s, k)
        _reconcile(s, k, now)
        with O._txn(s):
            a = s.get(k.AMEND)
            authorization = _campaign(a)
            if not authorization: raise Refused("resident trial requires active local campaign authority")
            prior = s.get(RESIDENT_TRIAL + "/" + trial_id)
            if prior:
                if (prior["models"], prior["seconds"], prior["authority"]) != (models, seconds, authority):
                    raise Refused("resident trial id already has different immutable terms")
                return prior
            current = s.get(RESIDENT_TRIAL)
            if current and not current.get("disabled_at") and current["expires_at"] > now:
                raise Refused("another resident trial is active")
            leases = [s.get(k.LEASE + rid) for rid in s.get(k.IDX, [])]
            if s.get(LIFECYCLE_UNKNOWN) or any(l["state"] in ("RESERVED", "UNKNOWN") or _resident_uncertain(l, now) for l in leases):
                raise Refused("resident trial requires settled work and no uncertain lifecycle/inference")
            captured = _resident_snapshot(models, sdk_root, True)
            memory = _resident_memory(s.root, 2)
            record = {"schema": "hive-resident-trial-v1", "trial_id": trial_id, "models": list(models),
                      "authority": authority, "authorization_id": authorization["authorization_id"], "slots": 2,
                      "per_model_limit": 1, "seconds": seconds, "start": now, "expires_at": now + seconds,
                      "sdk_root": str(sdk_root or os.environ.get("HIVE_LMSTUDIO_SDK_ROOT") or ""),
                      "captured": captured, "memory": memory}
            s.set(RESIDENT_TRIAL, record); s.set(RESIDENT_TRIAL + "/" + trial_id, record)
            a["history"].append({"at": O._now(), "event": "resident-trial-enabled", "trial_id": trial_id,
                                 "authority": authority, "models": models, "expires_at": record["expires_at"]})
            s.set(k.AMEND, a)
            return record
    finally:
        _release(s, owned)


def disable_resident_trial(store_root, trial_id, reason):
    """Stop new shared calls; never clear outstanding or uncertain reservations."""
    if not isinstance(reason, str) or not reason.strip(): raise ValueError("trial disable needs a reason")
    s, owned, k = _anchor(store_root, False)
    try:
        _validate(s, k)
        with O._txn(s):
            record = s.get(RESIDENT_TRIAL)
            if not record or record["trial_id"] != trial_id: raise Refused("resident trial id mismatch")
            if record.get("disabled_at"): return record
            record.update(disabled_at=time.time(), disable_reason=reason)
            s.set(RESIDENT_TRIAL, record)
            a = s.get(k.AMEND)
            a["history"].append({"at": O._now(), "event": "resident-trial-disabled", "trial_id": trial_id, "reason": reason})
            s.set(k.AMEND, a)
            return record
    finally:
        _release(s, owned)


def _resident_admission(s, a, trial_id, model_id, i, o, timeout_s, now, others):
    started = time.monotonic()
    trial = s.get(RESIDENT_TRIAL)
    authorization = _campaign(a)
    if (not trial or trial.get("schema") != "hive-resident-trial-v1" or trial.get("trial_id") != trial_id
            or trial.get("slots") != 2 or trial.get("per_model_limit") != 1
            or not authorization or trial.get("authorization_id") != authorization["authorization_id"]
            or trial.get("disabled_at") or now >= trial["expires_at"] or timeout_s > trial["expires_at"] - now):
        raise Refused("resident trial is absent, disabled, expired or does not cover the operation timeout")
    if model_id not in trial["models"]: raise Refused("model is outside the authorized resident trial")
    if any(l.get("resident_trial_id") != trial_id for l in others):
        raise Refused("exclusive local workload is live; resident inference must wait")
    if len(others) >= 2 or any(l.get("model_id") == model_id for l in others):
        raise Refused("resident trial slots occupied (one request per authorized model)")
    captured = _resident_snapshot(trial["models"], trial["sdk_root"], False)
    active_models = {l["model_id"] for l in others}
    for model in trial["models"]:
        saved, actual = trial["captured"][model], captured[model]
        if (any(actual[key] != saved[key] for key in ("modelKey", "context_length", "parallel", "config_sha256", "identity", "identity_proof"))
                or model not in active_models and actual["status"] != "idle"):
            raise Refused("resident model identity/configuration changed or unaccounted inference is active")
    model = captured[model_id]
    if i + o > model["context_length"]:
        raise Refused("complete schema/input plus output exceeds resident effective context")
    profile = _resident_memory(s.root, len(others) + 1, trial["memory"]["limits"])
    if now + (time.monotonic() - started) + timeout_s > trial["expires_at"]:
        raise Refused("resident trial expires before the admitted operation could finish")
    return {"resident_trial_id": trial_id, "model_id": model_id, "context_length": model["context_length"],
            "resident_config_sha256": model["config_sha256"], "desktop_profile": profile}


# ---------------------------------------------------------------- amendment
def _historical(s):
    tot = _zero(); exps = 0; improve = 0; per_base = {}
    for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'operator/discovery/d-%'").fetchall():
        d = s.get(k) or {}; led = d.get("ledger") or {}
        tot["in"] += int(led.get("in_tokens", 0)); tot["out"] += int(led.get("out_tokens", 0)); tot["active_s"] += float(led.get("wall_s", 0)); tot["calls"] += int(led.get("calls", 0)); exps += 1
        imp = (d.get("frozen") or {}).get("improve")
        if imp: improve += 1; b = f"{imp.get('cap_id')}@{imp.get('base_version')}"; per_base[b] = per_base.get(b, 0) + 1
    tot["active_s"] = round(tot["active_s"], 3)
    return {"experiments": exps, "improvement_experiments": improve, "improvements_per_incumbent": per_base, "usage": tot}


def _create(s, k, cfg, campaign_file=None):
    """First-time amendment (never over an existing one). Live: carried ceilings from the campaign file + the one non-renewing calibration for a dimension with no numeric ceiling.
    Fixture: calibration only, flagged."""
    cal = cfg["calibration"]; src, ceil, carried = {}, {}, {}
    if k.fx:
        for d in ("in", "out"): ceil[d], src[d] = 1_000_000, "fixture"   # generous: a stub run consumes nothing real; only the 900 s allocation stays finite for exhaustion tests
        ceil["active_s"], src["active_s"] = cal["active_s"], "fixture"; wend = None
    else:
        cf = json.loads(Path(campaign_file or ROOT / cfg["carry_forward"]["campaign_file"]).read_text(encoding="utf-8-sig"))
        lim = cf.get("limits") or {}
        carried = {"in": lim.get("processed_input_tokens"), "out": lim.get("output_tokens"), "active_s": lim.get("active_compute_s")}
        for d in ("in", "out", "active_s"):
            v = carried[d]
            if isinstance(v, int) and not isinstance(v, bool) and v > 0: ceil[d], src[d] = v, "carried:" + str(cfg["carry_forward"].get(d) or "campaign limits")
            else: ceil[d], src[d] = (cal["active_s"] if d == "active_s" else cal["total_tokens"] // 2), "calibration"
        wend = (cf.get("operating_window") or {}).get("end")
    with O._txn(s):
        if s.get(k.AMEND): return s.get(k.AMEND)
        hist = _historical(s) if not k.fx else {"usage": _zero()}
        base = _zero()
        if not k.fx:
            for d in ("in", "out"):
                if src[d].startswith("carried"): base[d] = hist["usage"][d]
            if src["active_s"].startswith("carried"): base["active_s"] = hist["usage"]["active_s"]
        rec = {"fixture": bool(k.fx), "schema": "hive-resource-amendment-state-v2", "amendment_id": cfg["amendment_id"], "version": 2, "campaign_id": cfg["campaign_id"], "at": O._now(), "authority": cfg["authority"],
               "supersedes": cfg["supersedes"], "retired_caps_history": hist, "ceilings": ceil, "ceiling_source": src, "carried_limits": {d: v for d, v in carried.items() if v},
               "calibration": dict(cal, applies=any(v == "calibration" for v in src.values()), granted_tokens=0, renewed=False,
                                   interpretation="calibration = <=900 active s AND <=32768 combined in+out tokens of NEW usage (after the inherited baseline), counted against this persisted record; "
                                                  "carried campaign token ceilings stay as outer limits; it never renews"),
               "window_end": wend, "lease_s": cfg["lease_s"], "role_limits": cfg["role_limits"], "gpu_concurrency": cfg["gpu_concurrency"], "money": cfg["money"], "grants": [],
               "history": [{"at": O._now(), "event": "created", "version": 2}]}
        if not k.fx: rec["canonical"] = {"path": _norm(s.root), "campaign_id": cfg["campaign_id"], "config_schema": CFG_SCHEMA}
        s.set(k.AMEND, rec); s.set(k.USAGE, {"settled": dict(base), "reserved": _zero(), "baseline": base, "imported": _zero(), "stub": _zero()})
    return s.get(k.AMEND)


def ensure_amendment(store_root, campaign_file=None, amend_file=None, fixture=None, *, passphrase=None, recovery_code=None):
    """The recorded amendment. Fixture: created on first use. Live: must already be migrated into the canonical store (never silently created or replaced)."""
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try:
        if k.fx:
            return s.get(k.AMEND) or _create(s, k, _cfg(amend_file) if amend_file else _fx_cfg(), campaign_file)
        return _validate(s, k)
    finally: _release(s, owned)


def _fx_cfg():
    """Fixture defaults never depend on the live canonical path (a test config may be absent): the calibration values only."""
    try: return _cfg()
    except Refused:
        if Path(AMEND_FILE).is_file():
            return json.loads(Path(AMEND_FILE).read_text(encoding="utf-8-sig"))
        # Explicit fixture mode only: no canonical identity or live-call authority.
        return {"amendment_id": "isolated-fixture-v1", "campaign_id": "isolated-fixture",
                "authority": "explicit fixture mode", "supersedes": [],
                "calibration": {"active_s": 900, "total_tokens": 32768, "renews": False},
                "lease_s": 1800, "role_limits": {"runtime_in": ROLE_IN, "runtime_out": ROLE_OUT, "handoff": 512},
                "gpu_concurrency": 1, "money": {"authorized_usd": 0, "paid_runtime": False}}


def migrate(imports=(), campaign_file=None, canonical=None, *, passphrase=None, recovery_code=None):
    """Explicit, idempotent migration INTO the canonical store: creates the v2 amendment, or upgrades the existing v1 record in place (nothing reset; every counter kept), then appends
    `imports` (scratch stores) classifying each lease by receipt provenance: actual local calls are booked once, stub calls are only counted apart. Returns a report."""
    cfg = _cfg(); root = Path(canonical or cfg["accounting"]["canonical_store"])
    if _norm(root) != _norm(cfg["accounting"]["canonical_store"]): raise Refused("migration target must be the configured canonical store")
    if not (root / "hive.sqlite3").is_file(): raise Refused(f"canonical store {root} does not exist")
    s = open_store(root, passphrase=passphrase, recovery_code=recovery_code); k = LIVE
    try:
        rep = {"canonical": str(root), "imports": []}
        a = s.get(k.AMEND)
        if not a: _create(s, k, cfg, campaign_file); rep["amendment"] = "created"
        elif a.get("version", 1) < 2 or not a.get("canonical"):
            with O._txn(s):
                a = s.get(k.AMEND); u = s.get(k.USAGE)
                a["calibration"] = dict(a.get("calibration") or cfg["calibration"], applies=any(v == "calibration" for v in a["ceiling_source"].values()), granted_tokens=0, renewed=False,
                                        interpretation="calibration = <=900 active s AND <=32768 combined in+out tokens of NEW usage (after the inherited baseline), counted against this persisted record; carried campaign token ceilings stay as outer limits; it never renews")
                a.setdefault("carried_limits", {d: v for d, v in a["ceilings"].items() if a["ceiling_source"][d].startswith("carried")})
                a["canonical"] = {"path": _norm(root), "campaign_id": cfg["campaign_id"], "config_schema": CFG_SCHEMA}
                a["version"] = 2; a["role_limits"] = cfg["role_limits"]
                a["history"] = list(a.get("history") or []) + [{"at": O._now(), "event": "canonical-anchor", "from_version": 1, "kept": {"ceilings": a["ceilings"], "settled": u["settled"]}}]
                u.setdefault("imported", _zero()); u.setdefault("stub", _zero())
                s.set(k.AMEND, a); s.set(k.USAGE, u)
            rep["amendment"] = "upgraded v1 -> v2 in place"
        else: rep["amendment"] = "already v2"
        for src in imports: rep["imports"].append(_import_one(s, k, src))
        u = s.get(k.USAGE); leases = [s.get(k.LEASE + r) for r in s.get(k.IDX, [])]
        base, got = u["baseline"], {"in": u["baseline"]["in"], "out": u["baseline"]["out"], "active_s": u["baseline"]["active_s"]}
        for l in leases:
            if l["state"] == "SETTLED":
                for d in ("in", "out", "active_s"): got[d] += l["settled_usage"][d]
        rep["reconciled"] = {d: (round(got[d], 3), round(u["settled"][d], 3)) for d in ("in", "out", "active_s")}
        rep["reconciled_ok"] = all(abs(got[d] - u["settled"][d]) < 0.01 for d in got)
        rep["settled"], rep["stub"] = u["settled"], u["stub"]
        return rep
    finally: s.close()


def _ro(path):
    return sqlite3.connect(f"file:{Path(path, 'hive.sqlite3').as_posix()}?mode=ro", uri=True, timeout=10)


def _classify(db, src_root, lease):
    """-> (class, evidence). 'stub' only on positive receipt provenance (the job's own model-call log names a loopback stub endpoint); an unprovenanced lease is charged (conservative)."""
    g = lambda key: (lambda r: json.loads(r[0]) if r else None)(db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone())
    op = lease["op_key"]
    if lease["category"] != "local_inference": return "actual", {"basis": f"category {lease['category']}"}
    if op.startswith("sj-"):
        j = g("source/job/" + op.split(":")[0])
        if not j: return "actual", {"basis": "job record missing: charged"}
        try: c = json.loads(Path(src_root, j["contract_ref"]).read_text(encoding="utf-8"))
        except OSError: return "actual", {"basis": "contract unreadable: charged"}
        log = Path(c.get("workdir_root") or Path(src_root) / "source") / op.split(":")[0] / "model" / "model_calls.jsonl"
        if not log.is_file(): return "actual", {"basis": "model-call log missing: charged", "log": str(log)}
        eps = set()
        for ln in log.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try: eps.add(json.loads(ln).get("endpoint"))
                except ValueError: pass
        from urllib.parse import urlparse
        live_port = urlparse(_pol_endpoint()).port
        stub = bool(eps) and all(urlparse(e or "").hostname in ("127.0.0.1", "localhost") and urlparse(e or "").port != live_port for e in eps)
        return ("stub" if stub else "actual"), {"basis": "model-call log endpoints", "log": str(log), "log_sha256": _sha(log.read_bytes()), "endpoints": sorted(e or "" for e in eps)}
    if op.startswith(("skill-improve:", "cap-continuation:")):
        imp = g("skill/imp/" + op.split(":", 1)[1]) or {}
        gen = str((imp.get("delta") or {}).get("generator") or imp.get("generator") or "")
        return ("stub" if "stub" in gen.lower() else "actual"), {"basis": "improvement record generator", "generator": gen or "unrecorded: charged"}
    return "actual", {"basis": "no provenance: charged"}


def _pol_endpoint():
    try: return json.loads((ROOT / "configs" / "m2_campaign_policy.json").read_text(encoding="utf-8-sig"))["model"]["endpoint"]
    except Exception: return "http://localhost:1234/v1"


def _import_one(s, k, src_root):
    iid = "imp-" + _sha(_norm(src_root))[:10]
    if s.get(k.IMPORT + iid): return {"import_id": iid, "state": "already imported", "source": str(src_root)}
    db = _ro(src_root)
    try:
        rows = []
        for (key,) in db.execute("SELECT key FROM kv WHERE key LIKE 'resources/lease/%' ORDER BY key").fetchall():
            l = json.loads(db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()[0])
            if l["state"] != "SETTLED" or l.get("category") not in LOCAL: rows.append(("skipped", l, {"basis": f"state {l['state']}"})); continue
            cls, ev = _classify(db, src_root, l); rows.append((cls, l, ev))
    finally: db.close()
    act, stub, booked, skipped = _zero(), _zero(), [], []
    with O._txn(s):
        if s.get(k.IMPORT + iid): return {"import_id": iid, "state": "already imported", "source": str(src_root)}
        u = s.get(k.USAGE); idx = s.get(k.IDX, [])
        for cls, l, ev in rows:
            use = l.get("settled_usage") or {"in": 0, "out": 0, "active_s": 0.0}
            if cls == "skipped" or s.get(k.OPS + l["op_key"]): skipped.append({"op_key": l["op_key"], "why": ev.get("basis") if cls == "skipped" else "operation key already booked in the canonical store (not double-charged)"}); continue
            tot = stub if cls == "stub" else act
            tot["in"] += use["in"]; tot["out"] += use["out"]; tot["active_s"] = round(tot["active_s"] + use["active_s"], 3); tot["calls"] += 1
            rec = {"op_key": l["op_key"], "orig_rid": l["rid"], "class": cls, "evidence": ev, "usage": use}
            if cls == "stub": booked.append(rec); continue
            rid = "rl-i" + _sha(iid + l["rid"])[:11]
            s.set(k.LEASE + rid, dict(l, rid=rid, imported={"import_id": iid, "from": str(src_root), "orig_rid": l["rid"], "class": cls, "evidence": ev}, pid=None, token=None))
            s.set(k.OPS + l["op_key"], rid); idx.append(rid); booked.append(rec)
        st = u["settled"]
        for d in ("in", "out"): st[d] += act[d]
        st["active_s"] = round(st["active_s"] + act["active_s"], 3); st["calls"] += act["calls"]
        for name, tot in (("imported", act), ("stub", stub)):
            x = u.setdefault(name, _zero())
            for d in ("in", "out", "calls"): x[d] += tot[d]
            x["active_s"] = round(x["active_s"] + tot["active_s"], 3)
        rec = {"import_id": iid, "source": str(src_root), "at": O._now(), "actual": act, "stub": stub, "leases": booked, "skipped": skipped}
        s.set(k.IMPORT + iid, rec); s.set(k.IDX, idx); s.set(k.USAGE, u)
        a = s.get(k.AMEND); a["history"].append({"at": O._now(), "event": "import", "import_id": iid, "source": str(src_root), "actual": act, "stub": stub}); s.set(k.AMEND, a)
    return {"import_id": iid, "state": "imported", "source": str(src_root), "actual": act, "stub": stub, "skipped": skipped}


def open_validation_window(store_root, authorization_id, seconds, tokens, authority, fixture=None, now=None):
    """Record an explicitly authorized window without resetting historical usage.

    Repeating the authorization id returns its original record, even after
    expiry. The new allowance is capped independently of carried headroom.
    """
    if not authorization_id or not authority or type(seconds) is not int or type(tokens) is not int or min(seconds, tokens) <= 0:
        raise ValueError("window needs an authorization id, authority, positive seconds and tokens")
    now = int(time.time() if now is None else now)
    s, owned, k = _anchor(store_root, fixture)
    try:
        _validate(s, k) if not k.fx else (s.get(k.AMEND) or _create(s, k, _fx_cfg()))
        _reconcile(s, k, now)
        with O._txn(s):
            a, u = s.get(k.AMEND), s.get(k.USAGE)
            prior = next((x for x in a.get("validation_windows", []) if x["authorization_id"] == authorization_id), None)
            if prior:
                if (prior["seconds"], prior["tokens"], prior["authority"]) != (seconds, tokens, authority):
                    raise ValueError("authorization id already has different limits")
                return prior
            if any(u["reserved"].values()):
                raise Refused("settle or reconcile outstanding reservations before opening a window")
            previous = a.get("validation_window")
            if previous and not previous.get("closed_at") and now < _ts(previous["end"]):
                raise Refused("an authorized validation window is already active")
            remaining = _balance(a, u)
            if remaining["in"] + remaining["out"] < tokens:
                raise Refused("validation allowance exceeds carried token headroom")
            record = {"authorization_id": authorization_id, "authority": authority,
                      "start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                      "end": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + seconds)),
                      "seconds": seconds, "tokens": tokens, "baseline": dict(u["settled"]),
                      "previous_window_end": a.get("window_end"), "paid_api_spend": 0}
            if a.get("calibration", {}).get("applies"):
                a["calibration"]["granted_tokens"] += max(0, tokens - remaining["tokens_calibration"])
            a["ceilings"]["active_s"] = u["settled"]["active_s"] + seconds
            a["window_end"] = record["end"]
            a["validation_window"] = record
            a.setdefault("validation_windows", []).append(record)
            a["history"].append({"at": O._now(), "event": "explicit-validation-window", **record})
            a["grants"].append({"at": O._now(), "authority": authority, "validation_window": authorization_id, "operator_asserted": True})
            s.set(k.AMEND, a)
            return record
    finally:
        _release(s, owned)


def close_validation_window(store_root, authorization_id, reason, fixture=None, now=None):
    """End an owned validation window early; keep its authorization and all usage."""
    if not authorization_id or not isinstance(reason, str) or not reason.strip():
        raise ValueError("closure needs an authorization id and reason")
    now = int(time.time() if now is None else now)
    s, owned, k = _anchor(store_root, fixture)
    try:
        _validate(s, k)
        _reconcile(s, k, now)
        with O._txn(s):
            a, u = s.get(k.AMEND), s.get(k.USAGE)
            window = a.get("validation_window")
            if not window or window["authorization_id"] != authorization_id:
                raise Refused("closure does not match the current validation authorization")
            if window.get("closed_at"):
                return window["closure"]
            if any(u["reserved"].values()):
                raise Refused("settle or reconcile outstanding reservations before closing a window")
            ended = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(min(now, _ts(window["end"]))))
            closure = {"authorization_id": authorization_id, "authorized_end": window["end"],
                       "effective_end": ended, "reason": reason.strip(), "settled": dict(u["settled"]),
                       "unused_tokens": _balance(a, u)["tokens_window"]}
            # The original validation_windows grant stays immutable. Only the
            # effective gate and append-only closure evidence change.
            a["validation_window"] = {**window, "closed_at": ended, "closure": closure}
            a["window_end"] = ended
            a["history"].append({"at": O._now(), "event": "validation-window-closed", **closure})
            s.set(k.AMEND, a)
            return closure
    finally:
        _release(s, owned)


def grant(store_root, active_s=0, in_tokens=0, out_tokens=0, authority=None, basis=None, fixture=None, *, passphrase=None, recovery_code=None):
    """Raise a legacy finite ceiling (never automatic), without manufacturing authority: token ceilings stay within the campaign's carried limits, active seconds within the
    wall-clock left in the operating window; money is not a grant dimension. Names its authority (operator-asserted, recorded) and the measured basis."""
    if not authority or not isinstance(authority, str): raise ValueError("grant needs an authority string (who/what approved this)")
    if min(active_s, in_tokens, out_tokens) < 0 or not (active_s or in_tokens or out_tokens): raise ValueError("grant needs a positive amount")
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try:
        _validate(s, k) if not k.fx else (s.get(k.AMEND) or _create(s, k, _fx_cfg()))
        with O._txn(s):
            a, u = s.get(k.AMEND), s.get(k.USAGE); c, lim = a["ceilings"], a.get("carried_limits") or {}
            cal = a.get("calibration") or {}
            if cal.get("applies"):   # the calibration allocation grows only within the campaign's carried token headroom; the outer in/out ceilings are untouched
                if in_tokens + out_tokens and lim:
                    head = lim.get("in", 0) + lim.get("out", 0) - u["baseline"]["in"] - u["baseline"]["out"]
                    if cal["total_tokens"] + cal.get("granted_tokens", 0) + in_tokens + out_tokens > head: raise ValueError(f"grant refused: the calibration allocation would exceed the campaign's carried token headroom ({head}): a grant cannot create new resource authority")
            else:
                for d, add in (("in", in_tokens), ("out", out_tokens)):
                    if add and d in lim and c[d] + add > lim[d]: raise ValueError(f"grant refused: {d} ceiling {c[d]}+{add} would exceed the campaign's carried limit {lim[d]} (a grant cannot create new resource authority)")
            if active_s and a.get("window_end") and not k.fx:
                room = u["settled"]["active_s"] + max(0.0, _ts(a["window_end"]) - time.time())
                if c["active_s"] + active_s > room: raise ValueError(f"grant refused: active_s ceiling would exceed the wall-clock left in the operating window ({round(room, 1)} s total)")
            c["active_s"] += active_s
            if cal.get("applies"): a["calibration"]["granted_tokens"] += in_tokens + out_tokens
            else: c["in"] += in_tokens; c["out"] += out_tokens
            a["grants"].append({"at": O._now(), "active_s": active_s, "in": in_tokens, "out": out_tokens, "authority": authority, "basis": basis, "operator_asserted": True})
            s.set(k.AMEND, a)
        return a
    finally: _release(s, owned)


# ---------------------------------------------------------------- leases
def _dead(l, now):
    """Owner dead by pid AND process start token (a reused pid has another start time); a lease with no recorded pid (imported) is never owner-dead."""
    return l.get("pid") is not None and not _lease_alive(l["pid"], l.get("token"), None, now, 0)


def _physical_hold(l, *, include_reserved=False):
    """A coding-harness request (or an opt-in occupancy='until_completion' local request) whose upstream completion was never
    observed keeps occupying its GPU slot. Expiry, owner death or a budget settlement never frees it; only reconcile_harness
    (harness) or its original owner's positive response does. Inventory snapshots never release a local hold."""
    return ((l.get("category") == "coding_harness" or l.get("occupancy") == "until_completion")
            and (l["state"] == "UNKNOWN" or include_reserved and l["state"] == "RESERVED")
            and not l.get("completion_observed"))


def _device(lease):
    return (lease.get("physical_demand") or {}).get("device", "gpu")


def _occupancy_parent(s, k, rid, model, now):
    """A request may use only its own process's already reserved CPU service.

    This joins physical occupancy, not accounting: every request still books and
    settles its own tokens and time. An unknown or dead parent never admits work.
    """
    parent = s.get(k.LEASE + rid) if isinstance(rid, str) else None
    if (not parent or parent.get("state") != "RESERVED" or parent["expires_at"] <= now
            or (parent.get("pid"), parent.get("token")) != (os.getpid(), _start_token(os.getpid()))
            or parent.get("occupancy") != "until_completion" or parent.get("occupancy_parent")
            or parent.get("occupancy_model") != model or not str(model).startswith("peft:")
            or _device(parent) != "cpu" or parent.get("in") or parent.get("out")):
        raise Refused("occupancy parent must be this live owner's pinned CPU service lease")
    return parent


def _live_leases(s, k, now):
    out = []
    for rid in s.get(k.IDX, []):
        l = s.get(k.LEASE + rid)
        if l and ((l["state"] == "RESERVED" and l["expires_at"] > now and not _dead(l, now)) or _physical_hold(l, include_reserved=True)): out.append(l)
    return out


def _balance(a, u):
    c, st, rs = a["ceilings"], u["settled"], u["reserved"]
    rem = {"in": c["in"] - st["in"] - rs["in"], "out": c["out"] - st["out"] - rs["out"], "active_s": round(c["active_s"] - st["active_s"] - rs["active_s"], 3)}
    cal = a.get("calibration") or {}
    if cal.get("applies"):
        b = u["baseline"]
        rem["tokens_calibration"] = cal["total_tokens"] + cal.get("granted_tokens", 0) - (st["in"] + st["out"] - b["in"] - b["out"]) - (rs["in"] + rs["out"])
    window = a.get("validation_window")
    if window:
        b = window["baseline"]
        rem["tokens_window"] = window["tokens"] - (st["in"] + st["out"] - b["in"] - b["out"]) - rs["in"] - rs["out"]
    return rem


def _reconcile(s, k, now):
    moved = []
    with O._txn(s):
        for rid in s.get(k.IDX, []):
            l = s.get(k.LEASE + rid)
            if l and l["state"] == "RESERVED" and (l["expires_at"] <= now or _dead(l, now)):
                l.update(state="UNKNOWN", unknown_at=now, note="expired or owner dead (pid/start token) before settle: charged in full until reconciled"); s.set(k.LEASE + rid, l); moved.append(rid)
    return moved


def reconcile(store_root, now=None, fixture=None, *, passphrase=None, recovery_code=None):
    """A RESERVED lease past its 30 minutes, or whose owner process is dead (pid + start token), becomes UNKNOWN: fully charged until settle() books measured usage."""
    now = time.time() if now is None else now
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try: _validate(s, k) if not k.fx else None; return _reconcile(s, k, now)
    finally: _release(s, owned)


def status(store_root, now=None, fixture=None, *, passphrase=None, recovery_code=None):
    """Envelope, balance, live and unreconciled leases, throughput, money boundary, canonical identity. Fixture amendments are created on first use; a live one must be migrated."""
    from . import disk_admission as DA
    now = time.time() if now is None else now
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try:
        a = (s.get(k.AMEND) or _create(s, k, _fx_cfg())) if k.fx else _validate(s, k)
        _reconcile(s, k, now)
        u = s.get(k.USAGE); leases = [s.get(k.LEASE + r) for r in s.get(k.IDX, [])]
        live = [l for l in leases if l["state"] == "RESERVED"]; settled = [l for l in leases if l["state"] == "SETTLED" and l.get("active_s")]
        tok = sum(l["settled_usage"]["in"] + l["settled_usage"]["out"] for l in settled); sec = sum(l["settled_usage"]["active_s"] for l in settled)
        return {"mode": "fixture" if k.fx else "canonical", "accounting_store": str(s.root),
                "amendment": {"id": a["amendment_id"], "version": a["version"], "campaign_id": a["campaign_id"], "at": a["at"], "supersedes": a["supersedes"], "grants": len(a["grants"])},
                "ceilings": a["ceilings"], "ceiling_source": a["ceiling_source"], "settled": u["settled"], "reserved": u["reserved"], "remaining": _balance(a, u),
                "campaign_authorization": _campaign(a), "aggregate_limits_enforced": _campaign(a) is None,
                "gpu_concurrency": a["gpu_concurrency"],
                "disk": DA.summary(s, k, now),   # per-volume headroom + active disk reservations (disk_admission)
                "resident_trial": s.get(RESIDENT_TRIAL),
                "resident_uncertain_leases": [l["rid"] for l in leases if _resident_uncertain(l, now)],
                "lifecycle_unknown": s.get(LIFECYCLE_UNKNOWN),
                "lifecycle_next_action": ("reconcile the recorded lifecycle operation against verified idle inventory before new work"
                                          if s.get(LIFECYCLE_UNKNOWN) else None),
                "imported_actual": u.get("imported"), "stub_counters": u.get("stub"), "calibration": a.get("calibration"),
                "window_end": a["window_end"], "validation_window": a.get("validation_window"), "background_tokens_remaining": _background_balance(s, k, a), "desktop_profile": s.get("resources/desktop_profile"), "lease_s": a["lease_s"], "live_leases": [l["rid"] for l in live], "unknown_leases": [l["rid"] for l in leases if l["state"] == "UNKNOWN"],
                "physical_holds": [l["rid"] for l in leases if _physical_hold(l)],
                "live_by_device": {device: [l["rid"] for l in _live_leases(s, k, now) if _device(l) == device] for device in ("cpu", "gpu")},
                "throughput": {"tokens_per_active_s": round(tok / sec, 2) if sec else None, "samples": len(settled)}, "retired_caps_history": a["retired_caps_history"],
                "money": dict(a["money"], paid_dispatch="blocked: no reconciled paid accounting at runtime; local inference only")}
    finally: _release(s, owned)


def eligible(store_root, input_tokens=0, output_tokens=0, timeout_s=0, category="maintenance", now=None, fixture=None, physical_demand=None, *, passphrase=None, recovery_code=None):
    """Current envelope/slot readiness for new work -> (ok, why), not a reservation.

    reserve still atomically rechecks occupancy and measures desktop headroom.
    An unreadable envelope is a closed gate.
    """
    now = time.time() if now is None else now
    try: st = status(store_root, now, fixture, passphrase=passphrase, recovery_code=recovery_code)
    except Exception as e: return False, f"resource envelope unavailable: {type(e).__name__}: {str(e)[:160]}"
    try:
        from .local_profile import physical_demand as validate_demand
        demand = validate_demand(physical_demand)
    except ValueError as e:
        return False, str(e)
    return _check(st, input_tokens, output_tokens, timeout_s, category, now, physical_demand=demand)


def _check(st, i, o, t, category, now, physical_demand=None):
    if _BACKGROUND.get() and category == "local_inference": category = "maintenance"
    if category in PAID: return False, "paid dispatch blocked: no reconciled paid accounting (protected verification/recovery reserve preserved); eligible local work may continue"
    if category not in LOCAL: return False, f"unknown resource category {category!r}"
    if t and not 0 < t <= st["lease_s"]: return False, f"timeout {t}s does not fit a {st['lease_s']}s lease"
    if st.get("lifecycle_unknown"):
        return False, f"unresolved model lifecycle {st['lifecycle_unknown']!r}: reconcile the recorded operation against verified idle inventory before new work"
    if st.get("resident_uncertain_leases"):
        return False, "uncertain resident inference requires explicit reconciliation; expiry or trial disable cannot free its slot"
    device = (physical_demand or {}).get("device", "gpu")
    live = st.get("live_by_device", {}).get(device, st.get("live_leases", []) + st.get("physical_holds", []))
    if live and len(live) >= st.get("gpu_concurrency", 1):
        return False, f"another lease is live ({live[0]}): local workload slots occupied; wait for settlement before new work"
    if st.get("campaign_authorization"):
        return True, None
    if st["window_end"] and now > _ts(st["window_end"]): return False, f"campaign operating window ended {st['window_end']}"
    if st["window_end"] and t > _ts(st["window_end"]) - now: return False, "work timeout exceeds remaining operating window"
    r = st["remaining"]
    if category == "maintenance" and st.get("background_tokens_remaining") is not None and i + o > st["background_tokens_remaining"]:
        return False, "background work exceeds its 10 percent validation-token allocation"
    for dim, need in (("in", i), ("out", o), ("active_s", t)):
        if need > r[dim]: return False, f"{dim} remaining {r[dim]} is below the {need} this work reserves (ceiling {st['ceilings'][dim]}, {st['ceiling_source'][dim]}); a larger ceiling needs an explicit grant"
    if "tokens_calibration" in r and i + o > r["tokens_calibration"]:
        return False, f"calibration token allocation remaining {r['tokens_calibration']} is below the {i + o} combined tokens this work reserves; a larger allocation needs an explicit grant"
    if "tokens_window" in r and i + o > r["tokens_window"]:
        return False, f"authorized validation tokens remaining {r['tokens_window']} is below the {i + o} combined tokens this work reserves"
    return True, None


def reserve(store_root, operation_key, input_tokens, output_tokens, timeout_s, category="local_inference", now=None, fixture=None, resident_trial_id=None, model_id=None, _binding=None, hold_model=None, _context=None, physical_demand=None, occupancy_parent=None, *, passphrase=None, recovery_code=None):
    """Reserve full in+out tokens and the timeout BEFORE a model call (live: in the canonical store whatever `store_root` is; None is accepted for live). One live lease at a time
    (gpu_concurrency 1: maintenance yields to a running source job by this). Idempotent per operation_key: the existing reservation is returned (reused=True), never charged twice;
    a caller must NOT dispatch on a reused reservation. Role hard caps: one complete packet <=4096 in / reply <=2048 out for local_inference. -> reservation dict.
    hold_model (opt-in, additive): occupancy='until_completion' for that model. A sent request without a positive response (settle unknown/timeout),
    expiry or owner death keeps the lease UNKNOWN and occupying its slot until its owner's positive response or reconcile_occupancy.
    _context is private to reserve_context: a binding validated inside the transaction, after campaign authorization, that replaces the legacy role caps by the captured resident context."""
    from .local_profile import physical_demand as validate_demand
    physical_demand = validate_demand(physical_demand)
    if physical_demand and physical_demand["device"] == "cpu" and (not isinstance(hold_model, str) or not hold_model.startswith("peft:") or not hold_model[5:]):
        raise Refused("CPU demand requires a pinned peft: model with completion occupancy")
    if occupancy_parent is not None and (category != "local_inference" or _BACKGROUND.get()
            or physical_demand != {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}
            or not hold_model or resident_trial_id is not None or _binding is not None or _context is not None):
        raise Refused("joined occupancy requires foreground CPU inference with no incremental physical demand")
    if physical_demand and physical_demand["device"] == "cpu" and (resident_trial_id is not None or _binding is not None or _context is not None):
        raise Refused("CPU demand cannot change a resident GPU or coding-harness admission")
    if _context is not None and (category != "local_inference" or _is_fx(fixture) or _BACKGROUND.get() or resident_trial_id is not None or _binding is not None
                                 or not isinstance(hold_model, str) or not hold_model):
        raise Refused("resident context admission needs real foreground plain local inference with completion occupancy")
    if hold_model is not None and (not isinstance(hold_model, str) or not hold_model or resident_trial_id is not None or _binding is not None):
        raise Refused("completion occupancy needs a model id and plain local inference (not a resident trial or harness lease)")
    use_current_clock = now is None
    now = time.time() if use_current_clock else now
    if _BACKGROUND.get() and category == "local_inference": category = "maintenance"
    if (resident_trial_id is not None or model_id is not None) and (not resident_trial_id or not model_id or category != "local_inference" or _is_fx(fixture)):
        raise Refused("resident sharing requires explicit trial/model and real foreground local inference")
    for v in (input_tokens, output_tokens, timeout_s):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0: raise ValueError("input_tokens, output_tokens and timeout_s must be non-negative numbers")
    if category in PAID: raise Refused(_check({}, 0, 0, 0, category, now)[1])
    if (category == "coding_harness") != (_binding is not None): raise Refused("coding_harness leases are made only by reserve_harness")
    if category == "local_inference" and _context is None and (input_tokens > ROLE_IN or output_tokens > ROLE_OUT): raise Refused(f"runtime role cap: one complete packet is <= {ROLE_IN} in / {ROLE_OUT} out tokens (asked {int(input_tokens)}/{int(output_tokens)}); nothing was sent")
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try:
        a0 = (s.get(k.AMEND) or _create(s, k, _fx_cfg())) if k.fx else _validate(s, k)
        _reconcile(s, k, now)
        profile = None
        if not resident_trial_id and not k.fx and _norm(s.root) == _real_canonical():
            from . import local_profile
            try: profile = local_profile.check(s.root, category, demand=physical_demand) if physical_demand else local_profile.check(s.root, category)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                raise Refused("desktop profile unavailable or insufficient: " + str(exc)) from None
        with O._txn(s):
            if use_current_clock: now = time.time()
            prior = s.get(k.OPS + operation_key)
            if prior:
                l = s.get(k.LEASE + prior)
                if l and l["state"] in ("RESERVED", "SETTLED", "UNKNOWN"): return dict(l, reused=True)
            lifecycle_unknown = s.get(LIFECYCLE_UNKNOWN)
            if lifecycle_unknown:
                raise Refused(f"unresolved model lifecycle {lifecycle_unknown!r}: reconcile the recorded operation against verified idle inventory before new work")
            leases = [s.get(k.LEASE + rid) for rid in s.get(k.IDX, [])]
            if any(_resident_uncertain(l, now) for l in leases):
                raise Refused("uncertain resident inference requires explicit reconciliation; expiry or trial disable cannot free its slot")
            a, u = s.get(k.AMEND), s.get(k.USAGE)
            st = {"window_end": a["window_end"], "lease_s": a["lease_s"], "remaining": _balance(a, u), "ceilings": a["ceilings"], "ceiling_source": a["ceiling_source"]}
            st["campaign_authorization"] = _campaign(a)
            if _context is not None and (not st["campaign_authorization"] or st["campaign_authorization"]["fixture"] or a.get("fixture")):
                raise Refused("resident context admission requires an active non-fixture local campaign authorization; nothing was sent")
            st["background_tokens_remaining"] = _background_balance(s, k, a)
            ok, why = _check(st, input_tokens, output_tokens, timeout_s, category, now, physical_demand=physical_demand)
            if not ok: raise Refused(why)
            device = (physical_demand or {}).get("device", "gpu")
            others = [l for l in _live_leases(s, k, now) if _device(l) == device]
            if occupancy_parent is not None:
                _occupancy_parent(s, k, occupancy_parent, hold_model, now)
                others = [l for l in others if l["rid"] != occupancy_parent]
            resident = None
            if resident_trial_id:
                resident = _resident_admission(s, a, resident_trial_id, model_id, input_tokens, output_tokens, timeout_s, now, others)
            elif len(others) >= a["gpu_concurrency"]:
                raise Refused(f"another lease is live ({others[0]['rid']}, op {others[0]['op_key']}): one local workload at a time; wait for its settle or its 30-minute expiry")
            rid = k.prefix + uuid.uuid4().hex[:12]
            l = {"rid": rid, "op_key": operation_key, "state": "RESERVED", "category": category, "in": int(input_tokens), "out": int(output_tokens), "timeout_s": timeout_s,
                 "reserved_at": now, "expires_at": now + a["lease_s"], "pid": os.getpid(), "token": _start_token(os.getpid()), "fixture": k.fx}
            if resident:
                l.update(resident)
            if hold_model:
                l.update(occupancy="until_completion", occupancy_model=hold_model)
            if physical_demand:
                l["physical_demand"] = physical_demand
            if occupancy_parent is not None:
                l["occupancy_parent"] = occupancy_parent
            if _binding:
                l.update(_binding(s, k, i=input_tokens, o=output_tokens))   # validated inside this same transaction
            if _context:
                l.update(_context(s, k, i=input_tokens, o=output_tokens))   # likewise: the only way past the legacy role caps
            if st["campaign_authorization"]:
                l["campaign_authorization_id"] = st["campaign_authorization"]["authorization_id"]
            if profile:
                l["desktop_profile"] = profile
                s.set("resources/desktop_profile", profile)
            u["reserved"]["in"] += l["in"]; u["reserved"]["out"] += l["out"]; u["reserved"]["active_s"] += timeout_s
            s.set(k.LEASE + rid, l); s.set(k.OPS + operation_key, rid); s.set(k.IDX, s.get(k.IDX, []) + [rid]); s.set(k.USAGE, u)
            return l
    finally: _release(s, owned)


def reserve_harness(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, context_length, invocation_id, fixture=None, now=None, sdk_root=None, capture_dir=None):
    """One coding-harness HTTP request against the CURRENT resident model (P03 proxy). Category coding_harness: the
    4096/2048 role caps do not apply; instead input+output <= the captured resident context_length, and model_id and
    context_length must equal the live resident identity/config (no load, no swap, require idle). Campaign balance,
    exclusive gpu_concurrency, lifecycle-unknown refusal and the desktop profile apply exactly as for local inference.
    Other callers and their role caps are unchanged. -> lease with model_id, context_length, parallel,
    resident_config_sha256, invocation_id. Settle it only with settle_harness."""
    if not isinstance(model_id, str) or not model_id or type(context_length) is not int or context_length < 1 or not isinstance(invocation_id, str) or not invocation_id:
        raise ValueError("reserve_harness needs model_id, integer context_length and invocation_id")
    if input_tokens + output_tokens > context_length:
        raise Refused(f"harness request {int(input_tokens)}+{int(output_tokens)} tokens exceeds the resident context {context_length}; nothing was sent")
    prior = operation(store_root, operation_key, fixture=fixture)
    if prior and prior.get("state") in ("RESERVED", "SETTLED", "UNKNOWN"):
        return dict(prior, reused=True)
    capture = {key: value for key, value in dict(sdk_root=sdk_root, capture_dir=capture_dir).items() if value is not None}
    # Native inventory/config reads can take seconds. Never hold the Store's write lock across them.
    # These failures precede any reservation or dispatch, so they are refusals, not unknown effects.
    try:
        snap = _harness_snapshot(model_id, fixture=_is_fx(fixture), **capture)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Refused(f"resident capture unavailable; nothing was reserved or sent: {type(exc).__name__}: {str(exc)[:240]}") from None
    captured_at = time.monotonic()
    def binding(s, k, i, o):
        if time.monotonic() - captured_at > 30:
            raise Refused("resident capture expired while waiting for resource admission; nothing was sent")
        if snap.get("modelKey") != model_id or snap.get("context_length") != context_length:
            raise Refused(f"resident identity differs: requested {model_id}/{context_length}, resident {snap.get('modelKey')}/{snap.get('context_length')}")
        if i + o > snap["context_length"]:
            raise Refused("harness request exceeds the captured resident context")
        return {"model_id": model_id, "context_length": snap["context_length"], "parallel": snap.get("parallel"),
                "resident_config_sha256": snap.get("config_sha256"), "resident_identity_sha256": snap.get("identity_sha256"),
                "resident_capture_ref": s.put_artifact({"kind": "coding_harness_resident_capture", "snapshot": snap}),
                "invocation_id": invocation_id, "harness": True}
    return reserve(store_root, operation_key, input_tokens, output_tokens, timeout_s, category="coding_harness", now=now, fixture=fixture, _binding=binding)


def reserve_context(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, invocation_id, sdk_root=None, capture_dir=None, deadline=None):
    """Ordinary foreground local inference whose complete packet may exceed the legacy 4096/2048 role caps, up to the ACTUAL effective context of the one
    resident model (additive; other callers and roles keep their caps). Category stays local_inference; the lease carries resident_context=True plus the
    exact model/context/config/identity/capture-ref/invocation binding captured from the live resident (_harness_snapshot: logical LM Studio identity and
    full load config, never a physical-file or GPU attestation) and occupancy 'until_completion' (an uncertain send keeps its slot across expiry and
    death). Needs an ACTIVE non-fixture local campaign authorization, checked inside the admission transaction. input+output must fit the captured
    context; the gateway re-validates the canonical lease before it lets a request past the legacy caps. Settle with settle(); never idle inventory.
    capture_dir (the caller's admitted directory) is required unless the capture is injected by a test seam."""
    if not isinstance(model_id, str) or not model_id or not isinstance(invocation_id, str) or not invocation_id:
        raise ValueError("reserve_context needs model_id and invocation_id")
    if _is_fx(None) or _BACKGROUND.get():
        raise Refused("resident context admission is real foreground local inference only (no fixture or background work)")
    prior = operation(store_root, operation_key)
    if prior and prior.get("state") in ("RESERVED", "SETTLED", "UNKNOWN"):
        return dict(prior, reused=True)
    capture = {key: value for key, value in dict(sdk_root=sdk_root, capture_dir=capture_dir).items() if value is not None}
    if deadline is not None:
        _capture_timeout(deadline)
        capture["deadline"] = deadline
    # Native inventory/config reads can take seconds: never inside the Store's write lock. Failures precede any reservation or dispatch.
    from . import roster
    lane = (roster.entry(model_id) or {}).get("engine") == "basalt" or roster.limits(model_id) != roster.everyday_limits()
    if lane:
        top = roster.limits(model_id)
        if input_tokens > top[0] or output_tokens > top[1]:
            raise Refused(f"{model_id} takes at most {top[0]} in / {top[1]} out tokens per request (asked {int(input_tokens)}/{int(output_tokens)}); nothing was sent")
    try:
        snap = _lane_snapshot(model_id, deadline) if lane else _harness_snapshot(model_id, fixture=False, **capture)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Refused(f"resident capture unavailable; nothing was reserved or sent: {type(exc).__name__}: {str(exc)[:240]}") from None
    captured_at = time.monotonic()
    def context(s, k, i, o):
        _capture_timeout(deadline)
        if time.monotonic() - captured_at > 30:
            raise Refused("resident capture expired while waiting for resource admission; nothing was sent")
        if (snap.get("modelKey") != model_id or type(snap.get("context_length")) is not int or snap["context_length"] < 1
                or not snap.get("config_sha256") or not snap.get("identity_sha256")):
            raise Refused(f"resident identity differs or is incomplete: requested {model_id}, resident {snap.get('modelKey')}")
        if i + o > snap["context_length"]:
            raise Refused(f"resident context request {int(i)}+{int(o)} tokens exceeds the captured effective context {snap['context_length']}; nothing was sent")
        proof = snap.get("identity_proof") or {}
        return {"resident_context": True, **({"lane": True} if lane else {}), "model_id": model_id, "context_length": snap["context_length"], "parallel": snap.get("parallel"),
                "resident_config_sha256": snap["config_sha256"], "resident_identity_sha256": snap["identity_sha256"],
                "resident_capture_ref": s.put_artifact({"kind": "resident_context_capture", "snapshot": snap}), "invocation_id": invocation_id,
                "resident_proof_scope": proof.get("scope"), "resident_physical_binding": (proof.get("physical_binding") or {}).get("status")}
    return reserve(store_root, operation_key, input_tokens, output_tokens, timeout_s, category="local_inference", hold_model=model_id, _context=context)


LANE_PROOF_SCOPE = ("loopback report of the server (Basalt /health, or the LM Studio model list: model id, context, loaded) while hive.gpu_swap holds the card for it; the file "
                    "sha256 is the registered pin, NOT a GPU byte attestation")


def _lane_snapshot(model_id, deadline=None, cfg=None):
    """The live identity and context of an approved member with its own limits (read-only GET; the model is not called)."""
    from . import gpu_swap, roster
    from . import m2_model as M
    import urllib.request
    e = roster.entry(model_id, cfg) or {}
    if gpu_swap.running(cfg) != model_id:
        raise Refused(f"{model_id} is not on the GPU under hive.gpu_swap")
    base = str(e.get("endpoint") or "").rstrip("/").removesuffix("/v1")
    lmstudio = e.get("engine") == "lmstudio"
    live = json.loads(M._local_response(urllib.request.Request(base + ("/api/v0/models" if lmstudio else "/health")), _capture_timeout(deadline)))
    if lmstudio:
        row = next((r for r in live.get("data") or [] if r.get("id") == model_id), {})
        live = {"loaded": row.get("state") == "loaded", "model": row.get("id"), "max_context": row.get("loaded_context_length")}
    context = live.get("max_context")
    if live.get("loaded") is not True or live.get("model") != model_id or type(context) is not int or context < 1:
        raise Refused(f"the lane does not serve {model_id}: loaded={live.get('loaded')}, model={live.get('model')!r}, max_context={context!r}")
    if context != e.get("context"):
        raise Refused(f"context mismatch: the lane runs {context} tokens, HIVE's pin says {e.get('context')}")
    config = {"engine": e.get("engine"), "contextLength": context, "max_in": e.get("max_in"), "max_out": e.get("max_out")}
    identity = {"identifier": model_id, "modelKey": model_id, "endpoint": e["endpoint"], "file": e.get("file"), "bytes": e.get("bytes"), "sha256": e.get("sha256")}
    proof = {"scope": LANE_PROOF_SCOPE, "physical_binding": {"status": "registered-pin"}}
    return {"modelKey": model_id, "context_length": context, "parallel": 1, "status": "loaded", "config": config, "identity": identity, "identity_proof": proof,
            "identity_sha256": _sha(json.dumps(identity, sort_keys=True)), "config_sha256": _sha(json.dumps(config, sort_keys=True))}


def settle_stopped_lane(model_id, evidence):
    """Settle every uncertain lane lease of `model_id` at its full reservation. ONLY for hive.gpu_swap after the lane's server process is proven stopped:
    unlike an idle inventory, a dead server proves that no request is still running. -> [rids]"""
    s, owned, k = _anchor(None, False)
    try:
        _reconcile(s, k, time.time())
        done = []
        with O._txn(s):
            for rid in s.get(k.IDX, []):
                l = s.get(k.LEASE + rid)
                if l and l.get("lane") and l.get("model_id") == model_id and l["state"] == "UNKNOWN":
                    l.update(completion_evidence=evidence, completion_at=time.time())
                    _settle_txn(s, k, l, None, None, l["timeout_s"], "lane_stopped")
                    done.append(rid)
        return done
    finally: _release(s, owned)


HARNESS_PROOF_SCOPE = ("LM Studio API logical identity + full load config of the single resident instance (lms ps + SDK 2.1.0 getModelInfo/getLoadConfig/listLoaded, "
                       "read twice around the capture); NOT a GPU byte attestation and, for a logical bundle, NOT a physical-file binding (the supported interface exposes no file mapping)")


def _capture_timeout(deadline=None):
    remaining = 15 if deadline is None else min(15, deadline - time.monotonic())
    if remaining <= 0: raise Refused("resident capture/setup deadline exhausted; nothing was sent")
    return remaining


def _lms_resident_rows(lms, deadline=None):
    return json.loads(subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_capture_timeout(deadline),
                                     stdin=subprocess.DEVNULL).stdout)


def _harness_snapshot(model_id, fixture=False, *, sdk_root=None, capture_dir=None, deadline=None):
    """Exact CURRENT single-resident identity + complete load config for coding_harness (read-only; never loads, unloads or calls the model).
    Unlike _resident_snapshot (raw-GGUF two-model trial, unchanged) this accepts what installed LM Studio really reports: a logical bundle
    (`path` == modelKey, selectedVariant `<key>@<quant>`, sizeBytes of the bundle) as well as a physical GGUF path. A physical path keeps the strict
    registered-file/size equality; a logical bundle is NEVER compared to the registered GGUF (their sizes legitimately differ) and is recorded as
    physical_binding 'unverified'. Fixture stores must inject this seam. capture_dir (REQUIRED) is the caller's admitted directory: the node child's
    temp lives inside it and the child has exited before this returns."""
    import shutil, tempfile
    from . import m2_model as M
    if fixture:
        raise Refused("fixture harness admission needs an injected resident snapshot (resource_leases._harness_snapshot)")
    if model_id not in M.list_backends() or M.is_hosted(model_id):
        raise Refused("harness admission requires a registered local model")
    if not capture_dir or not Path(capture_dir).is_dir():
        raise Refused("harness resident capture needs an existing admitted capture directory")
    settings = json.loads(LMSTUDIO_SETTINGS.read_text(encoding="utf-8-sig"))
    configured_root = settings.get("downloadsFolder")
    if not isinstance(configured_root, str) or not Path(configured_root).is_absolute():
        raise Refused("configured LM Studio model directory is unavailable")
    try: model_root = Path(configured_root).resolve(strict=True)
    except OSError: raise Refused("configured LM Studio model directory is missing") from None
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
    node = shutil.which("node")
    sdk_root = sdk_root or os.environ.get("HIVE_LMSTUDIO_SDK_ROOT")
    if not node or not sdk_root:
        raise Refused("harness resident capture requires the pinned SDK capture bridge")
    registered = M.apply_backend(M.W.load_policy(), model_id)["model"]

    def one(rows):
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or rows[0].get("identifier") != model_id or rows[0].get("modelKey") != model_id):
            raise Refused("resident inventory is not exactly the one expected model")
        row = rows[0]
        if (row.get("type") != "llm" or row.get("format") != "gguf" or row.get("status") != "idle" or type(row.get("queued")) is not int
                or row["queued"] != 0 or type(row.get("contextLength")) is not int or row["contextLength"] < 1
                or type(row.get("parallel")) is not int or row["parallel"] < 1 or type(row.get("sizeBytes")) is not int or row["sizeBytes"] < 1):
            raise Refused("resident model is not an idle, unqueued gguf llm with integer context/parallel/size")
        if row.get("engineConfigFileEnabled"): raise Refused("resident engine config file is enabled: unsupported")
        return row
    timing = {"deadline": deadline} if deadline is not None else {}
    row = one(_lms_resident_rows(lms, **timing))
    reported_path = row.get("path")
    if (not isinstance(reported_path, str) or not reported_path or ".." in Path(reported_path).parts
            or (Path(reported_path).drive and not Path(reported_path).is_absolute())):
        raise Refused("resident path is missing, ambiguous or traverses the configured model root")
    candidate = model_root / reported_path if not Path(reported_path).is_absolute() else Path(reported_path)
    try: physical = candidate.is_file()
    except OSError: physical = False
    expected = Path(registered["file"])
    if physical:   # raw GGUF: the strict path + size binding of the resident trial
        try: candidate, expected = candidate.resolve(strict=True), expected.resolve(strict=True)
        except OSError: raise Refused("resident GGUF path is missing or cannot be resolved") from None
        if (not candidate.is_relative_to(model_root) or _norm(candidate) != _norm(expected) or row["sizeBytes"] != registered.get("bytes")
                or candidate.stat().st_size != registered.get("bytes")):
            raise Refused("resident GGUF path/size differs from the registered weight file")
        binding = {"status": "path-and-size-matched", "reported_file": str(candidate), "registered_file": str(expected), "size_bytes": row["sizeBytes"]}
    else:          # logical bundle: identity by API only; nothing is inferred about the physical file
        if reported_path != model_id or not str(row.get("selectedVariant") or "").startswith(model_id + "@") or row.get("indexedModelIdentifier") != model_id:
            raise Refused("resident logical identity (path/selectedVariant/indexedModelIdentifier) does not match the expected model")
        binding = {"status": "unverified", "reason": "logical bundle: LM Studio exposes no physical-file mapping", "registered_file": str(expected),
                   "registered_bytes": registered.get("bytes"), "reported_bundle_bytes": row["sizeBytes"], "pinned_sha256": registered.get("sha256")}
    request = {"action": "capture", "model": model_id, "sdk_root": str(sdk_root), "allow_mutation": False, "include_info": True}
    with tempfile.TemporaryDirectory(prefix="hive-harness-capture-", dir=capture_dir) as folder:
        # No request file in the model child's TEMP, and no inherited API keys or NODE_OPTIONS.
        env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "OS", "SYSTEMDRIVE")}
        env.update(TEMP=folder, TMP=folder, TMPDIR=folder, HOME=folder, USERPROFILE=folder)
        reply = json.loads(subprocess.run([node, str(ROOT / "scripts/lmstudio_lifecycle.mjs"), "--request", "-"], capture_output=True, text=True,
                                          input=json.dumps(request, allow_nan=False), encoding="utf-8", check=True, timeout=_capture_timeout(deadline), env=env, cwd=folder).stdout)
    row_after = one(_lms_resident_rows(lms, **timing))
    ident = ("identifier", "modelKey", "contextLength", "parallel", "path", "selectedVariant", "sizeBytes", "indexedModelIdentifier", "engineConfigFileEnabled")
    config, info, loaded = reply.get("config"), reply.get("info"), reply.get("loaded")
    if (reply.get("ok") is not True or reply.get("sdk_version") != "2.1.0" or reply.get("action") != "capture" or reply.get("model") != model_id
            or not isinstance(config, dict) or not isinstance(info, dict) or any(row_after.get(key) != row.get(key) for key in ident)):
        raise Refused("resident capture is incomplete or the resident changed during capture")
    if (loaded != [{"identifier": model_id, "path": reported_path}] or info.get("identifier") != model_id or info.get("modelKey") != model_id
            or info.get("path") != reported_path or info.get("sizeBytes") != row["sizeBytes"] or info.get("contextLength") != row["contextLength"]
            or info.get("selectedVariant") != row.get("selectedVariant") or not isinstance(info.get("instanceReference"), str) or not info["instanceReference"]):
        raise Refused("SDK resident identity disagrees with lms ps")
    if (type(config.get("contextLength")) is not int or type(config.get("maxParallelPredictions")) is not int
            or config["contextLength"] != row["contextLength"] or config["maxParallelPredictions"] != row["parallel"]
            or "engineConfigFileContents" in config or "engineCwd" in config or row.get("engineConfigFileEnabled")
            or (config.get("llamaCppArgumentsOverride") or {}).get("enabled")):
        raise Refused("resident configuration is incomplete or unsupported")
    identity = {key: row[key] for key in ident if key in row}
    identity["instanceReference"] = info["instanceReference"]
    proof = {"scope": HARNESS_PROOF_SCOPE, "sdk_version": reply["sdk_version"], "physical_binding": binding, "root_source": str(LMSTUDIO_SETTINGS),
             "configured_root": str(model_root), "loaded": loaded, "identity_sha256": _sha(json.dumps(identity, sort_keys=True, allow_nan=False))}
    return {"modelKey": model_id, "context_length": row["contextLength"], "parallel": row["parallel"], "status": row["status"], "config": config,
            "identity": identity, "identity_proof": proof, "identity_sha256": proof["identity_sha256"],
            "config_sha256": _sha(json.dumps(config, sort_keys=True, allow_nan=False))}


def settle_harness(store_root, reservation_id, input_tokens, output_tokens, active_seconds, *, completion_observed, outcome):
    """Settle one coding-harness request.
    completion_observed=True  : the upstream request is physically finished (final response received, or the server
                                reports the model idle with nothing queued). The GPU slot is released. Missing usage
                                (input/output None) is charged at the full reservation: outcome 'finished_without_usage'.
    completion_observed=False : the request may still be running upstream (client abort, timeout, broken connection).
                                The lease becomes UNKNOWN: charged in full AND still occupying its slot until
                                reconcile_harness records completion evidence. `outcome` is kept as the reported cause."""
    if type(completion_observed) is not bool: raise ValueError("completion_observed must be True or False")
    fx = str(reservation_id).startswith("rf-")
    s, owned, k = _anchor(store_root, fx)
    try:
        with O._txn(s):
            l = s.get(k.LEASE + reservation_id)
            if not l: raise KeyError(f"no such reservation {reservation_id!r}")
            if l.get("category") != "coding_harness": raise Refused("settle_harness only settles coding_harness leases")
            if l["state"] == "SETTLED": return l
            if not completion_observed:
                l.update(state="UNKNOWN", unknown_at=time.time(), reported_outcome=outcome, completion_observed=False,
                         note="upstream completion not observed: full charge and physical slot held until reconcile_harness")
                s.set(k.LEASE + reservation_id, l)
                return l
            return _settle_txn(s, k, l, input_tokens, output_tokens, active_seconds, outcome)
    finally: _release(s, owned)


def reconcile_harness(store_root, reservation_id, *, evidence, input_tokens=None, output_tokens=None, active_seconds=None):
    """Release an UNKNOWN harness hold once completion is OBSERVED (e.g. `lms ps` shows the exact resident model idle
    with queued 0, or the native session log shows the final turn). Evidence is retained; usage without measurement is
    booked at the full reservation, never refunded."""
    if not evidence: raise ValueError("reconcile_harness needs completion evidence")
    fx = str(reservation_id).startswith("rf-")
    s, owned, k = _anchor(store_root, fx)
    try:
        with O._txn(s):
            l = s.get(k.LEASE + reservation_id)
            if not l or l.get("category") != "coding_harness": raise Refused("reconcile_harness only reconciles coding_harness leases")
            if l["state"] == "SETTLED": return l
            l.update(completion_observed=True, completion_evidence=evidence, completion_at=time.time())
            return _settle_txn(s, k, l, input_tokens, output_tokens, active_seconds if active_seconds is not None else l["timeout_s"],
                               "finished_without_usage" if input_tokens is None or output_tokens is None else "ok")
    finally: _release(s, owned)


OCCUPANCY_PROOF_SCOPE = "An idle model inventory is not per-request terminal evidence and cannot release an uncertain send."


def reconcile_occupancy(store_root, reservation_id, *, authority):
    """Read back a positively settled held lease. UNKNOWN stays charged: the installed local interface has no
    invocation-bound terminal probe. An idle/empty inventory, elapsed timeout or dead caller does not prove completion.
    Its original live owner can still settle a late positive response through settle; no new request is dispatched."""
    if not isinstance(authority, str) or not authority.strip(): raise ValueError("reconcile_occupancy needs an authority")
    fx = str(reservation_id).startswith("rf-")
    s, owned, k = _anchor(store_root, fx)
    try:
        _reconcile(s, k, time.time())
        l = s.get(k.LEASE + reservation_id)
        if not l or l.get("occupancy") != "until_completion": raise Refused("reconcile_occupancy only reconciles until-completion leases")
        if l["state"] == "SETTLED": return l
        if not _physical_hold(l): raise Refused(f"lease is {l['state']} with a live owner: it settles through its owner, not reconciliation")
        raise Refused("uncertain request remains held: invocation-bound completion evidence is unavailable; an idle server snapshot is insufficient")
    finally: _release(s, owned)


def _settle_txn(s, k, l, input_tokens, output_tokens, active_seconds, outcome):
    full = input_tokens is None or output_tokens is None
    u = s.get(k.USAGE)
    u["reserved"]["in"] -= l["in"]; u["reserved"]["out"] -= l["out"]; u["reserved"]["active_s"] -= l["timeout_s"]
    used = {"in": l["in"] if full else int(input_tokens), "out": l["out"] if full else int(output_tokens), "active_s": round(float(active_seconds), 3)}
    st = u["settled"]; st["in"] += used["in"]; st["out"] += used["out"]; st["active_s"] = round(st["active_s"] + used["active_s"], 3); st["calls"] += 1
    l.update(state="SETTLED", outcome="finished_without_usage" if full and outcome in ("ok", "unknown") else outcome, settled_at=time.time(),
             settled_usage=used, active_s=used["active_s"], completion_observed=True)
    s.set(k.LEASE + l["rid"], l); s.set(k.USAGE, u)
    return l


def settle(store_root, reservation_id, input_tokens, output_tokens, active_seconds, outcome, *, passphrase=None, recovery_code=None):
    """Release the reservation and book MEASURED usage (excess over the reservation is booked as measured, never hidden). outcome: ok | timeout | error | cancelled | unknown.
    'unknown' keeps the full reservation charged. Routes by reservation id (rf-... = fixture on the caller's store, else canonical). Idempotent."""
    fx = str(reservation_id).startswith("rf-")
    s, owned, k = _anchor(store_root, fx, passphrase=passphrase, recovery_code=recovery_code)
    try:
        with O._txn(s):
            l = s.get(k.LEASE + reservation_id)
            if not l: raise KeyError(f"no such reservation {reservation_id!r}")
            if l["state"] == "SETTLED": return l
            if l.get("category") == "coding_harness" and outcome != "unknown":
                raise Refused('coding_harness completion requires settle_harness or reconcile_harness evidence')
            if l.get("category") == "coding_harness" and outcome == "unknown":
                # Never let an ordinary unknown settlement free a harness slot whose upstream may still be running.
                l.update(state="UNKNOWN", unknown_at=time.time(), reported_outcome=outcome, completion_observed=False,
                         note="settle(unknown) on a harness lease: full charge and physical slot held until reconcile_harness")
                s.set(k.LEASE + reservation_id, l)
                return l
            if l.get("occupancy") == "until_completion":
                if outcome in ("unknown", "timeout"):   # sent, no positive response: the request may still run upstream
                    l.update(state="UNKNOWN", unknown_at=l.get("unknown_at") or time.time(), reported_outcome=outcome, completion_observed=False,
                             note="until-completion lease without a positive response: full charge and physical slot held until reconcile_occupancy")
                    s.set(k.LEASE + reservation_id, l)
                    return l
                if any((child := s.get(k.LEASE + rid)) and child.get("occupancy_parent") == reservation_id
                       and child.get("state") in ("RESERVED", "UNKNOWN") for rid in s.get(k.IDX, [])):
                    raise Refused("CPU service still has unfinished joined requests; retain its occupancy")
                if l["state"] == "UNKNOWN" and (l.get("pid"), l.get("token")) != (os.getpid(), _start_token(os.getpid())):
                    raise Refused("until-completion hold: only its owner's positive response releases it; idle inventory is not completion proof")
            u = s.get(k.USAGE)
            u["reserved"]["in"] -= l["in"]; u["reserved"]["out"] -= l["out"]; u["reserved"]["active_s"] -= l["timeout_s"]
            used = {"in": l["in"], "out": l["out"], "active_s": float(l["timeout_s"])} if outcome == "unknown" else {"in": int(input_tokens), "out": int(output_tokens), "active_s": round(float(active_seconds), 3)}
            st = u["settled"]; st["in"] += used["in"]; st["out"] += used["out"]; st["active_s"] = round(st["active_s"] + used["active_s"], 3); st["calls"] += 1
            l.update(state="SETTLED", outcome=outcome, settled_at=time.time(), settled_usage=used, active_s=used["active_s"])
            s.set(k.LEASE + reservation_id, l); s.set(k.USAGE, u)
            return l
    finally: _release(s, owned)


def operation(store_root, operation_key, fixture=None, *, reconcile=True, passphrase=None, recovery_code=None):
    """The reservation (any state) recorded for an operation key, else None. Lets a caller reconcile an uncertain send instead of dispatching again."""
    s, owned, k = _anchor(store_root, fixture, passphrase=passphrase, recovery_code=recovery_code)
    try:
        _reconcile(s, k, time.time()) if reconcile and (k.fx or s.get(k.AMEND)) else None
        rid = s.get(k.OPS + operation_key)
        return s.get(k.LEASE + rid) if rid else None
    finally: _release(s, owned)


def confirm_not_dispatched(store_root, reservation_id, authority, evidence, active_s=0):
    """Operator reconciliation of a conservatively charged UNKNOWN outcome.

    Keep the original charge and proof in the lease history. Successful usage
    cannot be refunded here; reusing its operation key remains prohibited.
    """
    if not authority or not evidence or active_s < 0:
        raise ValueError("reconciliation needs authority, evidence and elapsed time")
    s, owned, k = _anchor(store_root, reservation_id.startswith("rf-"))
    try:
        with O._txn(s):
            lease = s.get(k.LEASE + reservation_id)
            if lease.get("outcome") == "not_dispatched": return lease
            if lease.get("state") != "SETTLED" or lease.get("outcome") != "unknown":
                raise Refused("only an uncertain settled charge can be reconciled this way")
            old = lease["settled_usage"]
            new = {"in": 0, "out": 0, "active_s": round(active_s, 3)}
            usage = s.get(k.USAGE)
            for dimension in new:
                usage["settled"][dimension] += new[dimension] - old[dimension]
            lease.setdefault("reconciliations", []).append({"before": old, "after": new, "authority": authority,
                                                           "evidence": evidence, "at": O._now()})
            lease.update(settled_usage=new, active_s=new["active_s"], outcome="not_dispatched")
            s.set(k.LEASE + reservation_id, lease); s.set(k.USAGE, usage)
            return lease
    finally:
        _release(s, owned)


def validate_ticket(ticket, now=None):
    """A ticket is the explicit hand-off of ONE reservation made by this process to the Model dispatch boundary (no second reservation). Valid only while the lease is RESERVED, unexpired,
    owned by this pid + start token, and the ticket's own figures equal the lease's. -> (ok, why)."""
    now = time.time() if now is None else now
    try:
        fx = str(ticket["rid"]).startswith("rf-")
        s, owned, k = _anchor(ticket.get("store") if fx else None, fx)
        try:
            return _validate_ticket(s, k, ticket, now)
        finally: _release(s, owned)
    except Exception as e: return False, f"ticket unverifiable: {type(e).__name__}: {str(e)[:100]}"


def claim_ticket(ticket):
    """Atomically consume the canonical lease's dispatch permission, across recreated ticket objects."""
    fx = str(ticket["rid"]).startswith("rf-")
    s, owned, k = _anchor(ticket.get("store") if fx else None, fx)
    try:
        with O._txn(s):
            ok, why = _validate_ticket(s, k, ticket, time.time())
            if not ok: raise Refused("resource ticket invalid: " + why + "; nothing was sent")
            lease = s.get(k.LEASE + ticket["rid"])
            lease["dispatch_claim"] = {"at": time.time(), "pid": os.getpid(), "token": lease["token"],
                                       "invocation_id": lease.get("invocation_id", lease["op_key"])}
            s.set(k.LEASE + ticket["rid"], lease)
    finally: _release(s, owned)


def _validate_ticket(s, k, ticket, now):
    l = s.get(k.LEASE + ticket["rid"])
    trial = s.get(RESIDENT_TRIAL) if l and l.get("resident_trial_id") else None
    amendment = s.get(k.AMEND) if l and l.get("resident_context") else None
    if not l or l["state"] != "RESERVED": return False, f"lease is {l['state'] if l else 'missing'}"
    if l["expires_at"] <= now: return False, "lease expired"
    if l.get("pid") != os.getpid() or l.get("token") != _start_token(os.getpid()): return False, "lease belongs to another process"
    if l.get("dispatch_claim"): return False, "lease dispatch already claimed"
    if l.get("resident_trial_id") and (not trial or trial.get("trial_id") != l["resident_trial_id"]
            or trial.get("disabled_at") or now + l["timeout_s"] > trial["expires_at"]):
        return False, "resident trial expired or disabled before dispatch"
    if (l["in"], l["out"]) != (ticket["in"], ticket["out"]): return False, "ticket figures differ from the lease"
    if isinstance(ticket.get("timeout_s"), bool) or ticket.get("timeout_s") != l["timeout_s"]:
        return False, "ticket timeout differs from the lease"
    for key in TICKET_BINDING:
        if type(ticket.get(key)) is not type(l.get(key)) or ticket.get(key) != l.get(key):
            return False, "resident ticket binding differs from the lease"
    if l.get("occupancy_parent"):
        try: _occupancy_parent(s, k, l["occupancy_parent"], l.get("occupancy_model"), now)
        except Refused as e: return False, str(e)
    if l.get("resident_context"):
        # Only a complete canonical context lease may exceed the legacy caps, and only while its campaign authorization is still the active one.
        if (l.get("resident_context") is not True or l.get("category") != "local_inference" or l.get("fixture") or not str(l["rid"]).startswith("rl-")
                or l.get("occupancy") != "until_completion" or l.get("occupancy_model") != l.get("model_id") or l.get("resident_trial_id")
                or any(not l.get(key) for key in ("model_id", "resident_config_sha256", "resident_identity_sha256", "resident_capture_ref", "invocation_id"))
                or type(l.get("context_length")) is not int or l["in"] + l["out"] > l["context_length"]):
            return False, "resident context lease is incomplete or inconsistent"
        try: authorization = _campaign(amendment or {"campaign_id": None})
        except Refused: authorization = None
        if not authorization or authorization.get("fixture") or authorization["authorization_id"] != l.get("campaign_authorization_id"):
            return False, "campaign authorization closed or changed before dispatch"
    return True, None
