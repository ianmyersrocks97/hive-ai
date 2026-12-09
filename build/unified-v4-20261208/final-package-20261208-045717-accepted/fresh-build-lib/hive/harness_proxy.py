"""P03 loopback per-invocation proxy: the ONLY path an external coding harness (OpenCode) has to the pinned local LM Studio.

One proxy instance serves ONE harness invocation. It binds the invocation id + request digest to a per-run bearer token, admits EVERY actual chat request against the injected
admission owner (the shared resource lease; see `ResourceAdmission` for the API this needs from resource_leases) BEFORE any byte leaves, captures real usage / response id / model,
streams SSE through (OpenCode always streams) and never replays a call whose outcome is uncertain.

  * upstream pin: http + loopback literal + fixed port, http.client (never follows a redirect), only POST /v1/chat/completions; model must equal the pinned id; no client headers forwarded.
  * admission covers the WHOLE assembled body (messages + tools + tool_choice + response_format) + the clamped output cap against the effective context, not the 4096/2048 role caps.
  * durable ledger: DISPATCHED is fsynced BEFORE the upstream connect; a DISPATCHED record with no terminal record (crash, torn stream, upstream 5xx) is UNKNOWN: its lease is settled
    'unknown' (full reservation stays charged), the invocation FREEZES and every later request is refused with a non-retryable 422. A restarted proxy reloads the ledger and stays frozen.
  * usage: raw endpoint usage per call; missing usage is UNKNOWN (never zero); cache-write is never exposed by the endpoint (None). Provider label stays the harness's own label.
This module edits no shared file and calls nothing but the injected admission and the pinned endpoint. Stdlib only."""
from __future__ import annotations

import hashlib, hmac, http.client, json, os, secrets, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import usage_ledger as UL   # endpoint semantics only (openai_chat profile); the proxy ledger stays the gateway authority

LOOPBACK = ("127.0.0.1", "localhost", "::1")
MARGIN = 256            # chat-template allowance, same as m2_model.PROMPT_TOKEN_MARGIN / dispatch_gate (not imported: keep this module light)
MAX_BODY = 8 << 20      # request body bound
MAX_RESPONSE = 16 << 20  # buffered (non-stream) response bound
SOURCE = "gateway_sum_of_per_request_endpoint_usage"   # usage semantics: this ledger is the authority; harness-native totals are reported, never added


class AdmissionRefused(RuntimeError):
    """Nothing was sent: the admission owner refused (or does not exist yet)."""


class ResourceAdmission:
    """Adapter to the canonical resource owner. REQUIRED SHARED API (not present at 561aa33; Opus/integrator-owned, NOT edited here):

        resource_leases.reserve_harness(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, context_length, invocation_id, fixture=None) -> lease
          category 'coding_harness' (LOCAL); skips the ROLE_IN/ROLE_OUT 4096/2048 caps; refuses unless input+output <= context_length AND model_id/context_length equal the captured resident
          config; keeps gpu_concurrency; idempotent per operation_key (reused=True must not dispatch).
        resource_leases.settle_harness(..., completion_observed=bool, outcome=str) separates physical completion from usage coverage.

    Until that exists, admit() raises AdmissionRefused: this never falls back to category 'local_inference' (it would be refused above 4096 or silently misuse the category)."""

    def __init__(self, store_root, *, model_id, context_length, fixture=None, reserve=None, settle=None, sdk_root=None):
        self.store_root, self.model_id, self.context_length, self.fixture = store_root, model_id, context_length, fixture
        self._reserve, self._settle = reserve, settle
        self.sdk_root, self.capture_dir = sdk_root, None

    def admit(self, *, op_key, invocation_id, est_in, max_out, timeout_s):
        from . import resource_leases as RL
        fn = self._reserve or getattr(RL, "reserve_harness", None)
        if fn is None:
            raise AdmissionRefused("shared admission API resource_leases.reserve_harness is missing: no harness request is sent until the resource owner provides the coding_harness reservation")
        try:
            capture = {key: value for key, value in dict(sdk_root=self.sdk_root, capture_dir=self.capture_dir).items() if value is not None}
            lease = fn(self.store_root, op_key, est_in, max_out, timeout_s, model_id=self.model_id, context_length=self.context_length, invocation_id=invocation_id, fixture=self.fixture, **capture)
        except RL.Refused as e:
            raise AdmissionRefused(str(e)) from None
        if lease.get("reused"):
            raise AdmissionRefused(f"operation {op_key} already holds reservation {lease.get('rid')}: a reused reservation is never dispatched again")
        return lease

    def settle(self, lease, usage, outcome, active_s, *, completion_observed):
        from . import resource_leases as RL
        fn = self._settle or getattr(RL, "settle_harness", None)
        if fn is None: raise AdmissionRefused("shared settlement API resource_leases.settle_harness is missing; hold retained")
        i, o = (usage or {}).get("prompt_tokens"), (usage or {}).get("completion_tokens")
        return fn(self.store_root, lease["rid"], i, o, active_s, completion_observed=completion_observed, outcome=outcome)


