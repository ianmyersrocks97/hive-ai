"""M2 research-subject client (protocol §4, §8, §12, §13): fixed-sampling OpenAI-compatible calls to the local model.
Stdlib only. Never edits a proposal; never executes model output. Stub mode (loopback, any port, no approval) is for testing only."""
from __future__ import annotations
import base64, calendar, contextlib, contextvars, copy, hashlib, http.client, json, math, os, re, subprocess, time, urllib.error, urllib.request, uuid
from pathlib import Path
from urllib.parse import urlparse
from . import m2_workflow as W
from .usage_ledger import HostedLedger, UsageLedger, UsageRecord

ROOT = W.ROOT


class CapReached(RuntimeError): """A §12 cap was reached: the run ends INCONCLUSIVE (§11)."""
class Invalidated(RuntimeError): """A §8 invalidation trigger (weights, model id, host)."""
class Refused(RuntimeError): """The §13 operator-approval gate refused the call."""
class BudgetRefused(CapReached): """The spend gate refused a call before any request: a priced policy's remaining budget cannot cover its worst-case cost."""
class DataRefused(Refused): """The hosted-backend data guard refused a prompt that carries (or may carry) real input data: nothing was sent."""
class PromptTooLarge(RuntimeError): """The base prompt with no history exceeds the byte cap: blocks the manifest freeze."""
class DispatchedError(RuntimeError): """A request may have reached the provider; retain its reservation and reconcile, never label it not dispatched."""
class ServiceRequired(Refused): """A base-only CPU backend was requested without its live supervisor-owned service context (or a service was offered to another backend): nothing was sent, no fallback."""
class ServiceError(Invalidated): """The base-only CPU service's ownership or served identity could not be proven after a request: its reply is discarded."""
BASE_ONLY_SCOPE = "base_only_baseline"
BASE_ONLY_IN, BASE_ONLY_OUT = 2048, 512  # adapter_runtime.PeftEngine.run's real caps (2048 prompt tokens, <=512 new tokens): preserved, never clipped or lifted here


# -- runtime profile + campaign attempt ledger (WO-01). local-runtime (default, fails closed) refuses every live hosted call; HIVE_RUNTIME_PROFILE=development keeps the old policy.
RUNTIME_PROFILE = ROOT / "configs" / "runtime_profile.json"
CAMPAIGN_LIMITS = ROOT / "configs" / "campaign_limits.json"  # HIVE_CAMPAIGN_LIMITS overrides the path (tests)
PROFILES = ("local-runtime", "development")


def runtime_profile():
    """"development" only when HIVE_RUNTIME_PROFILE (else the config file) says so; anything unreadable or unknown is "local-runtime"."""
    v = os.environ.get("HIVE_RUNTIME_PROFILE")
    if v is None:
        try:
            d = json.loads(RUNTIME_PROFILE.read_text(encoding="utf-8-sig"))
            v = d.get("profile") if d.get("schema") == "hive-runtime-profile-v1" else None
        except (OSError, ValueError, AttributeError): v = None
    return v if v in PROFILES else "local-runtime"


def campaign_limits():
    try:
        lim = json.loads(Path(os.environ.get("HIVE_CAMPAIGN_LIMITS") or CAMPAIGN_LIMITS).read_text(encoding="utf-8-sig"))
        lim["_t0"] = calendar.timegm(time.strptime(lim["t0"], "%Y-%m-%dT%H:%M:%SZ"))
        if not (type(lim["total"]) is int and all(type(c) is int for c in lim["day_caps"]) and lim["ledger"]): raise ValueError("bad types")
        lim["_path"] = Path(os.path.expandvars(os.path.expanduser(lim["ledger"])))
        return lim
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e: raise Refused(f"campaign limits unreadable: {type(e).__name__}: {e}") from None


def _attempt_rows(path):
    """The ledger's rows; a torn or non-JSON line, or a line that is not an object, is Refused (never an AttributeError further down)."""
    try: rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    except FileNotFoundError: return []
    except ValueError as e: raise Refused(f"campaign attempt ledger is torn or corrupt: {type(e).__name__}: {e}") from None
    if not all(isinstance(r, dict) for r in rows): raise Refused("campaign attempt ledger has a line that is not a JSON object")
    return rows


