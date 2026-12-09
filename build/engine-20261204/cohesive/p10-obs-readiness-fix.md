# P10 OBS wrapper: bounded readiness handshake (run-002 "OBS is not ready")

**FIXED_FAKE_VALIDATED. Not run against OBS; run-002 and earlier roots untouched; no automatic rerun; no completion claim for run-003.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) re-proved fresh through a closed ReadOnlyStore before each write group (`p10-obs-readiness-fix-scratch/logs/01-hold-proofs.log`). The 41044b28 marker fix is preserved. Changed: wrapper, fake, tests, backups and this report only. Requirements `1a6d732b...` and checker `808345e3...` unchanged; src/config/P07/AppData, frozen AR/AL untouched. Route: reused Sonnet 5.5 subscription, $0 extra.

## What run-002 actually showed (read-only, `C:/hive-work/p10-obs/run-002`)

Receipt: `start: RuntimeError: GetVersion: OBS is not ready to perform the request.`, then `StopRecord` failed with `WinError 10038` (the wrapper had already closed the socket yet kept it as `self.obs`), `WM_CLOSE` at spawn+2.284 s did not exit in 20 s, forced, FORCED_STOP. The OBS log shows the websocket client was accepted at 14:17:15.028, BEFORE `Server started` (.032) and `Startup complete` (.033); our socket was dropped at .041 (code 1006); the scene collection was still loading (`Switched to scene 'P10'` at .149). So OBS accepts the websocket and even completes Identify while it is still loading and answers requests with status 207 NotReady.

## Client check (scripts/resource_profile.py, read-only)

`Obs.request()` raises `RuntimeError(f"{rtype}: {comment}")` from the failed status and DROPS the status code; `connect()` raises OSError/ConnectionError for refusal/closed/upgrade/auth failures. Retrying on the comment string would be fragile, so the fix keeps the code: `Guard.probe_ready()` sends GetVersion with the client's own `_send/_msg` framing and raises `NotReady` only for status 207, `ObsRequestError(code, comment)` for any other failed status.

## Design (wrapper `_launch`, the only lifecycle change)

One existing `CONNECT_DEADLINE_S` (35 s) bounds connect plus readiness; the existing 0.25 s launch poll interval (named `POLL_S`) paces retries; no new budget or arbitrary sleep. Retried: status 207 (polled on the same open connection) and transient connect/transport errors (the failed socket is closed and the next attempt reconnects, so a closed socket is never reused). Fatal at once: any other failed status, a GetVersion answer without `obsVersion`, a stale generation (pid/token/owner), a foreign listener. `self.obs` is assigned ONLY after readiness, so a failed handshake leaves nothing for `stop()` to use (no websocket StopRecord on a not-ready OBS; the existing owned-handle stop and job-close path runs). Every attempt is preserved in `start.ready_attempts` (receipt) and `evidence/ready-attempts.json`, including the final `deadline/refused` record with whether the owned process exited. PID/token/listener/root/ownership checks are unchanged (the probe re-verifies the owner generation each attempt; listener ownership is checked once ready).

## WM_CLOSE startup race (inspection, no lifecycle broadening)

Run-002 posted WM_CLOSE 2.284 s after spawn, about 0.1 s before OBS finished loading the scene, and it did not exit (forced, exit code 1). The normal path now cannot reach StopRecord or WM_CLOSE before the websocket reports ready; P07's qualified sessions closed gracefully after a full session (`first_exit`/`reopen_exit` exited, code 0). That the 207 gate clears exactly when OBS can honour WM_CLOSE is an inference (obs-websocket's NotReady until its frontend has finished loading), not verified here. Not changed: a never-ready or fatal handshake still falls through to the existing stop (WM_CLOSE, 20 s grace, forced owned-handle stop, job close), which in real OBS may again need the 20 s before the forced exit; that is bounded and retains evidence.