def estimate_tokens(body):
    """Conservative input estimate of the WHOLE request the model will see (messages AND tool definitions AND response_format), same bytes//3 + margin rule as the gateway."""
    packet = {k: body.get(k) for k in ("messages", "tools", "tool_choice", "functions", "response_format") if body.get(k) is not None}
    return len(json.dumps(packet, ensure_ascii=True).encode("utf-8")) // 3 + 1 + MARGIN


def digest(b):
    return hashlib.sha256(b if isinstance(b, bytes) else json.dumps(b, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_ledger(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try: out.append(json.loads(ln))
                except ValueError: continue   # a torn last line: the DISPATCHED line before it still marks the call uncertain
    except FileNotFoundError:
        pass
    return out


def uncertain_calls(records):
    """Unresolved dispatches and explicit UNKNOWN outcomes remain unsafe across restart."""
    last = {r["ordinal"]: r for r in records if "ordinal" in r}
    return sorted(n for n, r in last.items() if r.get("state") in ("DISPATCHED", "UNKNOWN") or r.get("settle_error"))


def model_mismatches(records):
    return sorted({r["ordinal"] for r in records if r.get("state") == "MODEL_MISMATCH"})


def usage_summary(records):
    """Aggregate the TERMINAL records. Coverage: complete (every call reported usage) | partial | unknown (calls but none reported) | none (no calls). Unknown stays unknown: in/out are
    None unless complete. Cache is covered INDEPENDENTLY of in/out: a call that reported prompt/completion tokens but no valid prompt_tokens_details.cached_tokens leaves cache_read unknown
    (never coerced to 0); an explicit 0 is a measurement. Cache-write is not exposed by the endpoint (None). `unknown_calls` counts in-flight-unknown plus completed-without-usage."""
    last = {r["ordinal"]: r for r in records if "ordinal" in r}
    term = [r for r in last.values() if r.get("state") not in (None, "REFUSED", "NOT_SENT")]
    known = [r for r in term if valid_usage(r.get("usage"))]
    zero = [r for r in term if r.get("state") == "REJECTED"]
    ki = sum(int(r["usage"]["prompt_tokens"]) for r in known)
    ko = sum(int(r["usage"]["completion_tokens"]) for r in known)
    cov = "none" if not term else "complete" if len(known) + len(zero) == len(term) else "partial" if known or zero else "unknown"
    cached = [UL.normalize_usage(r["usage"], endpoint_profile="openai_chat", invocation_id="proxy", request_id=str(r["ordinal"]), observation_id=str(r["ordinal"]))["fields"]["cache_read"] for r in known]
    kc = sum(c for c in cached if c is not None)
    ccount = sum(c is not None for c in cached)
    ccov = "none" if not term else "complete" if ccount + len(zero) == len(term) else "partial" if ccount or zero else "unknown"
    return {"semantics": SOURCE, "coverage": cov, "calls": len(term), "calls_with_usage": len(known), "known_zero_calls": len(zero), "unknown_calls": len(term) - len(known) - len(zero),
            "in": ki if cov == "complete" else None, "out": ko if cov == "complete" else None, "known_in": ki, "known_out": ko,
            "cache_read": kc if ccov == "complete" else None, "known_cache_read": kc, "cache_coverage": ccov, "calls_with_cache_report": ccount,
            "cache_write": None, "cache_write_note": "not exposed by the endpoint"}


class HarnessProxy:
    def __init__(self, *, invocation_id, request_digest, model_id, admission, ledger_path, deadline_ts, upstream=("127.0.0.1", 1234),
                 context_length=32768, max_out=4096, call_timeout_s=600.0, clock=time.time, token=None):
        host, port = upstream
        if host not in LOOPBACK or type(port) is not int or not 0 < port < 65536: raise ValueError("upstream must be a loopback literal host and a fixed port")
        self.invocation_id, self.request_digest, self.model_id, self.admission = invocation_id, request_digest, model_id, admission
        self.upstream = ("127.0.0.1" if host == "localhost" else host, port)
        self.context_length, self.max_out, self.call_timeout_s, self.deadline_ts, self.clock = context_length, max_out, float(call_timeout_s), deadline_ts, clock
        self.ledger_path, self.token = str(ledger_path), token or secrets.token_urlsafe(24)
        self._lock, self._gpu = threading.Lock(), threading.Semaphore(1)   # one upstream request at a time (gpu_concurrency=1); the ledger lock is separate
        self._cancel = threading.Event()
        os.makedirs(os.path.dirname(self.ledger_path) or ".", exist_ok=True)
        self.records = read_ledger(self.ledger_path)
        for rec in self.records:
            for key, expected in (("invocation_id", invocation_id), ("request_digest", request_digest), ("model_id", model_id)):
                if key in rec and rec[key] != expected:
                    raise ValueError(f"ledger {key} does not match this invocation")
        self.frozen = bool(uncertain_calls(self.records) or model_mismatches(self.records))
        self._ordinal = max([r.get("ordinal", 0) for r in self.records] + [0])
        self.server = self.thread = None

    # -- lifecycle
    def start(self):
        proxy = self
        class H(_Handler): owner = proxy
        self.server = _Quiet(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        return self

    def stop(self, timeout=30):
        """Stop admissions and client handlers; return true only after every ledger writer exits."""
        self.cancel()
        if not self.server: return True
        if self.thread and self.thread.is_alive(): self.server.shutdown()
        self.server.close_clients()
        self.server.server_close()
        return self.server.wait_handlers(timeout)

    def wait_idle(self, timeout):
        """True once no upstream request is in flight (the harness tree is gone but a drained call may still be settling)."""
        if not self._gpu.acquire(timeout=max(0.01, timeout)): return False
        self._gpu.release(); return True

    def cancel(self):
        """Stop admitting new requests (in-flight call finishes or hits its deadline); the native process is ended by its own deadline/tree owner."""
        self._cancel.set()

    @property
    def base_url(self): return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    # -- ledger
    def _append(self, rec):
        with self._lock:
            try:
                with open(self.ledger_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, sort_keys=True) + "\n"); f.flush(); os.fsync(f.fileno())
            except OSError:
                self.frozen = True
                raise
            self.records.append(rec)

    def summary(self):
        s = usage_summary(self.records)
        s.update(frozen=self.frozen, uncertain_ordinals=uncertain_calls(self.records), model_mismatch_ordinals=model_mismatches(self.records), invocation_id=self.invocation_id, request_digest=self.request_digest)
        return s

    def _next(self):
        with self._lock:
            self._ordinal += 1
            return self._ordinal


class _Quiet(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self._clients = set()
        self._clients_cv = threading.Condition()
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        with self._clients_cv: self._clients.add(request)
        try: super().process_request(request, client_address)
        except BaseException:
            with self._clients_cv:
                self._clients.discard(request); self._clients_cv.notify_all()
            raise

    def process_request_thread(self, request, client_address):
        try: super().process_request_thread(request, client_address)
        finally:
            with self._clients_cv:
                self._clients.discard(request); self._clients_cv.notify_all()

    def close_clients(self):
        with self._clients_cv: clients = list(self._clients)
        for conn in clients:
            try: conn.shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def wait_handlers(self, timeout):
        with self._clients_cv:
            return self._clients_cv.wait_for(lambda: not self._clients, timeout=max(0, timeout))

    def handle_error(self, request, client_address): pass   # a harness that hangs up mid-stream is normal; the ledger, not stderr, is the record


class _Handler(BaseHTTPRequestHandler):
    owner: HarnessProxy
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *a): pass

    def _send(self, code, obj, extra=None):
        b = json.dumps(obj).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def _err(self, code, kind, msg, extra=None): self._send(code, {"error": {"type": kind, "message": msg}}, extra)

    def do_GET(self):
        o = self.owner
        if not self._auth(): return
        if self.path.rstrip("/") == "/v1/models": return self._send(200, {"object": "list", "data": [{"id": o.model_id, "object": "model"}]})   # answered locally: nothing forwarded
        self._err(404, "hive_route_not_permitted", "only POST /v1/chat/completions is permitted")

    def _auth(self):
        got = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(got, self.owner.token):
            self._err(401, "hive_bad_token", "invocation token missing or wrong"); return False
        if (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]") not in LOOPBACK:
            self._err(403, "hive_host", "loopback Host required"); return False
        return True

    def do_POST(self):
        o = self.owner
        if not self._auth(): return
        if self.path.split("?")[0] != "/v1/chat/completions": return self._err(404, "hive_route_not_permitted", "only POST /v1/chat/completions is permitted")
        if o.frozen: return self._err(422, "hive_invocation_frozen", "an earlier request has an uncertain outcome; this invocation never replays it and accepts no more requests")
        if o._cancel.is_set(): return self._err(422, "hive_cancelled", "invocation cancelled")
        try: n = int(self.headers.get("Content-Length") or "")
        except ValueError: return self._err(411, "hive_length", "Content-Length required")
        if not 0 < n <= MAX_BODY: return self._err(413, "hive_body", f"request body must be 1..{MAX_BODY} bytes")
        raw = self.rfile.read(n)
        try: body = json.loads(raw)
        except ValueError: return self._err(400, "hive_json", "body is not JSON")
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list): return self._err(400, "hive_shape", "messages list required")
        if body.get("model") != o.model_id: return self._err(400, "hive_model", f"only the pinned model {o.model_id!r} is permitted")
        if body.get("n") not in (None, 1): return self._err(400, "hive_n", "n must be 1")
        remaining = o.deadline_ts - o.clock()
        if remaining <= 0: return self._err(408, "hive_deadline", "invocation deadline passed; nothing was sent")
        # whole assembled request vs the effective context; output cap clamped to the proxy's cap (recorded)
        want = body.get("max_tokens") or body.get("max_completion_tokens")
        out_cap = min(int(want), o.max_out) if isinstance(want, int) and want > 0 else o.max_out
        est_in = estimate_tokens(body)
        if est_in + out_cap > o.context_length:
            return self._err(400, "context_length_exceeded", f"assembled input ~{est_in} + output {out_cap} exceeds the {o.context_length}-token context; nothing was sent")
        up = dict(body, max_tokens=out_cap); up.pop("max_completion_tokens", None)
        stream = bool(body.get("stream"))
        if stream: up["stream_options"] = dict(up.get("stream_options") or {}, include_usage=True)
        up_raw = json.dumps(up, ensure_ascii=True).encode("utf-8")
        if not o._gpu.acquire(timeout=max(0.01, remaining)): return self._err(503, "hive_busy", "another request of this invocation is still in flight", {"Retry-After": "2"})
        try:
            # A previous in-flight request can freeze or cancel this invocation while we wait.
            if o.frozen: return self._err(422, "hive_invocation_frozen", "an earlier request is unresolved; nothing further is sent")
            if o._cancel.is_set(): return self._err(422, "hive_cancelled", "invocation cancelled")
            self._dispatch(o, body, raw, up_raw, stream, est_in, out_cap, min(o.call_timeout_s, o.deadline_ts - o.clock()))
        finally:
            o._gpu.release()

    def _dispatch(self, o, body, raw, up_raw, stream, est_in, out_cap, timeout_s):
        ordinal = o._next(); op_key = f"harness:{o.invocation_id}:{ordinal}"
        rec = {"ordinal": ordinal, "op_key": op_key, "invocation_id": o.invocation_id, "request_digest": o.request_digest, "model_id": o.model_id, "call_digest": digest(raw), "upstream_digest": digest(up_raw),
               "est_in": est_in, "max_out": out_cap, "clamped": body.get("max_tokens") != out_cap, "stream": stream, "t0": o.clock()}
        if timeout_s <= 0: return self._err(408, "hive_deadline", "invocation deadline passed; nothing was sent")
        try: lease = o.admission.admit(op_key=op_key, invocation_id=o.invocation_id, est_in=est_in, max_out=out_cap, timeout_s=timeout_s)
        except AdmissionRefused as e:
            o._append(dict(rec, state="REFUSED", reason=str(e)[:400]))
            return self._err(429, "hive_admission_refused", str(e)[:400], {"Retry-After": "5"})
        except Exception as exc:
            o.frozen = True
            o._append(dict(rec, state="UNKNOWN", dispatch_sent=False, reason=f"admission failed: {type(exc).__name__}: {exc}"[:400]))
            return self._err(422, "hive_admission_uncertain", "admission did not return a lease; nothing was sent and accounting requires reconciliation")
        try:
            o._append(dict(rec, state="DISPATCHED", lease=lease.get("rid")))
        except OSError:
            # The durable intent failed before connect. This is a known no-send, so a GPU lease need not leak.
            o.admission.settle(lease, {"prompt_tokens": 0, "completion_tokens": 0}, "error", 0, completion_observed=True)
            return self._err(507, "hive_ledger_write_failed", "dispatch intent could not be persisted; nothing was sent")
        t0 = time.monotonic(); sent = False; res = {"usage": None, "id": None, "model": None, "finish": None, "tool_calls": 0, "done": False, "bytes": 0}
        status, conn, client_gone, outcome, state = None, None, False, "unknown", "UNKNOWN"
        try:
            conn = http.client.HTTPConnection(*o.upstream, timeout=timeout_s)
            conn.connect()   # connect failure = nothing sent
            conn.putrequest("POST", "/v1/chat/completions", skip_accept_encoding=True)
            for k, v in (("Content-Type", "application/json"), ("Content-Length", str(len(up_raw))), ("Accept", "text/event-stream" if stream else "application/json")): conn.putheader(k, v)
            conn.endheaders(); sent = True   # from here the model may run
            conn.send(up_raw)
            resp = conn.getresponse(); status = resp.status
            call_deadline = t0 + timeout_s
            if status != 200:
                data = resp.read(65536)   # a 4xx rejection ran no tokens; 3xx is never followed; 5xx stays uncertain
                known_reject = 300 <= status < 500
                state, outcome = ("REJECTED", "error") if known_reject else ("UNKNOWN", "unknown")
                res.update(bytes=len(data), error=data[:300].decode("utf-8", "replace"))
                self._finish(o, rec, lease, res, state, outcome, status, t0, rejected=known_reject)
                if 400 <= status < 500: return self._relay(status, data)   # the endpoint's own rejection (e.g. context overflow) reaches the harness verbatim
                return self._err(502, "hive_upstream_status", f"upstream answered {status}; not retried or followed")
            if stream:
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
                res["streaming"] = True
            buf = b""; whole = b""
            while True:
                conn.sock.settimeout(max(0.05, call_deadline - time.monotonic()))
                if time.monotonic() > call_deadline: raise TimeoutError("call deadline")
                chunk = resp.read1(65536)
                if not chunk: break
                res["bytes"] += len(chunk)
                if res["bytes"] > MAX_RESPONSE: raise ValueError("response over bound")
                if stream:
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1); _sse(line, res)
                    if not client_gone:
                        try: self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk)); self.wfile.flush()
                        except OSError: client_gone = True   # harness aborted: keep draining for real usage, bounded by the call deadline
                else:
                    whole += chunk
            if stream and buf: _sse(buf, res)
            if not stream: _json_body(whole, res)
            complete = res["done"] or (not stream and res["id"] is not None) or res["finish"] is not None
            if complete and valid_usage(res["usage"]):
                state, outcome = "DONE", "ok"
            elif complete: state, outcome = "DONE_USAGE_UNKNOWN", "unknown"   # finished but no usable usage: full reservation stays charged, never zero
            else: state, outcome = "UNKNOWN", "unknown"                        # torn stream
            state = self._finish(o, rec, lease, res, state, outcome, status, t0, client_gone=client_gone)
            if stream and not client_gone and state != "UNKNOWN":
                try: self.wfile.write(b"0\r\n\r\n"); self.wfile.flush()
                except OSError: client_gone = True
            if state == "UNKNOWN" and stream:   # never present a torn stream as a complete one: break the client connection
                self.close_connection = True
                try: self.connection.shutdown(socket.SHUT_RDWR)   # close() alone leaves the makefile handles holding the socket open
                except OSError: pass
            elif not stream:
                if state == "MODEL_MISMATCH": self._err(502, "hive_response_model_mismatch", "upstream response identity differs from the pinned model; usage was retained")
                else: self._relay(200, whole)
        except BaseException as e:   # any failure after the request bytes left is UNKNOWN; before them it is NOT_SENT
            if res.get("final"): return   # already recorded; this is only the client socket failing
            if res.get("streaming"):      # headers already went out as a chunked 200: the only honest signal is a broken stream
                self._finish(o, rec, lease, res, "UNKNOWN", "unknown", status, t0, note=f"{type(e).__name__}: {e}"[:200])
                self.close_connection = True
                try: self.connection.shutdown(socket.SHUT_RDWR)   # close() alone leaves the makefile handles holding the socket open
                except OSError: pass
                return
            if not sent:
                self._finish(o, rec, lease, res, "NOT_SENT", "error", None, t0, note=f"{type(e).__name__}: {e}"[:200], notsent=True)
                try: self._err(503, "hive_upstream_unavailable", "pinned local endpoint unreachable; nothing was sent")
                except OSError: pass
            else:
                self._finish(o, rec, lease, res, "UNKNOWN", "unknown", status, t0, note=f"{type(e).__name__}: {e}"[:200])
                try: self._err(502, "hive_upstream_uncertain", "outcome uncertain; this invocation is frozen and never replays it")
                except OSError: pass
        finally:
            if conn is not None:
                try: conn.close()
                except OSError: pass

    def _relay(self, code, data):
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

    def _finish(self, o, rec, lease, res, state, outcome, status, t0, rejected=False, notsent=False, **extra):
        res["final"] = True
        if state in ("DONE", "DONE_USAGE_UNKNOWN") and (res["model"] != o.model_id or res.get("invalid_model") or any(m != o.model_id for m in res.get("models", []))):
            state, outcome = "MODEL_MISMATCH", "error"
            o.frozen = True
        if state == "UNKNOWN": o.frozen = True
        active = round(time.monotonic() - t0, 3)
        usage = res["usage"] if valid_usage(res["usage"]) else None
        # settle: measured on success; rejected / not-sent ran nothing (0); everything else keeps the FULL reservation charged ('unknown')
        settle_usage = usage if state in ("DONE", "MODEL_MISMATCH") else {"prompt_tokens": 0, "completion_tokens": 0} if (rejected or notsent) else None
        settle_err = None
        completion_observed = state in ("DONE", "DONE_USAGE_UNKNOWN", "MODEL_MISMATCH", "REJECTED", "NOT_SENT")
        try: o.admission.settle(lease, settle_usage, outcome, active, completion_observed=completion_observed)
        except Exception as e:
            settle_err = f"{type(e).__name__}: {e}"[:200]
            o.frozen = True   # accounting must be reconciled before another request
        o._append(dict(rec, state=state, status=status, usage=usage if state in ("DONE", "DONE_USAGE_UNKNOWN", "MODEL_MISMATCH") else None, response_id=res["id"], response_model=res["model"], response_models=res.get("models", []), finish_reason=res["finish"],
                       tool_calls=res["tool_calls"], bytes=res["bytes"], active_s=active, completion_observed=completion_observed,
                       lease_outcome=outcome, settle_error=settle_err, error=res.get("error"), **extra))
        return state