def campaign_attempts(now=None):
    """Read-only totals: {total, used, remaining, today, per_day: [{day, cap, used, remaining}], ledger}. Every reservation counts (ok, failed or crashed)."""
    lim, now = campaign_limits(), time.time() if now is None else now
    try: HostedLedger(lim["_path"], {}).check(); problem = None  # missing, emptied, truncated or chain-broken: every live call is refused
    except Exception as e: problem = f"{type(e).__name__}: {e}"
    res = [r for r in _attempt_rows(lim["_path"]) if r.get("kind") == "reserve"]
    days = [{"day": i, "cap": c, "used": (u := sum(1 for r in res if r.get("day") == i)), "remaining": max(0, c - u)} for i, c in enumerate(lim["day_caps"])]
    return {"total": lim["total"], "used": len(res), "remaining": max(0, lim["total"] - len(res)), "today": max(0, int((now - lim["_t0"]) // 86400)), "per_day": days, "ledger": str(lim["_path"]), "intact": problem is None, "problem": problem}


def _local_campaign_authorization():
    """Only a real, explicitly authorized local campaign supersedes aggregate caps."""
    if _gate_state() != "active":
        return None
    from . import resource_leases as RL
    record = RL.campaign_authorization(fixture=False)
    return record if record and not record["fixture"] else None


def reserve_attempt(model_id, now=None, *, local=False):
    """Count one live dispatch BEFORE the request (hash-chained, under usage_ledger's cross-process lock); Refused when the total or today's cap is spent.
    A crash before outcome_attempt leaves the reservation counted. Day index = floor((now - t0)/24h), clamped to day 0 before t0 (ponytail: no pre-T0 refusal)."""
    lim, now = campaign_limits(), time.time() if now is None else now
    authorization = _local_campaign_authorization() if local else None
    day = max(0, int((now - lim["_t0"]) // 86400))
    try:
        led = HostedLedger(lim["_path"], {})  # head file + chain: a deleted, truncated or rewritten ledger refuses instead of resetting the count
        with led.locked():
            if not led.path.exists(): raise Refused("campaign attempt ledger is missing (never recreated implicitly): run `hive campaign attempts --init` once")
            led.check()
            res = [r for r in _attempt_rows(led.path) if r.get("kind") == "reserve"]
            if not authorization:
                if len(res) >= lim["total"]: raise Refused(f"campaign attempt cap {lim['total']} reached")
                if day >= len(lim["day_caps"]) or sum(1 for r in res if r.get("day") == day) >= lim["day_caps"][day]: raise Refused(f"campaign day {day} attempt cap reached")
            aid = uuid.uuid4().hex
            led.append({"kind": "reserve", "id": aid, "day": day, "ts": round(now, 3), "model": model_id,
                        "campaign_authorization_id": authorization["authorization_id"] if authorization else None})
    except (OSError, TimeoutError, ValueError, KeyError, TypeError, AttributeError) as e: raise Refused(f"campaign attempt ledger unavailable: {type(e).__name__}: {e}") from None  # never dispatch uncounted
    return led, aid


def init_attempts(adopt=False):
    """Create the attempt ledger (genesis line + head file); used once. Refuses when it already exists (never reset). adopt=True instead MIGRATES an existing
    pre-genesis ledger: its reserve/outcome rows are re-chained behind a genesis line (count kept) and the old file is saved as <ledger>.pre-genesis."""
    lim = campaign_limits()
    led = HostedLedger(lim["_path"], {})
    try:
        with led.locked():
            if not adopt:
                led.init()
                return campaign_attempts()
            if not led.path.exists() or led.head_path.exists(): raise Refused("--adopt migrates an existing ledger without a head file; there is none to migrate")
            if not UsageLedger(led.path, {}).verify_chain(): raise Refused("existing attempt ledger hash chain is broken: not migrated")
            rows = _attempt_rows(led.path)
            new = HostedLedger(led.path.with_name(led.path.name + ".new"), {})
            if new.path.exists() or new.head_path.exists(): raise Refused(f"{new.path} exists: remove the leftover from an earlier migration")
            new.init()
            for r in rows: new.append({k: v for k, v in r.items() if k not in ("prev_sha256", "seq")})
            new.check()
            os.replace(led.path, led.path.with_name(led.path.name + ".pre-genesis"))
            os.replace(new.head_path, led.head_path)
            os.replace(new.path, led.path)
    except (OSError, TimeoutError, ValueError) as e: raise Refused(f"campaign attempt ledger not initialised: {type(e).__name__}: {e}") from None
    return campaign_attempts()


def outcome_attempt(led, aid, status):
    try: led.append({"kind": "outcome", "id": aid, "status": status})
    except (OSError, TimeoutError, ValueError): pass  # the reservation already counts; a lost outcome line never changes the count


DISPATCH_CFG = ROOT / "configs" / "model_dispatch.json"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
PROMPT_TOKEN_MARGIN = 256  # same chat-template allowance as dispatch_gate

# -- hosted class (config entry "class": "hosted"): a priced, remote OpenAI-compatible endpoint. The allowlist lives in CODE, not in the config or the store:
# exactly these hosts, https only, each mapped to the ONE environment variable its key may come from. Tests patch these two names (and only tests).
HOSTED_HOSTS = {"integrate.api.nvidia.com": "NVIDIA_API_KEY"}
HOSTED_SCHEMES = ("https",)
HOSTED_MAX_BYTES = 1 << 20  # a hosted reply larger than this is refused unread
HOSTED_LIST_TIMEOUT_S = 30
REASONING_LINE = "Reasoning: low\n"  # the gpt-oss-specific first line of the discovery system prompt; a backend may swap it via config "system_prefix"
ENCODED_RUN = re.compile(r"[A-Za-z0-9+/=_-]{512,}")  # a long base64-like run in a hosted prompt is treated as an input payload
KEY_CHARS = re.compile(r"[A-Za-z0-9._~+/=-]{8,512}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None  # a 3xx becomes an HTTPError: the key is never forwarded to another URL


_NO_REDIRECT = urllib.request.build_opener(_NoRedirect)
_HTTP_RESPONSE_WALL = contextvars.ContextVar("hive_http_response_wall", default=None)


def _local_response(req, timeout):
    """Bound the entire local response, including a server that drips bytes."""
    import socket
    import threading
    started = time.monotonic()
    deadline = started + timeout
    url = urlparse(req.full_url)
    if url.hostname not in LOOPBACK or url.scheme not in ("http", "https"):
        raise Refused("local model request must stay on loopback")
    connection_type = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    # Windows may try an unavailable IPv6 localhost for two seconds before
    # IPv4. Prefer IPv4 for plain HTTP, retaining localhost/IPv6 fallback only
    # if connecting fails before any request bytes have been sent. HTTPS keeps
    # its original hostname for certificate validation.
    preferred = "127.0.0.1" if url.scheme == "http" and url.hostname == "localhost" else url.hostname
    connection = connection_type(preferred, url.port, timeout=timeout)
    expired = threading.Event()
    timer = response = None
    try:
        try:
            connection.connect()
        except OSError:
            if preferred == url.hostname:
                raise
            connection.close()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"local request exceeded {timeout}s total deadline")
            connection = connection_type(url.hostname, url.port, timeout=remaining)
            connection.connect()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"local request exceeded {timeout}s total deadline")
        sock = connection.sock
        def expire():
            expired.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        # Shutdown the actual socket: a detached request thread could keep
        # generating after its caller returned. This also bounds header reads.
        timer = threading.Timer(remaining, expire)
        timer.daemon = True
        timer.start()
        path = url.path or "/"
        if url.query:
            path += "?" + url.query
        connection.request(req.get_method(), path, body=req.data, headers=dict(req.header_items()))
        response = connection.getresponse()
        if response.status < 200 or response.status >= 300:
            raise urllib.error.HTTPError(req.full_url, response.status, response.reason, response.headers, None)
        chunks, size = [], 0
        while True:
            remaining = deadline - time.monotonic()
            if expired.is_set() or remaining <= 0:
                raise TimeoutError(f"local request exceeded {timeout}s total deadline")
            chunk = response.read1(min(65536, HOSTED_MAX_BYTES + 1 - size))
            if expired.is_set():
                raise TimeoutError(f"local request exceeded {timeout}s total deadline")
            if not chunk:
                return b"".join(chunks)
            size += len(chunk)
            if size > HOSTED_MAX_BYTES:
                raise ValueError(f"local response exceeds {HOSTED_MAX_BYTES} bytes")
            chunks.append(chunk)
    except (OSError, http.client.HTTPException) as exc:
        if expired.is_set() or time.monotonic() >= deadline:
            raise TimeoutError(f"local request exceeded {timeout}s total deadline") from exc
        raise
    finally:
        if timer is not None:
            timer.cancel()
        if response is not None:
            response.close()
        connection.close()
        _HTTP_RESPONSE_WALL.set(round(time.monotonic() - started, 3))


def hosted_endpoint_problem(endpoint):
    """Why `endpoint` is not an allowed hosted endpoint (None = allowed): allowlisted host exactly, https, no userinfo/query/fragment, path /v1."""
    u = urlparse(endpoint)
    try: u.port
    except ValueError: return "bad port"
    if u.scheme not in HOSTED_SCHEMES: return f"scheme {u.scheme!r} is not allowed (https only)"
    if u.hostname not in HOSTED_HOSTS: return f"host {u.hostname!r} is not an allowed hosted host"
    if u.username or u.password or u.query or u.fragment or u.params or u.path.rstrip("/") != "/v1": return "endpoint must be https://<host>/v1 with no userinfo, query or fragment"
    return None


def scrub(text, key):
    return text.replace(key, "[REDACTED]") if key and isinstance(text, str) else text


def data_problem(messages, blobs=()):
    """Why a prompt may not go to a hosted backend (None = clean): it carries a long encoded payload, or a probe of a registered real input blob.
    ponytail: probes are the head/middle/tail 24 chars (+ base64 head) of each blob >= 8 chars; a blob shorter than that, or paraphrased data, is not detectable here."""
    text = "\n".join(str(m.get("content", "")) for m in messages)
    if ENCODED_RUN.search(text): return "prompt carries a long encoded payload"
    for b in blobs or ():
        raw = bytes(b) if isinstance(b, (bytes, bytearray)) else str(b).encode("utf-8")
        s = raw.decode("utf-8", "replace").strip()
        if len(s) < 8: continue
        probes = {s} if len(s) < 24 else {s[:24], s[len(s) // 2 - 12:len(s) // 2 + 12], s[-24:]}
        probes.add(base64.b64encode(raw)[:48].decode("ascii"))
        if any(p and p in text for p in probes): return "prompt contains input file content"
    return None


def _dispatch_cfg(cfg=None):
    return cfg if isinstance(cfg, dict) else json.loads(Path(cfg or DISPATCH_CFG).read_text(encoding="utf-8-sig"))


def list_backends(cfg=None):
    """Ids of the qualified backends (configs/model_dispatch.json "backends"); the first is the default."""
    b = _dispatch_cfg(cfg)["backends"]
    return [b["default"]] + [e["id"] for e in b["list"] if e["id"] != b["default"]]


def request_extra(x):
    """Config-only extra request fields for a hosted backend. Allowlist: chat_template_kwargs.enable_thinking (bool), used to switch a
    reasoning model's hidden thinking off so the code fits max_tokens. Anything else is refused (no headers, no other body fields)."""
    if not (isinstance(x, dict) and set(x) == {"chat_template_kwargs"} and isinstance(x["chat_template_kwargs"], dict)
            and set(x["chat_template_kwargs"]) == {"enable_thinking"} and isinstance(x["chat_template_kwargs"]["enable_thinking"], bool)):
        raise Refused("request_extra: only {\"chat_template_kwargs\": {\"enable_thinking\": bool}} is allowed")
    return {"chat_template_kwargs": {"enable_thinking": x["chat_template_kwargs"]["enable_thinking"]}}


def apply_backend(pol, backend_id=None, cfg=None):
    """A copy of `pol` bound to one qualified backend (id, endpoint, weights file + sha256 pin, approval file), or `pol` itself when backend_id is None
    (the default backend is whatever the policy already names: gpt-oss). Entries inherit missing fields from pol["model"] when they are that same model.
    Caps, sampling and every approval check stay the policy's; only the single-model assumption is configurable. Raises Refused (unknown backend or
    incomplete pins) or Invalidated (non-loopback endpoint). The caller's `pol` is never mutated. CLI/demo entry point."""
    if backend_id is None: return pol
    entries = {e["id"]: e for e in _dispatch_cfg(cfg)["backends"]["list"]}
    if backend_id not in entries: raise Refused(f"backend {backend_id!r} is not a qualified backend ({sorted(entries)})")
    m = dict(pol["model"]) if pol["model"]["id"] == backend_id else {}
    m.update({k: v for k, v in entries[backend_id].items() if k not in ("approval_path", "approval_sha256", "class")})
    hosted = entries[backend_id].get("class") == "hosted"
    if not hosted and is_on_demand(backend_id, cfg): m["on_demand"] = True
    if hosted:  # no weights to hash: provider + host + exact model id are the pins (bound again in the approval)
        for k in ("file", "bytes", "sha256"): m.pop(k, None)
        m["hosted"] = True
        missing = [k for k in ("id", "provider", "endpoint", "context") if not m.get(k)]
    else:
        missing = [k for k in ("id", "file", "bytes", "sha256", "endpoint", "context") if not m.get(k)]
    if missing: raise Refused(f"backend {backend_id!r} is missing pins: {missing}")
    if hosted:
        bad = hosted_endpoint_problem(m["endpoint"])
        if bad: raise Invalidated(f"hosted backend endpoint refused: {bad}")
        if backend_id == _dispatch_cfg(cfg)["backends"]["default"]: raise Refused("a hosted backend cannot be the default backend")
        m["key_env"] = HOSTED_HOSTS[urlparse(m["endpoint"]).hostname]  # fixed by code: the config cannot point a host at a different secret
    elif urlparse(m["endpoint"]).hostname not in LOOPBACK: raise Invalidated(f"backend endpoint must be loopback, got {m['endpoint']}")
    p = copy.deepcopy(pol)
    p["model"] = m
    p["approval_path"] = entries[backend_id].get("approval_path") or pol["approval_path"]
    if backend_id != _dispatch_cfg(cfg)["backends"]["default"]:  # a non-default backend needs an ACTIVE approval whose file sha256 is bound here (L4)
        p["approval_sha256"], p["approval_must_be_active"] = entries[backend_id].get("approval_sha256"), True
    return p


def is_hosted(backend_id, cfg=None):
    """True when `backend_id` is a hosted (priced, remote) backend in the config; False for anything else, including an unreadable config."""
    try: return any(e["id"] == backend_id and e.get("class") == "hosted" for e in _dispatch_cfg(cfg)["backends"]["list"])
    except (OSError, ValueError, KeyError, TypeError): return False


def is_on_demand(backend_id, cfg=None):
    """True when `backend_id` is loaded only for its own jobs (hive.gpu_swap): it cannot be resident with the everyday model."""
    from . import roster
    try: return any(e["id"] == backend_id and e.get("on_demand") is True for e in _dispatch_cfg(cfg)["backends"]["list"]) or roster.is_swap(backend_id, _dispatch_cfg(cfg))
    except (OSError, ValueError, KeyError, TypeError): return False


def seed_for(campaign, effect, rnd, pol=None):
    pol = pol or W.load_policy()
    return pol["seed_base"] + 1000 * pol["seed_campaign"][campaign] + 100 * pol["seed_effect"][effect] + rnd


def smoke_seed(i, pol=None): return (pol or W.load_policy())["smoke_seed_base"] + i


def parse_reply(content):
    """§4 output contract: last `{` position whose raw_decode is a dict with keys exactly {"steps"} and steps a list of 1..3 strings. Else None."""
    if not isinstance(content, str): return None
    dec, found = json.JSONDecoder(), None
    for p, ch in enumerate(content):
        if ch != "{": continue
        try: obj, _ = dec.raw_decode(content, p)
        except (ValueError, RecursionError): continue   # very deep nesting is not an answer
        if isinstance(obj, dict) and set(obj) == {"steps"} and isinstance(obj["steps"], list) and 1 <= len(obj["steps"]) <= 3 and all(isinstance(s, str) for s in obj["steps"]):
            found = obj["steps"]
    return found


def weight_sha(path, chunk=1 << 24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk): h.update(b)
    return h.hexdigest()


def manifest_problems(pol=None, manifest_path=None):
    """Why the evaluation manifest is not frozen (empty = frozen): exists, parses, schema, and every pin it records equals the live value."""
    pol, path = pol or W.load_policy(), Path(manifest_path or W.MANIFEST_PATH)
    try: m = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e: return [f"manifest unreadable: {type(e).__name__}"]
    bad = []
    if m.get("schema") != pol["manifest_schema"]: bad.append("manifest schema")
    if (m.get("protocol") or {}).get("blob_sha256") != W.protocol_sha(): bad.append("manifest protocol blob sha")
    if (m.get("policy") or {}).get("blob_sha256") != W.policy_sha(): bad.append("manifest policy blob sha")
    if m.get("inventory") != W.inventory(): bad.append("manifest inventory pins")
    if m.get("prompts") != W.prompt_hashes(pol): bad.append("manifest prompt hashes")
    return bad


def _git_blob_sha(commit, path):
    out = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, capture_output=True, check=True).stdout
    return hashlib.sha256(out.replace(b"\r\n", b"\n")).hexdigest()


def approval_problems(path=None, pol=None, manifest_path=None):
    """§13: every reason the gate refuses (empty = approved)."""
    pol = pol or W.load_policy()
    path = Path(path) if path else ROOT / pol["approval_path"]
    try:
        raw = path.read_bytes()
        a = json.loads(raw.decode("utf-8"))
    except FileNotFoundError: return ["approval file missing"]
    except (OSError, ValueError) as e: return [f"approval file unreadable: {type(e).__name__}"]
    if not isinstance(a, dict): return ["approval file is not an object"]
    bad = []
    m = pol["model"]
    if "DRAFT" in path.name.upper() or str(a.get("status", "")).upper() == "DRAFT": bad.append("approval is a DRAFT")
    if "status" in a and a["status"] != "active": bad.append("status is not active")
    if pol.get("approval_must_be_active"):
        if a.get("status") != "active": bad.append("status must be 'active'")
        want = pol.get("approval_sha256")
        if not want: bad.append("approval sha256 not bound in the backend config")
        elif hashlib.sha256(raw).hexdigest() != want: bad.append("approval file sha256 differs from the bound sha256 (renamed or edited)")
    if a.get("schema") != pol["approval_schema"]: bad.append("schema")
    for k in ("approver", "approved_at", "statement"):
        if not (isinstance(a.get(k), str) and a[k].strip()): bad.append(f"{k} missing")
    live = W.protocol_sha()
    if a.get("protocol_blob_sha256") != live or live != pol["protocol_blob_sha256"]: bad.append("protocol_blob_sha256")
    if a.get("protocol_commit") != pol["protocol_commit"]: bad.append("protocol_commit")
    else:
        try:
            if _git_blob_sha(pol["protocol_commit"], pol["protocol_path"]) != live: bad.append("protocol blob at commit differs from the working file")
        except (OSError, subprocess.SubprocessError): bad.append("protocol commit not verifiable in git")
    if a.get("model_id") != m["id"]: bad.append("model_id")
    if m.get("hosted"):  # a hosted model has no weights: the approval says so, and binds provider + host + model id instead
        if a.get("model_file_sha256") is not None: bad.append("model_file_sha256 (a hosted model has no weights hash)")
        if a.get("hosted") is not True: bad.append("hosted")
        if a.get("provider") != m["provider"]: bad.append("provider")
        if a.get("host") != urlparse(m["endpoint"]).hostname: bad.append("host")
    elif a.get("model_file_sha256") != m["sha256"]: bad.append("model_file_sha256")
    if a.get("endpoint") != m["endpoint"]: bad.append("endpoint")
    if m.get("adapter_slot") is not None:
        if a.get("adapter_slot") != m["adapter_slot"]: bad.append("adapter_slot")
        if a.get("adapter_scope") != m.get("adapter_scope"): bad.append("adapter_scope")
    if a.get("caps") != pol["approval_caps"]: bad.append("caps")
    bad += manifest_problems(pol, manifest_path)
    return bad


_TICKET = contextvars.ContextVar("hive_resource_ticket", default=None)


def _evaluation_candidate(value):
    """Shape of Model(evaluation_candidate=...): exactly {comparison, candidate}, both lowercase sha256 ids (frozen comparison id, candidate genome). None = ordinary serving."""
    if value is None: return None
    if not isinstance(value, dict) or set(value) != {"comparison", "candidate"} or not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in value.values()):
        raise Refused("evaluation_candidate must be exactly {comparison, candidate}: two lowercase sha256 ids")
    return {"comparison": value["comparison"], "candidate": value["candidate"]}


def _gate_state():
    from . import resource_leases as RL
    return RL.gate_state()


@contextlib.contextmanager
def ticket(lease):
    """Hand ONE validated reservation (resource_leases.reserve result, owned by this process) to the Model dispatch boundary so it does not reserve a second one. Single use."""
    tk = {"rid": lease["rid"], "in": lease["in"], "out": lease["out"], "timeout_s": lease["timeout_s"], "used": False}
    from . import resource_leases as RL
    for key in RL.TICKET_BINDING:   # the exact set validate_ticket compares with the canonical lease
        if key in lease: tk[key] = lease[key]
    tok = _TICKET.set(tk)
    try: yield tk
    finally: _TICKET.reset(tok)


class Model:
    """One client per run. `stub=True`: loopback endpoint of any port, no approval, no weight check (records go only where `out` points)."""

    def __init__(self, out, stub=False, endpoint=None, pol=None, weights_path=None, approval_path=None, manifest_path=None, timeout=None,
                 backend=None, dispatch_cfg=None, pricing=None, budget_usd=None, ledger_path=None, private_blobs=None, occupancy_parent=None,
                 evaluation_candidate=None):
        self.pol, self.out, self.stub = apply_backend(pol or W.load_policy(), backend, dispatch_cfg), Path(out), stub
        self.occupancy_parent = occupancy_parent
        self.evaluation_candidate = _evaluation_candidate(evaluation_candidate)  # None = unchanged behaviour (the active checkpoint is served)
        if backend and approval_path is None: approval_path = ROOT / self.pol["approval_path"]  # a non-default backend carries its own approval file
        m = self.pol["model"]
        self.hosted, self.private_blobs = bool(m.get("hosted")), list(private_blobs or ())
        self.collect_stats = self.pol.get("local_stats", False)
        if type(self.collect_stats) is not bool: raise ValueError("local_stats must be a boolean")
        if self.collect_stats and self.hosted: raise Refused("LM Studio stats are local-only: hosted dispatch refused")
        self.live = self.hosted and not stub  # a live hosted call carries the key; a loopback stub never sees it
        if self.live and runtime_profile() == "local-runtime": raise Refused("local-runtime profile: hosted inference disabled")  # the one guard: before any key, ledger or request
        self.pricing = pricing if pricing is not None else _dispatch_cfg(dispatch_cfg).get("pricing", {})
        blk = _dispatch_cfg(dispatch_cfg).get("budget") or {}  # project-level spend budget: a cap against ONE ledger shared by every run
        self.budget_usd = budget_usd if budget_usd is not None else self.pol.get("budget_usd", blk.get("remaining_usd"))
        # a LIVE hosted call uses the ONE project ledger from configs (outside the store, under the user profile: "~" = %USERPROFILE%); local and stub runs keep their own under `out`
        lp = ledger_path or (ROOT / os.path.expandvars(os.path.expanduser(blk["ledger"])) if blk.get("ledger") and self.live else None)
        self.ledger_path = Path(lp) if lp else self.out / "usage-ledger.jsonl"
        self.run_id = f"m2-{int(time.time())}-{id(self) & 0xffff:x}"
        self.endpoint = (endpoint or m["endpoint"]).rstrip("/")
        self.timeout = timeout or self.pol["call_timeout_s"]
        self.weights_path = weights_path or (None if stub or self.hosted else m["file"])
        host = urlparse(self.endpoint)
        if self.collect_stats and (host.hostname not in LOOPBACK or host.scheme not in ("http", "https")):
            raise Invalidated("LM Studio stats endpoint must remain on the approved loopback origin")
        if stub:
            if host.hostname not in ("127.0.0.1", "localhost"): raise Invalidated(f"stub endpoint must be loopback, got {self.endpoint}")
        else:
            if self.endpoint != m["endpoint"]: raise Invalidated(f"call to a host other than {m['endpoint']}: {self.endpoint}")
            if self.hosted and (bad := hosted_endpoint_problem(self.endpoint)): raise Invalidated(f"hosted endpoint refused: {bad}")
            bad = approval_problems(approval_path, self.pol, manifest_path)
            if bad: raise Refused("operator approval gate refused: " + "; ".join(bad))
        if self.evaluation_candidate is not None: self._adapter_binding(physical=True)  # fail closed before anything is created: full physical base/adapter/pin re-hash ONCE per client (requests re-resolve without re-hashing weights)
        self.out.mkdir(parents=True, exist_ok=True)

    # -- ledger --
    def _log(self, name, rec):
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec}
        with open(self.out / name, "a", encoding="utf-8", newline="\n") as f: f.write(json.dumps(rec, sort_keys=True) + "\n")

    def ledger(self):
        p = self.out / "model_calls.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []

    def totals(self):
        rows = self.ledger()
        return {"calls": len(rows), "tokens": sum(r.get("tokens", 0) for r in rows)}

    def check_weights(self, label):
        if not self.weights_path: return None
        sha, want = weight_sha(self.weights_path), self.pol["model"]["sha256"]
        self._log("weight_checks.jsonl", {"label": label, "sha256": sha, "expected": want, "ok": sha == want})
        if sha != want: raise Invalidated(f"weight sha mismatch at {label}")
        return sha

    def list_models(self):
        key = self._key()
        req = urllib.request.Request(self.endpoint + "/models", headers=self._headers(key), method="GET")
        ids = [d["id"] for d in json.loads(scrub(self._fetch(req, HOSTED_LIST_TIMEOUT_S if self.hosted else 30).decode("utf-8", "replace"), key))["data"]]
        self._log("model_list.jsonl", {"ids": ids})
        if self.pol["model"]["id"] not in ids: raise Invalidated(f"unexpected model ids {ids}")
        return ids

    # -- request --
    def body(self, messages, seed):
        s, m = self.pol["sampling"], self.pol["model"]
        if "system_prefix" in m:  # per-backend system line: the gpt-oss "Reasoning: low" line is swapped, the task text after it is untouched
            messages = [dict(x, content=(m["system_prefix"] + "\n" if m["system_prefix"] else "") + x["content"][len(REASONING_LINE):])
                        if x.get("role") == "system" and str(x.get("content", "")).startswith(REASONING_LINE) else x for x in messages]
        b = self._body(messages, seed, s)
        binding = self._adapter_binding()
        if binding is not None: b["hive_binding"] = binding  # P09: explicit base+adapter+tokenizer+template+runtime pin; absent for every ordinary (unbound) policy, so those bytes are unchanged
        if binding is not None and getattr(self, "evaluation_candidate", None) is not None: b["hive_evaluation"] = dict(self._eval_evidence)  # comparison+candidate+frozen_ref in the signed request bytes: never mistakable for active serving
        if self.pol.get("response_schema"):
            b["response_format"] = {"type": "json_schema", "json_schema": {"name": "hive_reply", "strict": True, "schema": self.pol["response_schema"]}}
        if self.hosted:
            for k in ("top_k", "repeat_penalty"): b.pop(k)  # not OpenAI-standard fields: a hosted API may reject them
            if m.get("request_extra") is not None: b.update(request_extra(m["request_extra"]))
        elif m.get("on_demand") and m.get("request_extra") is not None:  # the same allowlisted field; every other local backend is unchanged
            b.update(request_extra(m["request_extra"]))
        return b

    def _adapter_binding(self, physical=False):
        """Snapshot the existing selection checkpoint for one approved adapter slot.

        Explicit bindings remain available for stub transport tests. Live requests
        resolve activation only through the shared checkpoint authority.
        With `evaluation_candidate` the slot instead resolves ONE frozen, not-yet-selected candidate of an undecided comparison (`_evaluation_binding`);
        the active checkpoint is then neither read nor changed. `physical=True` additionally re-hashes the base and every candidate adapter on disk.
        """
        import sqlite3
        from .run_state import RunStateCorrupt
        model = self.pol["model"]
        raw, slot = model.get("adapter_binding"), model.get("adapter_slot")
        if getattr(self, "evaluation_candidate", None) is not None and (slot is None or raw is not None):
            raise Refused("adapter binding invalid: candidate evaluation needs an approved adapter_slot, never a raw binding")
        base_only = model.get("adapter_scope") == BASE_ONLY_SCOPE
        if base_only and (slot is None or raw is not None or self.stub or getattr(self, "evaluation_candidate", None) is not None):
            raise Refused("adapter binding invalid: a base-only baseline is a live request on its approved adapter_slot (no raw binding, stub transport or evaluation candidate)")
        if raw is None and slot is None: return None
        if self.hosted: raise Refused("an adapter binding is a local-backend pin: hosted dispatch refused")
        from . import adapter_runtime as AR
        try:
            if slot is None:
                if not self.stub: raise ValueError("live adapter selection requires a checkpoint slot")
                return AR.validate_binding(raw)
            if raw is not None: raise ValueError("a checkpoint slot cannot also carry a static adapter binding")
            from . import model_registry as MR, selection_pipeline as SP
            from .executable_skills import ReadOnlyStore
            if not isinstance(slot, dict): raise ValueError("adapter_slot must be a bound object")
            s = ReadOnlyStore(slot["store"])
            try:
                base = s.read_artifact(slot["base_ref"])
                MR.check_record(base)
                if base.get("kind") != "base": raise ValueError("slot record is not a base")
                if model.get("sha256") != base["base_sha256"]:
                    raise ValueError("approved backend weights differ from the adapter base")
                binding = AR.make_binding(base, None, slot["runtime_sha256"])
                if getattr(self, "evaluation_candidate", None) is not None: return self._evaluation_binding(s, slot, binding, physical)
                if base_only:  # the exact immutable base, adapter None: an unlabelled slot with no current/active checkpoint of any kind
                    from .checkpoint_manager import Checkpoints
                    if Checkpoints(s).is_fixture(): raise ValueError("a base-only baseline is never served from a fixture-labelled slot")
                    if SP.active(s) is not None or s.get("current_checkpoint") is not None: raise ValueError("a base-only baseline refuses any active or current checkpoint")
                    return binding
                active = SP.active(s)
                if active is None:
                    if s.get("current_checkpoint") is not None:
                        raise ValueError("active checkpoint is not a typed adapter selection")
                    return binding
                if (active.get("candidate_kind") != "model_adapter"
                        or active.get("requirement_sha256") != SP._req_sha(slot["requirement"])):
                    raise ValueError("active checkpoint does not belong to this adapter slot")
                record = s.read_artifact(active["adapter_record_ref"])
                MR.verify_candidate(record, physical=False)
                current = AR.validate_binding(active["binding"])
                if record["binding"] != current:
                    raise ValueError("checkpoint differs from its immutable adapter record")
                if any(current[k] != binding[k] for k in binding if k not in ("adapter_id", "adapter_sha256")):
                    raise ValueError("active adapter is incompatible with the approved base/runtime")
                if active.get("controlled_fixture") and model.get("adapter_scope") != "plumbing_fixture":
                    raise ValueError("controlled adapter is outside the backend's approved scope")
                return current
            finally:
                s.close()
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, RunStateCorrupt) as e:
            raise Refused(f"adapter binding invalid: {e}") from None

    def _evaluation_binding(self, s, slot, base_binding, physical):
        """Resolve the requested frozen candidate for EVALUATION through the existing selection_pipeline records. `s` is the slot's ReadOnlyStore: nothing is written (no checkpoint,
        comparison, run state or registry) and no activation authority is created. Raises ValueError (-> Refused) unless ALL hold: backend scope is plumbing_fixture (a controlled_fixture comparison
        in an actually labelled, non-canonical fixture store) or candidate_evaluation (a natural comparison in an unlabelled store); the comparison is a typed model_adapter comparison for exactly
        the slot's requirement, ADMITTED or RUNNING (never decided/terminal), naming the candidate; every frozen pin and candidate record still verifies; the candidate's base/tokenizer/template/
        runtime equal the approved slot's. Sets self._eval_evidence (comparison, candidate, frozen_ref, evidence_class) for the request bytes and returns the candidate's exact binding."""
        from . import adapter_runtime as AR, lineage as L, model_registry as MR, run_state as RS, selection_pipeline as SP
        from .checkpoint_manager import Checkpoints
        cid, cand, scope = self.evaluation_candidate["comparison"], self.evaluation_candidate["candidate"], self.pol["model"].get("adapter_scope")
        if scope not in ("plumbing_fixture", "candidate_evaluation"): raise ValueError(f"backend adapter scope {scope!r} does not approve candidate evaluation")
        spec, fref = SP.frozen(s, cid)
        if spec.get("candidate_kind") != "model_adapter": raise ValueError("comparison is not a model_adapter comparison")
        if spec["requirement"] != slot["requirement"] or spec["requirement_sha256"] != SP._req_sha(slot["requirement"]): raise ValueError("comparison requirement differs from the adapter slot's")
        if cand not in spec["candidates"]: raise ValueError("candidate is not a member of the frozen comparison")
        fixture_store, cls = Checkpoints(s).is_fixture(), spec.get("evidence_class")
        if cls == "controlled_fixture":
            if scope != "plumbing_fixture" or not fixture_store: raise ValueError("a fixture comparison is served only under adapter_scope=plumbing_fixture from an actually labelled isolated fixture store")
        elif cls == "natural":
            if scope != "candidate_evaluation" or fixture_store: raise ValueError("a natural comparison is served only under adapter_scope=candidate_evaluation and never from a fixture-labelled store")
        else: raise ValueError(f"unknown comparison evidence class {cls!r}")
        run = RS.RunStates.__new__(RS.RunStates); run.db = s.db  # RunStates.__init__ would CREATE TABLE; resume() alone is the read-only chain verification
        state = run.resume(cid)["state"]
        if state not in ("ADMITTED", "RUNNING"): raise ValueError(f"comparison is {state}: only an ADMITTED or RUNNING comparison can be evaluated")
        bad = SP._pin_problems(s, dict(spec, candidate_kind=None))  # evaluator/dependency/exposed-input pins only; the adapter pins are verified below, physically only when asked
        records = {}
        for c in spec["candidates"]:
            meta = L.metadata_of(s, c)
            records[c] = s.read_artifact(meta["candidate_ref"])
            try: MR.verify_candidate(records[c], physical=physical)
            except (ValueError, KeyError, TypeError, OSError) as e: bad.append(f"adapter candidate {c} no longer verifies: {e}")
        if bad: raise ValueError("frozen pins no longer verify: " + "; ".join(bad))
        meta, record = L.metadata_of(s, cand), records[cand]
        if meta.get("kind") != "model_adapter" or meta.get("requirement_sha256") != spec["requirement_sha256"]: raise ValueError("candidate is not a model_adapter of this requirement")
        current = AR.validate_binding(record["binding"])
        if any(current[k] != base_binding[k] for k in base_binding if k not in ("adapter_id", "adapter_sha256")):
            raise ValueError("candidate is incompatible with the approved base/tokenizer/template/runtime")
        adapter, want = record.get("adapter"), "plumbing_fixture" if cls == "controlled_fixture" else "specialist"
        if adapter is not None and adapter.get("scope") != want: raise ValueError(f"candidate adapter scope {adapter.get('scope')!r} is not {want!r} for a {cls} comparison")
        self._eval_evidence = {"comparison": cid, "candidate": cand, "frozen_ref": fref, "evidence_class": cls}
        return current

    def _key(self):
        """The API key, read from the environment at call time (never stored); None unless this is a live hosted call."""
        if not self.live: return None
        k = os.environ.get(self.pol["model"]["key_env"], "").strip()
        if not KEY_CHARS.fullmatch(k): raise Refused(f"{self.pol['model']['key_env']} is not set in the environment (or is malformed): hosted backend refused")
        return k

    def _headers(self, key):
        return {"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})}

    def _fetch(self, req, timeout):
        if not self.hosted and not self.stub and req.data is not None:   # a POST is a dispatch; the GET /models listing is not
            gs = _gate_state()
            if (self.pol["model"].get("adapter_slot") or self.pol["model"].get("adapter_binding")) and gs != "active":
                raise Refused("live adapter requests require the active canonical resource gate")
            if gs == "fixture": raise Refused("fixture accounting mode (HIVE_RESOURCE_FIXTURE=1) never authorises a live LM Studio call: no canonical accounting")
        if not self.hosted and not self.stub and req.data is not None and not self.pol["model"].get("on_demand"):
            from . import gpu_swap
            with gpu_swap.resident():  # never send to the everyday model while the GPU is being swapped
                return self._local_dispatch(req, timeout, gs)
        if not self.hosted and not self.stub and req.data is not None:
            return self._local_dispatch(req, timeout, gs)
        if not self.hosted:
            if req.data is not None: self._source_dispatch_started = True
            return _local_response(req, timeout)
        deadline = time.monotonic() + timeout  # total wall time for the whole request, not just per socket operation
        with _NO_REDIRECT.open(req, timeout=timeout) as r:  # no redirects followed; the body is bounded
            raw = b""
            while len(raw) <= HOSTED_MAX_BYTES:
                if time.monotonic() > deadline: raise TimeoutError(f"hosted call exceeded {timeout}s in total")
                chunk = r.read1(min(65536, HOSTED_MAX_BYTES + 1 - len(raw)))
                if not chunk: break
                raw += chunk
        if len(raw) > HOSTED_MAX_BYTES: raise ValueError(f"hosted response over {HOSTED_MAX_BYTES} bytes")
        return raw

    def _local_dispatch(self, req, timeout, gate):
        if gate == "active": return self._gated_fetch(req, timeout)
        self._source_dispatch_started = True
        return _local_response(req, timeout)

    def _gated_fetch(self, req, timeout):
        """THE live local dispatch boundary: no request leaves without a finite resource lease (resource_leases, canonical accounting). Either the caller handed over ONE validated ticket
        (source_call: no second reservation) or this call reserves its own. Role caps (<=4096 in / <=2048 out) cover the ACTUAL assembled messages and max_tokens."""
        from . import resource_leases as RL
        body = json.loads(req.data)
        est_in = prompt_bound(body["messages"], body.get("response_format", {}).get("json_schema", {}).get("schema"))
        out_cap = int(body.get("max_tokens") or 0)
        tk, own = _TICKET.get(), None
        # Only a ticket whose canonical resident-context lease validates below may exceed the legacy caps; everything else keeps them, checked before any validation.
        context_ticket = tk is not None and tk.get("resident_context") is True
        over = est_in > RL.ROLE_IN or out_cap > RL.ROLE_OUT
        wide = False
        if over and is_on_demand(body["model"]):   # a swap member: its own roster limits (the same 4096/2048 for all but the approved big one)
            from . import roster
            top = roster.limits(body["model"])
            if tk is None and est_in <= top[0] and out_cap <= top[1]: est_in = max(est_in, _lane_tokens(body["model"], body["messages"], body.get("response_format")))
            if est_in > top[0] or out_cap > top[1]: raise Refused(f"runtime role cap: assembled input ~{est_in} / max_tokens {out_cap} exceed {top[0]}/{top[1]} for {body['model']}: nothing was sent")
            wide = tk is None
        if over and not context_ticket and not wide: raise Refused(f"runtime role cap: assembled input ~{est_in} / max_tokens {out_cap} exceed {RL.ROLE_IN}/{RL.ROLE_OUT}: nothing was sent")
        if tk is not None:
            ok, why = RL.validate_ticket(tk)
            if tk.get("used") or not ok: raise Refused(f"resource ticket invalid: {'already used' if tk.get('used') else why}: nothing was sent")
            if body.get("hive_binding") is not None:
                pin = body["hive_binding"]
                if (not self.pol["model"].get("adapter_slot") or not tk.get("occupancy_parent")
                        or tk["occupancy_parent"] != getattr(self, "occupancy_parent", None)
                        or tk.get("occupancy_model") != "peft:" + pin["base_id"]
                        or tk.get("physical_demand") != {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}):
                    raise Refused("adapter request ticket does not bind its owned CPU service")
            elif tk.get("occupancy_parent"):
                raise Refused("joined CPU occupancy cannot dispatch an unbound model request")
            if est_in > tk["in"] or out_cap > tk["out"]: raise Refused(f"request ~{est_in}/{out_cap} exceeds the ticket's reservation {tk['in']}/{tk['out']}: nothing was sent")
            if float(timeout) > tk["timeout_s"]: raise Refused("request timeout exceeds its resource ticket: nothing was sent")
            if (tk.get("resident_trial_id") or context_ticket) and (tk["model_id"] != body["model"] or est_in + out_cap > tk["context_length"]):
                raise Refused("resident ticket model/effective context differs from the complete request: nothing was sent")
            tk["used"] = True; rid = tk["rid"]
        else:
            kwargs = {}
            if body.get("hive_binding") is not None:
                if not self.pol["model"].get("adapter_slot"):
                    raise Refused("live bound inference requires an approved checkpoint slot")
                parent = getattr(self, "occupancy_parent", None)
                if parent is None: raise Refused("CPU adapter request requires its owned resident service lease")
                kwargs = {"physical_demand": {"device": "cpu", "ram_mib": 0, "cpu_threads": 0},
                          "occupancy_parent": parent, "hold_model": "peft:" + body["hive_binding"]["base_id"]}
            op = f"model:{getattr(self, 'run_id', 'm2')}:{uuid.uuid4().hex[:10]}"
            try: own = (RL.reserve_context(None, op, est_in, out_cap, float(timeout), model_id=body["model"], invocation_id=op) if wide
                        else RL.reserve(None, op, est_in, out_cap, float(timeout), category="local_inference", **kwargs))
            except RL.Refused as e: raise Refused(f"resource gate: {e}") from None
            rid = own["rid"]
        try:
            deadline = getattr(self, "_source_dispatch_deadline", None)
            if deadline is not None:
                timeout = min(float(timeout), deadline - time.monotonic())
                if timeout <= 0: raise Refused("model dispatch deadline exhausted before send")
            RL.claim_ticket(tk if tk is not None else {key: own[key] for key in ("rid", "in", "out", "timeout_s", *RL.TICKET_BINDING) if key in own})
            if deadline is not None:
                timeout = min(float(timeout), deadline - time.monotonic())
                if timeout <= 0: raise Refused("model dispatch deadline exhausted before send")
        except BaseException as exc:
            if own: RL.settle(None, rid, 0, 0, 0, "error")  # no request was sent
            if isinstance(exc, RL.Refused): raise Refused(str(exc)) from None
            raise
        self._source_dispatch_started = True
        t0 = time.monotonic()
        try:
            raw = _local_response(req, timeout)
        except BaseException as e:
            if own:
                sent = not isinstance(getattr(e, "reason", e), ConnectionRefusedError)
                RL.settle(None, rid, est_in if sent else 0, out_cap if sent else 0, time.monotonic() - t0, "timeout" if isinstance(e, TimeoutError) else "error" if not sent else "unknown")
            raise
        if own:
            try: u = json.loads(raw).get("usage") or {}; pin, pout = int(u["prompt_tokens"]), int(u["completion_tokens"]); ok = True
            except (ValueError, KeyError, TypeError, AttributeError): pin, pout, ok = est_in, out_cap, False   # unusable usage: the worst case, never zero
            RL.settle(None, rid, pin, pout, time.monotonic() - t0, "ok" if ok else "error")
        return raw

    def _body(self, messages, seed, s):
        return {"model": self.pol["model"]["id"], "messages": messages, "temperature": s["temperature"], "top_p": s["top_p"], "top_k": s["top_k"],
                "max_tokens": s["max_tokens"], "stream": s["stream"], "n": s["n"], "repeat_penalty": s["repeat_penalty"],
                "frequency_penalty": s["frequency_penalty"], "presence_penalty": s["presence_penalty"], "seed": seed}

    # -- spend gate (reserve worst case before the request, reconcile after, record refusals) --
    def _price_table(self):
        mid = self.pol["model"]["id"]
        if mid in self.pricing: return self.pricing
        if self.stub and not self.hosted: return dict(self.pricing, **{mid: {"fresh_input": 0.0, "cached_read": 0.0, "cache_write": 0.0, "output": 0.0}})  # loopback stub: nothing to bill
        raise BudgetRefused(f"no price for model {mid!r}: billing data unavailable, refusing (fail closed)")

    def _refuse(self, kind, attempt, why):
        self._log("model_calls.jsonl", {"kind": kind, "attempt": attempt, "status": "budget_refused", "reason": why, "tokens": 0})
        raise BudgetRefused(why)

    def _reserve(self, raw, attempt, kind):
        """Atomically (ledger lock) check the remaining budget against the worst-case cost of this request and reserve it. Raises BudgetRefused BEFORE any HTTP request."""
        mid, task = self.pol["model"]["id"], f"{kind}#{attempt}"
        try:
            table = self._price_table()
            if self.budget_usd is None and any(float(v) > 0 for v in (table.get(mid) or {}).values()):
                raise BudgetRefused(f"priced backend {mid!r} has no spend budget configured (budget.remaining_usd): refusing (fail closed)")
            ledger = (HostedLedger if self.live else UsageLedger)(self.ledger_path, table)
            worst = ledger.cost_usd(UsageRecord(self.run_id, None, task, mid, len(raw) + PROMPT_TOKEN_MARGIN, 0, 0, self._max_tokens(), 0.0, False, "reservation_bound"))
        except (BudgetRefused, ValueError, TypeError, OSError) as e:
            self._refuse(kind, attempt, str(e))
        try:
            with ledger.locked():
                if self.live: ledger.check()  # missing, emptied, truncated, chain-broken or negative-cost hosted ledger: refused before any request
                t = ledger.totals()
                spent = t["usd_measured"] + t["usd_estimated"] + ledger.outstanding_reserved_usd()
                if self.budget_usd is not None and spent + worst > self.budget_usd + 1e-12:
                    why = f"budget refused: worst-case ${worst:.6f} + spent/reserved ${spent:.6f} exceeds ${self.budget_usd:.6f}"
                    ledger.record(UsageRecord(self.run_id, None, task, mid, 0, 0, 0, 0, 0.0, False, "refusal: " + why[:200]))
                    self._refuse(kind, attempt, why)
                return ledger, ledger.reserve(self.run_id, task, mid, worst)
        except (OSError, TimeoutError, ValueError, KeyError, TypeError, AttributeError) as e:  # ledger lock/IO unavailable, torn or malformed: never dispatch unaccounted
            self._refuse(kind, attempt, f"usage ledger unavailable: {type(e).__name__}: {e}")

    def _max_tokens(self):
        """The per-call output cap as a plain int in 1..context; anything else (negative, zero, float, bool, str, over the context) is refused."""
        mt, ctx = self.pol["sampling"]["max_tokens"], self.pol["model"].get("context")
        if type(mt) is not int or mt < 1 or (type(ctx) is int and mt > ctx): raise ValueError(f"max_tokens must be an integer from 1 to the context size, got {mt!r}")
        return mt

    def _settle(self, ledger, rid, kind, attempt, raw, usage, wall):
        """Reconcile one reservation with what the endpoint reported; with no usage (or a transport error) the worst case is charged, conservatively."""
        mid = self.pol["model"]["id"]
        try: fresh, cached, out = _usage_tokens(usage)
        except (TypeError, ValueError, KeyError): fresh = None
        ok = fresh is not None
        if not ok: fresh, cached, out = len(raw) + PROMPT_TOKEN_MARGIN, 0, self._max_tokens()  # no usable usage: the worst case, never zero
        ledger.record(UsageRecord(self.run_id, None, f"{kind}#{attempt}", mid, fresh, cached, 0, out, wall, ok, "endpoint_usage" if ok else "estimate"), reservation_id=rid)

    def _cap(self):
        if not self.stub and not self.hosted and _local_campaign_authorization():
            return  # Aggregate experiment caps are historical; each request still passes the lease/context gates.
        t = self.totals()
        if t["calls"] >= self.pol["max_model_calls"]: raise CapReached(f"model call cap {self.pol['max_model_calls']} reached")
        if t["tokens"] >= self.pol["max_tokens_total"]: raise CapReached(f"token cap {self.pol['max_tokens_total']} reached")

    def call(self, kind, messages, seed, campaign=None, rnd=None):
        """One logical call (proposal or smoke): up to 1 + transport_retries identical-bytes attempts, each logged and counted.
        Returns {content, usage, status, attempts, seed}; status is ok or transport_failure (the proposal is then consumed)."""
        if self.hosted and (why := data_problem(messages, self.private_blobs)):  # real input data never leaves for a hosted backend: refused before the key or the ledger
            self._log("model_calls.jsonl", {"kind": kind, "status": "data_refused", "reason": why, "tokens": 0})
            raise DataRefused(f"hosted backend refused: {why}")
        key = self._key()  # read now, in this (trusted parent) process; never stored, logged or put in a body
        request_url = (urlparse(self.endpoint)._replace(path="/api/v0/chat/completions", params="", query="", fragment="").geturl()
                       if self.collect_stats else self.endpoint + "/chat/completions")
        request_path = urlparse(request_url).path
        measurement_source = "lmstudio_api_v0.stats" if self.collect_stats else "openai_compatible_response"
        raw = json.dumps(self.body(messages, seed), sort_keys=True, ensure_ascii=True).encode("utf-8")
        evaluation = json.loads(raw).get("hive_evaluation")  # None for every ordinary request: records and results stay byte-identical
        for attempt in range(1, self.pol["transport_retries"] + 2):
            self._cap()
            ledger, rid = self._reserve(raw, attempt, kind)  # refuses (BudgetRefused) before any HTTP request
            aled = aid = None
            if not self.stub:  # every live dispatch (local or hosted, retries included) counts against the campaign
                try: aled, aid = reserve_attempt(self.pol["model"]["id"], local=not self.hosted)
                except Exception:  # Refused, or anything unexpected: nothing left the process, so the spend reservation is voided
                    ledger.release(rid)
                    raise
            t0, rec = time.monotonic(), {"kind": kind, "campaign": campaign, "round": rnd, "attempt": attempt, "seed": seed, "model": self.pol["model"]["id"],
                                    "started_at": time.time(), "timing_clock": "monotonic",
                                    "request_path": request_path, "measurement_source": measurement_source,
                                    "endpoint": self.endpoint, "request_sha256": hashlib.sha256(raw).hexdigest(), "request_bytes": len(raw), "request_body": raw.decode("utf-8")}
            if evaluation is not None: rec["hive_evaluation"] = evaluation
            try:
                req = urllib.request.Request(request_url, data=raw, headers=self._headers(key), method="POST")
                _HTTP_RESPONSE_WALL.set(None)
                resp = self._fetch(req, self.timeout)
                http_wall = _HTTP_RESPONSE_WALL.get()
                if key: resp = resp.replace(key.encode("utf-8"), b"[REDACTED]")  # a reply that echoes the key is scrubbed before anything is parsed or written
                data = json.loads(resp)
                pin = json.loads(raw).get("hive_binding")
                echo_ok = None if pin is None else data.get("hive_binding") == pin  # the server must echo the exact pin it executed; checked after the call is recorded and settled
                content = data["choices"][0]["message"].get("content")
                usage = data.get("usage")
                usage = usage if isinstance(usage, dict) else {}  # a usage of the wrong shape is "no usage": charged at the worst case
                tokens = max(0, int(usage.get("prompt_tokens", 0)) + int(usage.get("completion_tokens", 0)))
                if not usage: tokens = len(raw) // 3 + self.pol["sampling"]["max_tokens"]  # conservative when usage is absent
                rec.update(status="ok", http_status=200, response_bytes=len(resp), response_sha256=hashlib.sha256(resp).hexdigest(), response_text=resp.decode("utf-8", "replace"),
                           usage=usage, tokens=tokens, response_model=data.get("model"), provider_request_id=data.get("id"), latency_s=round(time.monotonic() - t0, 3),
                           stats=data.get("stats"), runtime=data.get("runtime"), model_info=data.get("model_info"), cache_count_available=_cache_count_available(usage),
                           http_response_wall_s=http_wall)
                self._log("model_calls.jsonl", rec)
                self._settle(ledger, rid, kind, attempt, raw, usage, time.monotonic() - t0)
                if aid: outcome_attempt(aled, aid, "ok")
                ok_ids = {self.pol["model"]["id"]} | set(self.pol["model"].get("reply_model_ids") or ()) if self.hosted else {self.pol["model"]["id"]}
                if data.get("model") not in ok_ids: raise Invalidated(f"unexpected model id in response: {data.get('model')!r}")  # hosted aliases: config-only list
                if echo_ok is False: raise Invalidated("adapter binding echo differs from the pinned base/adapter/tokenizer/template/runtime identity")
                extra = {} if echo_ok is None else {"adapter_binding_verified": True, "hive_cache": data.get("hive_cache"), "hive_engine": data.get("hive_engine")}  # additive: only for a bound request
                if evaluation is not None: extra["hive_evaluation"] = evaluation  # the result names the frozen candidate it evaluated
                return {**extra, "content": content if isinstance(content, str) else "", "usage": usage, "status": "ok", "attempts": attempt, "seed": seed,
                        "provider_request_id": data.get("id"), "response_model": data.get("model"), "request_wall_s": round(time.monotonic() - t0, 3), "http_response_wall_s": http_wall,
                        "stats": data.get("stats"), "runtime": data.get("runtime"), "model_info": data.get("model_info"),
                        "cache_count_available": _cache_count_available(usage), "request_path": request_path, "measurement_source": measurement_source}
            except Invalidated:
                if aid: outcome_attempt(aled, aid, "invalidated")
                raise
            except KeyboardInterrupt:  # cancelled mid-request: charged the worst case like any unusable reply, recorded as "cancelled", never retried or sent elsewhere
                if aid: outcome_attempt(aled, aid, "cancelled")
                self._settle(ledger, rid, kind, attempt, raw, None, time.monotonic() - t0)
                self._log("model_calls.jsonl", dict(rec, status="cancelled", tokens=0, latency_s=round(time.monotonic() - t0, 3)))
                raise
            except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, http.client.HTTPException) as e:  # odd reply shapes are a clean model error
                self._settle(ledger, rid, kind, attempt, raw, None, time.monotonic() - t0)
                if aid: outcome_attempt(aled, aid, type(e).__name__)
                timed_out = isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
                rec.update(status="timeout" if timed_out else "transport_error", error=scrub(f"{type(e).__name__}: {e}", key), http_status=getattr(e, "code", None), tokens=0, latency_s=round(time.monotonic() - t0, 3))
                if self.hosted and isinstance(e, urllib.error.HTTPError):  # a short, scrubbed look at the provider's error text
                    try: rec["error_body"] = scrub(e.read(65536).decode("utf-8", "replace"), key)[:500]  # scrub the whole text BEFORE cutting: a key echoed at the cut must not leave a fragment
                    except Exception: pass
                self._log("model_calls.jsonl", rec)
        return {"content": "", "usage": {}, "status": "transport_failure", "attempts": attempt, "seed": seed,
                "stats": None, "runtime": None, "model_info": None, "cache_count_available": False,
                "request_path": request_path, "measurement_source": measurement_source}


def _usage_tokens(usage):
    """(fresh input, cached input, output) tokens from an OpenAI-style usage object; raises when it lacks the two counts or they are negative/non-integer."""
    if not isinstance(usage, dict): raise TypeError("no usage")
    p, o = usage["prompt_tokens"], usage["completion_tokens"]
    if isinstance(p, bool) or isinstance(o, bool) or int(p) < 0 or int(o) < 0: raise ValueError("bad usage")
    det = usage.get("prompt_tokens_details")
    c = det.get("cached_tokens") if isinstance(det, dict) else 0
    c = max(0, min(int(c or 0), int(p)))
    return int(p) - c, c, int(o)


def _cache_count_available(usage):
    """Distinguish an explicit provider cache count from legacy unknown-as-zero."""
    if not isinstance(usage, dict): return False
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    prompt = usage.get("prompt_tokens")
    return type(cached) is int and type(prompt) is int and 0 <= cached <= prompt


def _provider_stat(stats, name):
    """Surface only finite nonnegative numeric provider measurements; retain raw separately."""
    value = stats.get(name) if isinstance(stats, dict) else None
    try: valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError: valid = False
    return value if valid else None


def assemble(system, user_head, history_rows, contract, cap, log=None):
    """Build the (system, user) pair. user_head has <<HISTORY>> and <<CONTRACT>> slots; history_rows are already-rendered strings, oldest first.
    Drops the oldest rows one at a time until system+user <= cap UTF-8 bytes; each drop is passed to log. Raises PromptTooLarge if even zero rows is over."""
    rows = list(history_rows)
    while True:
        hist = "".join(rows) if rows else "(none)\n"
        user = user_head.replace("<<HISTORY>>", hist).replace("<<CONTRACT>>", contract)
        size = len((system + user).encode("utf-8"))
        if size <= cap: return system, user, size
        if not rows: raise PromptTooLarge(f"base prompt is {size} bytes, over {cap}")
        if log: log({"dropped_history_row": rows[0][:80], "size_before": size})
        rows.pop(0)


# -- source-workflow gateway: ONE local call that must fit a finite resource lease (resource_leases). Local only; a hosted backend is refused.
SOURCE_CALLS_PER_JOB = 8


def _weights_cached(model, store_root):
    """Keep a distinct verified file identity per path and weight pin.

    Alternating resident models must not evict each other's verification marker.
    A file/pin change still requires the complete hash before any dispatch.
    """
    if not model.weights_path: return
    path, pin = Path(model.weights_path).resolve(), model.pol["model"]["sha256"]
    def identity():
        with path.open("rb") as stream:
            st = os.fstat(stream.fileno())
            key = {"path": str(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                   "ctime_ns": st.st_ctime_ns, "inode": st.st_ino, "sha256": pin}
            if os.name == "nt":
                # Python's Windows ctime is creation time. ChangeTime also
                # changes when same-size bytes are replaced and mtime restored.
                import ctypes, msvcrt
                from ctypes import wintypes
                class BasicInfo(ctypes.Structure):
                    _fields_ = [(name, ctypes.c_longlong) for name in
                                ("creation", "access", "write", "change")] + [("attributes", wintypes.DWORD)]
                info = BasicInfo()
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                if not kernel.GetFileInformationByHandleEx(wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno())),
                                                           0, ctypes.byref(info), ctypes.sizeof(info)):
                    raise ctypes.WinError(ctypes.get_last_error())
                key["windows_change_time"] = info.change
            return key
    key = identity()
    name = hashlib.sha256(json.dumps([str(path), pin]).encode("utf-8")).hexdigest()
    mark = Path(store_root) / "source" / "weights-verified" / (name + ".json")
    try:
        if json.loads(mark.read_text(encoding="utf-8")) == key: return
    except (OSError, ValueError): pass
    model.check_weights("source-workflow")
    if identity() != key:
        raise Invalidated("weight file changed while its hash was being verified")
    tmp = mark.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        mark.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(key), encoding="utf-8")
        os.replace(tmp, mark)
    except OSError as exc:
        # Publication is an optimization: this call already verified the full
        # hash. Windows may deny replacement while another reader has it open.
        if identity() != key:
            raise Invalidated("weight file changed before cache publication") from exc
        if hasattr(model, "_log"):
            model._log("weight_checks.jsonl", {"label": "verification-cache", "status": "uncached",
                       "error": type(exc).__name__, "verified_sha256": pin})
    finally:
        try: tmp.unlink(missing_ok=True)
        except OSError: pass