## Exact changed scope and hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | d00947abcbe2ce30ec8558b461ef9ccdbd455c55de4af26ce4542d7806e6bf2e |
| p10-obs-fake.py (flags --listen-delay, --not-ready-for, --never-ready, --fail-version, --bad-version) | e00907c209634859655d5970386a5afb59d1d4c705ddd72b0501b2f91c4fedbb |
| p10-obs-tests.py (+5 readiness tests, 63 total) | 6fd2be88b69b8a501935eb018b9d0ec4966e30c11cc9b7eca6451afbad6fa52c |
| exact before copies (beside artifacts, `.txt`): capture / fake / tests | 41044b28c417a6c1df1c0c98e019e10dfb9a6bff8ca651b0b3f7e3dffc7134f1 / 376357289531c61338c1a15e9dbef444bbc6c4555e75bb7701df99d69147c3a3 / 5a15bec9436c4e1ad550b435ed5ebc6130f4430e210ad98ea92ec571de10974a |
| unchanged: checker / requirements | 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 / 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |

Diffs retained: `logs/40-capture.diff` (129 lines, the wrapper diff below), `41-fake.diff`, `42-tests.diff`.

```diff
@@ -38,6 +38,8 @@
 PORT, MUTEX = 27110, "Local\\HIVE_P10_OBS_portable"
 CONNECT_DEADLINE_S, SHUTDOWN_GRACE_S = 35, 20  # inherited from the P07-qualified launch()/close_owned(); liveness bounds, not capture budgets
 SCHEMA = "hive-p10-obs-receipt-v1"
+POLL_S = 0.25  # the launch loop's existing retry interval (inherited from P07 launch()), reused for readiness polls: not a new budget
+NOT_READY_CODE = 207  # obs-websocket RequestStatus::NotReady, "OBS is not ready to perform the request."
 MARKER = "portable_mode.txt"  # the generated OBS portable sentinel: not a bound runtime member; the wrapper writes its own empty one
 SEQ, BG, SCROLL = "P10 sequence", "P10 background", "P10 scroll"
 EXPECTED_ITEMS = {BG, SCROLL, SEQ}
@@ -265,6 +267,17 @@
             self.handle = None
 
 
+class ObsRequestError(RuntimeError):
+    """An obs-websocket request answered with a failed status. resource_profile.Obs.request keeps only the comment, so the readiness probe keeps the code too."""
+    def __init__(self, kind, code, comment):
+        super().__init__(f"{kind}: {comment}")
+        self.kind, self.code, self.comment = kind, code, comment
+
+
+class NotReady(ObsRequestError):
+    """The ONLY transient answer: OBS accepted the websocket but has not finished loading (status 207)."""
+
+
 class Guard:
     """Every OBS request re-verifies the owned generation (token + owner record) and measures its own round trip (P07 GuardedObs pattern)."""
     def __init__(self, native, identity, host, owner_path, latencies):
@@ -279,6 +292,25 @@
         finally:
             self.lat.setdefault(kind, []).append(round((self.host.perf() - t) * 1000, 3))
 
+    def probe_ready(self):
+        """GetVersion with the generation guard, keeping the obs-websocket status code (the P07 client's request() drops it): 207 -> NotReady (retry), any other failed status -> ObsRequestError
+        (fatal). Uses the P07 client's own framing (_send/_msg) on the open connection; the latency of every attempt is recorded like any request."""
+        if json.loads(self.owner_path.read_bytes()) != self.identity or not self.host.alive(self.identity["pid"], self.identity["token"]):
+            raise Refusal("stale application session generation")
+        rid, t = uuid.uuid4().hex, self.host.perf()
+        try:
+            self.native._send({"op": 6, "d": {"requestType": "GetVersion", "requestId": rid, "requestData": {}}})
+            while True:
+                m = self.native._msg()
+                if m["op"] == 7 and m["d"]["requestId"] == rid:
+                    st = m["d"]["requestStatus"]
+                    if st.get("result"):
+                        return m["d"].get("responseData") or {}
+                    cls = NotReady if st.get("code") == NOT_READY_CODE else ObsRequestError
+                    raise cls("GetVersion", st.get("code"), st.get("comment"))
+        finally:
+            self.lat.setdefault("GetVersion", []).append(round((self.host.perf() - t) * 1000, 3))
+
     def close(self): self.native.close()
 
 
@@ -406,23 +438,57 @@
             raise Refusal("new native process start token unavailable")  # self.ident stays None: stop() then works from the owned Popen handle alone
         self.ident = dict(pid=self.proc.pid, token=token, argv=argv, started_at=h.now(), generation=uuid.uuid4().hex, exe_sha256=sha(c.exe))
         dump(c.run / "owner.json", self.ident)  # before any websocket request or record effect
+        # Bounded readiness handshake (one CONNECT_DEADLINE_S for connect + ready). run-002 showed OBS accepts the websocket BEFORE it finishes loading and answers GetVersion with status 207;
+        # that, and only that (plus transient connect/transport errors), is retried. A real error (other failed status, no obsVersion, stale generation, foreign listener) fails at once.
+        # self.obs is assigned ONLY after readiness, so a failed handshake can never leave a closed socket for stop() to use. Every attempt is preserved in start.ready_attempts and evidence/ready-attempts.json.
         deadline = h.perf() + CONNECT_DEADLINE_S
-        while self.proc.poll() is None and h.perf() < deadline:
-            try:
-                native = RP.Obs.connect(port=c.port, password=self.secret, timeout=2)
-            except (OSError, ConnectionError):
-                h.sleep(0.25)
-                continue
-            self.obs = Guard(native, self.ident, h, c.run / "owner.json", self.lat)
-            try:
-                self.start_facts["version"] = self.obs.request("GetVersion")
-            except BaseException:
-                native.close()
-                raise
-            if h.listener_pids(c.port) != {self.ident["pid"]}:
-                raise Refusal("listener ownership is not the owned pid")
-            return
-        raise Refusal("owned OBS did not expose its isolated websocket")
+        attempts, native = self.start_facts.setdefault("ready_attempts", []), None
+
+        def note(phase, outcome, **kw):
+            attempts.append(dict(n=len(attempts) + 1, wall=h.now(), phase=phase, outcome=outcome, **kw))
+        try:
+            while self.proc.poll() is None and h.perf() < deadline:
+                try:
+                    if native is None:
+                        native = RP.Obs.connect(port=c.port, password=self.secret, timeout=2)
+                    guard = Guard(native, self.ident, h, c.run / "owner.json", self.lat)
+                    version = guard.probe_ready()
+                except NotReady as e:  # a clean status on an open connection: poll again on the same socket
+                    note("ready", "not_ready", code=e.code, comment=e.comment)
+                    h.sleep(POLL_S)
+                    continue
+                except (OSError, ConnectionError) as e:  # not listening yet / closed / timed out: drop the socket, reconnect next attempt
+                    note("connect" if native is None else "transport", "transient", error=f"{type(e).__name__}: {str(e)[:120]}")
+                    if native is not None:
+                        try:
+                            native.close()
+                        except Exception:
+                            pass
+                        native = None
+                    h.sleep(POLL_S)
+                    continue
+                except BaseException as e:
+                    note("ready", "fatal", error=f"{type(e).__name__}: {str(e)[:160]}", code=getattr(e, "code", None))
+                    raise
+                if not isinstance(version, dict) or not version.get("obsVersion"):
+                    note("ready", "fatal", error="GetVersion answered without obsVersion")
+                    raise Refusal("GetVersion answered without obsVersion: not an obs-websocket server")
+                if h.listener_pids(c.port) != {self.ident["pid"]}:
+                    note("ready", "fatal", error="listener is not the owned pid")
+                    raise Refusal("listener ownership is not the owned pid")
+                note("ready", "ready")
+                self.start_facts["version"] = version
+                self.obs, native = guard, None
+                return
+            note("deadline", "refused", owned_exited=self.proc.poll() is not None)
+            raise Refusal(f"owned OBS did not become ready within {CONNECT_DEADLINE_S}s (owned process {'exited' if self.proc.poll() is not None else 'alive'}); last attempt: {attempts[-1:] if attempts else None}")
+        finally:
+            if native is not None:
+                try:
+                    native.close()
+                except Exception:
+                    pass
+            dump(c.evidence / "ready-attempts.json", attempts)
 
     def _scene(self):
         o, ev = self.obs, self.cfg.evidence
```