def valid_usage(usage):
    return isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k] >= 0 for k in ("prompt_tokens", "completion_tokens"))


def _sse(line, res):
    line = line.strip()
    if not line.startswith(b"data:"): return
    d = line[5:].strip()
    if d == b"[DONE]": res["done"] = True; return
    try: j = json.loads(d)
    except ValueError: return
    _absorb(j, res, delta=True)


def _json_body(raw, res):
    try: j = json.loads(raw)
    except ValueError: return
    _absorb(j, res, delta=False)


def _absorb(j, res, delta):
    if not isinstance(j, dict): return
    res["id"] = j.get("id") or res["id"]
    if j.get("model") is not None:
        if isinstance(j["model"], str) and j["model"]:
            res["model"] = j["model"]
            if j["model"] not in res.setdefault("models", []): res["models"].append(j["model"])
        else: res["invalid_model"] = True
    if isinstance(j.get("usage"), dict): res["usage"] = j["usage"]
    for ch in j.get("choices") or []:
        if isinstance(ch, dict):
            if ch.get("finish_reason"): res["finish"] = ch["finish_reason"]
            m = ch.get("delta" if delta else "message") or {}
            tc = m.get("tool_calls") if isinstance(m, dict) else None
            if tc: res["tool_calls"] += sum(1 for t in tc if isinstance(t, dict) and (t.get("id") or (t.get("function") or {}).get("name")))