def prompt_bound(messages, response_schema=None):
    packet = messages if response_schema is None else {"messages": messages, "response_format": {"type": "json_schema", "json_schema": {"name": "hive_reply", "strict": True, "schema": response_schema}}}
    return len(json.dumps(packet, ensure_ascii=True).encode("utf-8")) // 3 + 1 + PROMPT_TOKEN_MARGIN


def _base_only_backend(backend, cfg=None):
    """True when the configured backend entry declares adapter_scope=base_only_baseline (read-only config peek; unreadable or unknown -> False and the ordinary path reports it)."""
    if not backend: return False
    try: return any(e["id"] == backend and e.get("adapter_scope") == BASE_ONLY_SCOPE for e in _dispatch_cfg(cfg)["backends"]["list"])
    except (OSError, ValueError, KeyError, TypeError): return False


LANE_COUNT_MARGIN = 64   # the engine keeps 8 tokens of slack; the rest covers small differences between its count and chat templates


def _lane_tokens(model_id, messages, schema=None):
    """The Basalt server's own token count of `messages` (no generation, no slot), plus a small margin. prompt_bound is only an estimate: text made of
    numbers or codes can hold more tokens than its bytes suggest, and near the context limit that must be known before anything is reserved."""
    from . import roster
    if roster.entry(model_id)["engine"] != "basalt": return 0   # LM Studio has no counter: the caller's estimate stands, as for the everyday model
    body = {"model": model_id, "messages": [m for m in messages if m["role"] != "system"], "system": "\n".join(m["content"] for m in messages if m["role"] == "system")}
    req = urllib.request.Request(roster.entry(model_id)["endpoint"].rstrip("/") + "/messages/count_tokens", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try: return int(json.loads(_local_response(req, 120))["input_tokens"]) + LANE_COUNT_MARGIN + (len(json.dumps(schema)) if schema else 0)   # the count never sees a reply schema: one token per byte at most
    except (OSError, ValueError, KeyError, TypeError) as e: raise Refused(f"the lane could not count the request's tokens ({type(e).__name__}): nothing was sent") from None


class SwapUnavailable(Refused):
    """The on-demand model could not be loaded for this call: nothing was reserved or sent. `code` is gpu_swap's reason code."""
    def __init__(self, error):
        super().__init__(str(error)[:400])
        self.code = error.code


def _on_demand_call(backend, call, root, out_dir, in_limit, out_limit, timeout_s, est_in, category, dispatch_deadline):
    """Run `call` (source_call, now with the model loaded) inside one gpu_swap session. Everything that can be refused is refused BEFORE the long load;
    the caller's timeout covers the request, not the queue and load, but an absolute dispatch_deadline that cannot survive a load is refused at once."""
    from . import discovery as D
    from . import gpu_swap, roster
    from . import resource_leases as RL
    top = roster.limits(backend)
    if out_limit > top[1]: raise ValueError(f"role caps: {backend} replies with <= {top[1]} tokens (asked {out_limit})")
    in_limit = min(in_limit, top[0])   # the caller's allowance, never more than this member takes
    if est_in > in_limit: raise PromptTooLarge(f"assembled input is ~{est_in} tokens, over the {in_limit} limit")
    context = (roster.entry(backend) or {}).get("context") or 0
    if est_in + out_limit > context: raise Refused(f"~{est_in} in + {out_limit} out tokens do not fit the {context}-token context of {backend}: nothing was loaded")
    ok, why = RL.eligible(None, est_in, out_limit, timeout_s, category=category)
    if not ok: raise RL.Refused(why + "; nothing was loaded")
    if gpu_swap.running() != backend and dispatch_deadline is not None and dispatch_deadline - time.monotonic() < (roster.entry(backend) or {}).get("load_s", 0) + timeout_s:
        raise Refused(f"the call's deadline is shorter than loading {backend}: nothing was loaded")
    p = apply_backend(D.pol(), backend)
    _weights_cached(Model(Path(out_dir), pol=p, approval_path=ROOT / p["approval_path"]), root)   # a first full hash takes minutes: not on the request's clock
    result, hold = None, contextlib.ExitStack()
    try:
        with hold:
            session = hold.enter_context(gpu_swap.session(backend))
            result = call(in_limit)
            if result["status"] != "ok": session.failed()
    except gpu_swap.SwapError as e:
        if result is None: raise SwapUnavailable(e) from None
        result["swap_error"] = str(e)[:400]   # the reply is real and booked; the everyday model is not proven back, which every later resident() call reports
    return result


def routed_call(job, *args, backend=None, **kw):
    """source_call for a labelled job (hive.roster.labelled). An explicit backend, a stub, fixture accounting or background work keeps its exact call.
    A model the roster chose (not the caller) that cannot be loaded falls back to the everyday model when that one can take the job."""
    from . import resource_leases as RL
    from . import roster
    if backend or kw.get("stub_endpoint") or kw.get("category", "local_inference") != "local_inference" or RL._BACKGROUND.get() or RL._is_fx(None):
        return source_call(*args, backend=backend, **kw)
    pick = roster.route(job)
    if not pick["backend"]: return source_call(*args, backend=None, **kw)
    try: return dict(source_call(*args, backend=pick["backend"], **kw), job_route=pick)
    except SwapUnavailable as e:
        if e.code in ("swap_restore_failed", "swap_not_ours") or not roster.everyday_can(job): raise
        return dict(source_call(*args, backend=None, **kw), job_route=dict(pick, backend=None, fallback=str(e)))


def source_call(store_root, out_dir, messages, op_key, seed, in_limit=4096, out_limit=2048, timeout_s=240, stub_endpoint=None, backend=None, category="local_inference", response_schema=None, collect_stats=False, resident_trial_id=None, hold_until_completion=False, resident_context=False, sdk_root=None, capture_dir=None, dispatch_deadline=None, service=None):
    """THE central entry for a source-workflow / adaptive local model call: reserve ONE lease (in+out+timeout) in the canonical accounting store, hand it to the Model dispatch boundary as
    a validated ticket (no second reservation), settle measured usage. Callers must NOT reserve around this call (a reused reservation is refused, never re-dispatched).
    A stub endpoint = explicit fixture accounting on `store_root` (rf- leases, no canonical effect); a live call can never be fixture. category: local_inference|maintenance.
    collect_stats opts into the same approved loopback origin's LM Studio v0 chat route; provider timing is reported separately from monotonic outer wall time.
    -> {content, usage, status, finish, lease, active_s, outcome, est_in}. Raises resource_leases.Refused (no lease: nothing was sent), Refused/Invalidated (model not approved/loaded: the
    lease is settled 'error' with 0 usage), PromptTooLarge/ValueError (over the 4096/2048 role caps).
    hold_until_completion (opt-in, additive): the lease is occupancy='until_completion'. Only a 200 reply or a received HTTP error status counts as positive
    completion; any other sent outcome (timeout, transport error, exception) settles 'unknown' and keeps its slot until resource_leases.reconcile_occupancy.
    An exception raised after reservation carries .lease_rid and .lease_sent.
    resident_context (opt-in, additive; real foreground local calls only: no stub, trial, background or non-local_inference category): the complete assembled packet may
    exceed the 4096/2048 role caps up to the ACTUAL effective context of the one resident model, captured read-only (resource_leases.reserve_context under an active
    non-fixture campaign authorization) into capture_dir (default out_dir/resident-capture; must resolve inside out_dir) with sdk_root (default HIVE_LMSTUDIO_SDK_ROOT, then
    local_profile.lmstudio_sdk_root). in_limit is then the caller's allowance for the complete input. Implies hold_until_completion occupancy handling.
    service (opt-in; ONLY for a backend whose config declares adapter_scope=base_only_baseline, which in turn REQUIRES it): the supervisor-owned process-local CPU service context
    (source_model_service.ServiceContext). The backend is resolved before any lease; the call books ONE foreground local_inference lease joined to the service's CPU parent
    (hold peft:<base id>, CPU 0 RAM/0 threads, completion occupancy), the Model gets that parent, the request pins the exact base with adapter None, the listener ownership is proven
    before and after, and the result carries `service` (verified request/response base+tokenizer+template+runtime, engine/cache evidence, parent/call lease and listener identity).
    Limits stay the engine's real 2048 in / 512 out: larger asks are refused, never clipped."""
    gateway_started = time.monotonic()
    from . import discovery as D
    from . import resource_leases as RL
    if type(collect_stats) is not bool: raise ValueError("collect_stats must be a boolean")
    arguments = {k: v for k, v in locals().items() if k not in ("gateway_started", "D", "RL")}
    root = store_root.root if hasattr(store_root, "db") else store_root   # callers may hold the open Store (a pathlib.Path also has .root: do not use getattr); the weights marker needs the directory
    if backend and is_hosted(backend): raise Refused("hosted backends are disabled for source jobs (local-runtime): no unrecorded hosted fallback")
    if type(resident_context) is not bool: raise ValueError("resident_context must be a boolean")
    base_only = _base_only_backend(backend)
    if service is not None and not base_only: raise ServiceRequired("a CPU service context is valid only for a base-only baseline backend: nothing was sent")
    if base_only:
        if service is None: raise ServiceRequired(f"{backend} is a base-only CPU backend: it runs only inside its supervisor-owned service, never through the GPU default or another path: nothing was sent")
        if stub_endpoint or resident_trial_id is not None or resident_context or collect_stats or category != "local_inference" or RL._BACKGROUND.get() or RL._is_fx(None):
            raise Refused("a base-only baseline is real foreground local inference only (no stub/fixture, resident trial or context, LM Studio stats, background work or other category): nothing was sent")
        if type(in_limit) is not int or type(out_limit) is not int or not 1 <= in_limit <= BASE_ONLY_IN or not 1 <= out_limit <= BASE_ONLY_OUT:
            raise ValueError(f"base-only engine caps: a complete packet is <= {BASE_ONLY_IN} in / {BASE_ONLY_OUT} out tokens (asked {in_limit}/{out_limit}): narrow the task, nothing is clipped")
        service.before_call(backend)   # owner pid/token, open, deadline, listener ownership: still before any lease or send
        hold_until_completion = True
        dispatch_deadline = min(gateway_started + timeout_s, service.deadline, *([dispatch_deadline] if dispatch_deadline is not None else []))
    wide = False
    if backend and not stub_endpoint and resident_trial_id is None and not RL._is_fx(None) and not base_only and is_on_demand(backend):   # a resident trial holds its own loaded models
        from . import gpu_swap
        if not gpu_swap.in_session(backend):
            return _on_demand_call(backend, lambda allowed: source_call(**dict(arguments, in_limit=allowed)), root, out_dir, in_limit, out_limit, timeout_s, prompt_bound(messages, response_schema), category, dispatch_deadline)
        wide = in_limit > RL.ROLE_IN or out_limit > RL.ROLE_OUT
        if wide: resident_context = True   # the lane's live context is captured and bound like the resident one
    if resident_context:
        if stub_endpoint or resident_trial_id is not None or category != "local_inference" or RL._BACKGROUND.get() or RL._is_fx(None):
            raise Refused("resident context is real foreground local inference only (no stub/fixture, resident trial, background work or other category): nothing was sent")
        if type(in_limit) is not int or type(out_limit) is not int or in_limit < 1 or out_limit < 1:
            raise ValueError("resident context needs positive integer in_limit/out_limit")
        hold_until_completion = True
        dispatch_deadline = min(gateway_started + timeout_s, dispatch_deadline) if dispatch_deadline is not None else gateway_started + timeout_s
    if dispatch_deadline is not None and dispatch_deadline <= time.monotonic():
        raise Refused("model dispatch deadline exhausted before capture or reservation")
    if not resident_context and (in_limit > RL.ROLE_IN or out_limit > RL.ROLE_OUT): raise ValueError(f"role caps: a complete packet is <= {RL.ROLE_IN} in / {RL.ROLE_OUT} out tokens (asked {in_limit}/{out_limit})")
    est_in = prompt_bound(messages, response_schema)
    if wide: est_in = max(est_in, _lane_tokens(backend, messages, response_schema))
    if est_in > in_limit: raise PromptTooLarge(f"assembled input is ~{est_in} tokens, over the {in_limit} limit")
    fx = bool(stub_endpoint)
    trial_policy, trial_args = None, {}
    if resident_trial_id is not None:
        if fx: raise Refused("resident trial cannot dispatch through a fixture endpoint")
        trial_policy = D.pol()
        if backend and backend != trial_policy["model"]["id"]: trial_policy = apply_backend(trial_policy, backend)
        trial_args = {"resident_trial_id": resident_trial_id, "model_id": trial_policy["model"]["id"]}
    if hold_until_completion:
        if resident_trial_id is not None: raise ValueError("hold_until_completion is not combined with a resident trial (the trial has its own uncertain-hold rule)")
        trial_args = {"hold_model": backend or D.pol()["model"]["id"]}
    if base_only:
        trial_policy = apply_backend(D.pol(), backend)   # resolved BEFORE the lease: a refusal here has nothing to settle, and the default GPU reservation is never made
        if trial_policy["model"].get("adapter_scope") != BASE_ONLY_SCOPE or not trial_policy["model"].get("adapter_slot"): raise Refused("base-only backend is not bound to its adapter slot: nothing was sent")
        trial_args = {"hold_model": "peft:" + service.base_id, "physical_demand": {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}, "occupancy_parent": service.parent_rid}
    if resident_context:
        # Past every no-send guard: only now create the capture directory, and only inside the call's own admitted output directory.
        out_root = Path(out_dir).resolve()
        capture = Path(capture_dir) if capture_dir else Path(out_dir) / "resident-capture"
        if not capture.resolve().is_relative_to(out_root): raise Refused("resident capture directory must be inside the call's output directory: nothing was sent")
        capture.mkdir(parents=True, exist_ok=True)
        if not capture.resolve().is_relative_to(out_root): raise Refused("resident capture directory resolves outside the call's output directory: nothing was sent")
        if not sdk_root and not os.environ.get("HIVE_LMSTUDIO_SDK_ROOT"):
            try:
                from . import local_profile as LP
                sdk_root = json.loads(Path(LP.CONFIG).read_text(encoding="utf-8-sig")).get("lmstudio_sdk_root")
            except (OSError, ValueError, AttributeError): sdk_root = None
        lease = RL.reserve_context(None, op_key, est_in, out_limit, timeout_s, model_id=trial_args["hold_model"], invocation_id=op_key,
                                   sdk_root=sdk_root, capture_dir=str(capture), deadline=dispatch_deadline)   # raises RL.Refused before any request
    else:
        lease = RL.reserve(store_root if fx else None, op_key, est_in, out_limit, timeout_s, category=category, fixture=fx, **trial_args)   # raises RL.Refused before any request
    if lease.get("reused"): raise RuntimeError(f"operation {op_key} already has a {lease['state']} lease (rid {lease['rid']}): reconcile it, never re-dispatch (nested reservation or an uncertain earlier send)")
    sacct = store_root if fx else None
    p = trial_policy or D.pol()
    p.update(max_model_calls=SOURCE_CALLS_PER_JOB, max_tokens_total=SOURCE_CALLS_PER_JOB * (in_limit + out_limit), call_timeout_s=timeout_s, transport_retries=0)   # one lease = one dispatch
    p["local_stats"] = collect_stats
    p["sampling"] = dict(p["sampling"], max_tokens=out_limit)
    if response_schema is not None:
        p["response_schema"] = response_schema
    t0 = time.monotonic()
    try:
        if backend and backend != p["model"]["id"]: p = apply_backend(p, backend)
        model = Model(Path(out_dir), stub=bool(stub_endpoint), endpoint=stub_endpoint, pol=p, approval_path=ROOT / p["approval_path"], timeout=timeout_s,
                      **({"occupancy_parent": service.parent_rid} if base_only else {}))   # every other path constructs the Model with its exact old arguments
        if not stub_endpoint: _weights_cached(model, root)
        model.list_models()
        if base_only:
            service.check_pin(model._adapter_binding())   # the exact base, adapter None, equals what the live service physically holds: still nothing sent
            model._log("service_calls.jsonl", {"event": "before", "op_key": op_key, "lease": lease["rid"], **service.snapshot()})
        if not model.hosted and not stub_endpoint and not base_only:   # a base-only server is not LM Studio: its identity is the pinned echo + listener proof
            from . import model_dispatch as MD
            if MD.loaded(model.endpoint, p["model"]["id"]) is False: raise Invalidated(f"{p['model']['id']} is listed but not loaded in LM Studio")
        if dispatch_deadline is not None:
            remaining = min(timeout_s, dispatch_deadline - time.monotonic())
            if remaining <= 0: raise Refused("model dispatch deadline exhausted during setup; nothing was sent")
            model.timeout = remaining
            model._source_dispatch_deadline = dispatch_deadline
    except BaseException as e:
        RL.settle(sacct, lease["rid"], 0, 0, time.monotonic() - t0, "error")  # nothing was sent: only the wall time spent checking is booked
        if hold_until_completion: e.lease_rid, e.lease_sent = lease["rid"], False
        raise
    dispatch_ticket = None
    try:
        with ticket(lease) as dispatch_ticket: res = model.call("source_edit", messages, seed)
    except BaseException as exc:
        sent = (bool(getattr(model, "_source_dispatch_started", False)) if hold_until_completion
                else dispatch_ticket is None or dispatch_ticket["used"])
        RL.settle(sacct, lease["rid"], est_in if sent else 0, out_limit if sent else 0, time.monotonic() - t0, "unknown" if sent else "error")
        if hold_until_completion: exc.lease_rid, exc.lease_sent = lease["rid"], sent
        if sent and isinstance(exc, (Refused, Invalidated)):
            err = DispatchedError(f"provider request needs reconciliation: {exc}")
            if hold_until_completion: err.lease_rid, err.lease_sent = lease["rid"], True
            raise err from exc
        raise
    last = (model.ledger() or [{}])[-1]
    use, active = res.get("usage") or {}, time.monotonic() - t0
    if res["status"] == "ok":
        pin, pout = int(use.get("prompt_tokens", est_in)), int(use.get("completion_tokens", out_limit))
        RL.settle(sacct, lease["rid"], pin, pout, active, "ok")
        outcome = "ok"
    else:
        outcome = "timeout" if last.get("status") == "timeout" else "error"
        if ((hold_until_completion and getattr(model, "_source_dispatch_started", False))
                or (resident_trial_id and dispatch_ticket and dispatch_ticket["used"])):
            outcome = "unknown"  # A returned transport failure does not prove remote inference stopped.
            if hold_until_completion and isinstance(last.get("http_status"), int):
                outcome = "error"  # the server answered with an HTTP status: request handling ended (positive, unsuccessful completion)
        RL.settle(sacct, lease["rid"], est_in, out_limit, active, outcome)  # no usable usage: charged at the worst case, like Model._settle
    fin = None
    try: fin = json.loads(last.get("response_text") or "{}")["choices"][0].get("finish_reason")
    except (ValueError, KeyError, IndexError, TypeError): pass
    svc = None
    if base_only:  # after settlement (usage is booked whatever follows): prove the listener again and bind the verified identities; a failure discards the reply
        svc = service.finish_call(model, last, res, lease["rid"])
        model._log("service_calls.jsonl", {"event": "after", **svc})
    return {**({"service": svc} if svc is not None else {}), "content": res["content"], "usage": use, "status": res["status"], "finish": fin, "lease": lease["rid"], "active_s": round(active, 3), "outcome": outcome, "est_in": est_in,
            "transport_status": last.get("status"), "http_status": last.get("http_status"),
            "requested_model": model.pol["model"]["id"], "provider_request_id": res.get("provider_request_id"), "response_model": res.get("response_model"),
            "stats": res.get("stats"), "runtime": res.get("runtime"), "model_info": res.get("model_info"),
            "cache_count_available": _cache_count_available(use), "request_path": res.get("request_path"), "measurement_source": res.get("measurement_source"),
            "timing": {"clock": "monotonic", "request_wall_s": res.get("request_wall_s"), "total_wall_s": round(active, 3),
                       "http_response_wall_s": res.get("http_response_wall_s"),
                       "gateway_total_wall_s": round(time.monotonic() - gateway_started, 3),
                       "legacy_timing_note": "request_wall_s includes validation and accounting; total_wall_s excludes lease reservation and settlement; historical values keep their original meaning",
                       "measurement_source": res.get("measurement_source"),
                       "first_token_s": _provider_stat(res.get("stats"), "time_to_first_token") if collect_stats else None,
                       "prefill_s": None, "generation_s": _provider_stat(res.get("stats"), "generation_time") if collect_stats else None,
                       "tokens_per_second": _provider_stat(res.get("stats"), "tokens_per_second") if collect_stats else None}}