## Tests (own DA scratch `C:/hive-work/p10-obs-readiness-fix-scratch`; fake only)

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q -k ready build/engine-20261204/cohesive/p10-obs-tests.py` (5 passed, `logs/11-targeted-b.log`).

- `test_ready_transient_not_ready_then_ready_retries_on_the_open_connection_and_records_every_attempt`: the fake accepts, completes Identify and answers 207 for 1.5 s, then is ready; CLOSED_CLEAN, run-002's exact comment preserved on at least two attempts, one `ready`, receipt and evidence agree, checker ACCEPTED_MECHANICAL.
- `test_ready_transient_transport_and_connect_errors_are_retried_with_a_fresh_socket_and_preserved`: attempts transport (dead socket) then connect refusal then ready; 3 connects, so the dead socket was not reused. (Windows delays an OS-level refusal to a not-yet-listening loopback port itself, so this is injected at the client layer; my first version using `--listen-delay` therefore never saw a refusal and was replaced.)
- `test_ready_never_ready_is_a_bounded_refusal_with_owned_cleanup_and_no_closed_socket_use` (deadline shortened to 2.0 s on the same constant): bounded refusal text, at least 3 not_ready attempts plus the deadline record, no `10038`, no StopRecord, no recording, owned process gone, reservation RELEASED/error.
- `test_ready_non_transient_failure_is_fatal_at_once_with_owned_cleanup[--fail-version|--bad-version]`: exactly one attempt, fatal, never retried, owned cleanup, reservation error.

Discrimination (`logs/20-*.log`): the historical 41044b28 wrapper fails all 5; mutants: retry disabled (207 fatal) fails 2, non-transient retried fails 1, `self.obs` set before readiness (the run-002 closed-socket bug) fails 3, failed socket kept and reused fails 1 (it only gives up at the 35 s deadline). Because `_launch` is on every run path I also ran the 33 tests that reach it (`ready or marker or i1 or b1 or full_lifecycle or library_seam or stale_generation or source_policy or unconfirmed or forced_stop or failed_sample`): 33 passed (`logs/12-launch-path-regression.log`). The remaining 30 (checker tampering, preflight blockers, plan, governor) were not re-run.

## Evidence, failures and holds

Two readiness tests failed on first run (my test defects: `--bad-version` fatal notes carry no `code` key; the `--listen-delay` refusal test as explained above); both fixed, logs `10-targeted-a.log`. All 9 own reservations are RELEASED/ok (`logs/30-canonical-readback.log`); run-002's reservation `dk-10583f5de2e7` remains RELEASED/error as root left it; root hold RESERVED. Scratch and logs retained, nothing cleaned.

## Limits

Real OBS is still unverified: that real obs-websocket answers 207 with exactly code 207 on every not-ready request (observed only as the comment text in run-002; the fake uses code 207), that `GetVersion` leaves its connection open while not ready (the run-002 log shows the connection stayed accepted until we closed it), how long a real OBS stays not ready, and the real behavior of WM_CLOSE on a never-ready OBS. If the real status code differs from 207, the first real attempt fails fatally with the code in `ready-attempts.json` (no silent retry on a comment string).
