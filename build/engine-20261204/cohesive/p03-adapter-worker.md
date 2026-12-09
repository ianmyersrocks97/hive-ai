# P03 harness adapter worker report

Requirement `hive-cohesive-20261204-r1`, 2026-12-05. Local staging, $0 extra spend, no commit, no canonical Store/service mutation, no real model call, no subagents.

## Identity

- Checkout proven first: cwd `C:/hive-work/cmp`, git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (tree already dirty from other owners; none of their files touched).
- Actual route: T3 → Claude Agent SDK, `claude-sonnet-5-5` (coordinator-chosen over the Opus 78% advice for a disjoint bounded module). Cost/usage for this worker: unknown (not exposed).
- Owned files created (nothing else edited): `src/hive/harness_adapter.py`, `src/hive/harness_proxy.py`, `tests/test_harness_adapter.py`, `tests/test_harness_proxy.py`, this report, `p03-adapter-*` evidence. Read-only: AGENTS.md, P02/P01/DISK_POLICY/p03 discovery, Prompt 03 + common directive, `resource_leases.reserve/settle`, `disk_admission`, `bounded`, `m2_model.source_call/_gated_fetch`, `source_workflow._step/_propose/_plan_edits` (NOT `Supervisor._maintenance`, repaired candidate, evaluator material or TV inputs).
- Disclosure: exploratory `opencode debug …` probes and two stub runs (≈20 MB, all under my owned `p03-adapter-state/`) ran **before** the disk helper existed, so they were not P01-reserved. Every later run (tests, evidence run) reserved via `disk_admission` on an isolated fixture store. The owned temp dir was removed afterwards (exact path verified).

## Run the checks

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
python -m pytest tests/test_harness_proxy.py tests/test_harness_adapter.py -q -p no:cacheprovider    # 36 tests, ~80 s (4 launch the REAL opencode CLI; skip if absent)
```
Do not use `python -I` with the repo: `-I` ignores PYTHONPATH and imports the installed `D:\Repos\hive-ai` copy.

## Installed-configuration isolation evidence (opencode 1.18.33)

Evidence files: `p03-adapter-isolation-evidence.json`, `p03-adapter-stub-route-evidence.json`, `p03-adapter-stub-proxy-ledger.jsonl`, `p03-adapter-stub-opencode-events.jsonl`. Source of truth is the CLI's own `opencode debug paths|config|agent hive-code`, run by `verify_isolation` before every invocation:

- Env names read from the installed binary (not docs): `OPENCODE_CONFIG`, `OPENCODE_TEST_HOME` (redirects "home"), `OPENCODE_DISABLE_{AUTOUPDATE,MODELS_FETCH,PROJECT_CONFIG,CLAUDE_CODE,EXTERNAL_SKILLS,DEFAULT_PLUGINS,LSP_DOWNLOAD,SHARE,PRUNE}`, `OPENCODE_PURE`, plus `XDG_{CONFIG,DATA,STATE,CACHE}_HOME`, `TEMP/TMP`.
- Proven: data/log/repos/cache/bin/config/state/tmp/**home** all resolve under the per-invocation dir. Resolved config: `mcp {}`, `plugin []`, only provider `lmstudio`, `snapshot false`, `share disabled`, `autoupdate false`, `lsp/formatter false`, model `lmstudio/openai/gpt-oss-20b`, `baseURL http://127.0.0.1:<per-run proxy>/v1` (the proof **fails** if it is `:1234`, has any MCP, or any other provider — tested against a bad config with the real CLI). Agent tools = read, glob, grep, edit, write(=edit permission), bash only; `external_directory` denied.
- Global ruflo/studio-brain MCP and the user's skills/CLAUDE.md are not loaded (global config dir + HOME are redirected; external/Claude skill scans disabled). Global config and the 1.3 GB `opencode.db` were only `stat`ed: size+mtime identical before/after. Never copied. The child env is a whitelist (no USERPROFILE/APPDATA/HOME, no `*_API_KEY`); evidence shows `secrets_in_env: []`.
- Findings that changed the design (found by real runs, now covered by tests): `opencode run` **hangs reading stdin** unless stdin is closed (launcher uses DEVNULL); `--format json` events are `step_start | tool_use{tool,state} | text | step_finish{tokens}`; OpenCode **always streams** with `stream_options.include_usage` unset by it (proxy forces it); edit permission patterns are relative to the **git root**, not cwd (adapter emits plain + `*/…` + `*\…` patterns; HIVE's post-run tree diff is the scope authority); a rejected permission **ends the run** (good for scope); `bash` stays enabled only when its `*` rule is `ask` (a `deny` `*` disables the tool) and `run` auto-rejects `ask`; provider `@ai-sdk/openai-compatible` is bundled (no npm fetch); native `tokens.input` **excludes cache reads**.
- Measured per-invocation footprint (stub run): 6.3 MB (xdg/data 1.5 MB, xdg/cache 4.3 MB incl. a 6.7 MB models snapshot copy on first start, tmp 0.5 MB). Reservation: 64 MiB allowance + 2× workspace + 8 MiB Store metadata (`observe_growth:false`), kind `temp` on the invocation dir. Free space at run time C: ≈1.14 GiB (reserve 512 MiB), D: 1.30 GiB.

## What each module does

`harness_proxy.py` (one proxy per invocation, stdlib):
- Upstream pinned: loopback literal + fixed port, `http.client` (no redirects followed; a 302 is a recorded REJECTED), only `POST /v1/chat/completions` (+ local `GET /v1/models`), model must equal the pin, `n` must be 1, client headers are not forwarded. Per-run bearer token; invocation id + request digest in every ledger record.
- Admission for **every** request before any byte leaves; estimate covers messages + tools + tool_choice + response_format (+256 margin) and the clamped output cap against the effective context; refusal → 429, nothing sent.
- Streaming SSE is relayed chunk by chunk and parsed (id, model, finish, tool calls, `usage`); non-stream JSON also supported; response bound; per-call and invocation deadlines; one upstream call at a time.
- Durable fsynced ledger: `DISPATCHED` before connect. Torn stream / upstream 5xx / failure after send ⇒ `UNKNOWN`: lease settled `unknown` (full reservation stays charged), the harness sees a *broken* stream (never a clean end), the invocation freezes and later requests get a non-retryable 422 — the endpoint is not asked again (tested with the real OpenCode, whose own retry hit the frozen proxy; upstream saw exactly 1 call). A restarted proxy reloads the ledger and stays frozen. 4xx = known rejection (0 tokens, relayed verbatim); connect refused = `NOT_SENT`; finished-without-usage = `DONE_USAGE_UNKNOWN` (never zero).
- `usage_summary`: coverage complete|partial|unknown|none; in/out `None` unless complete; cache-write `None` (endpoint does not expose it); semantics label `gateway_sum_of_per_request_endpoint_usage`.

`harness_adapter.py`:
- `HarnessRequest` (task, requirement revision, stable operation, unique invocation, route, pinned base hash, workspace, allowed files, packet ref+digest, deadline, owner+generation, execution owner) with `.digest`; `check_result()` → `CURRENT | LATE | INVALID`; `record_late()` appends fsynced evidence and touches no projection; `execute()` re-reads the live projection **after** the call so a moved fence/revision/invocation turns a good result into LATE.
- Exact hashes: `files_hash`/`resulting_hash` over the allowed files; `collect_changes` diffs the whole workspace against the base (anything outside the allowed files, binary, or deleted ⇒ violation, edits withheld); edits use the existing source shape `{file, find, replace}` (whole-file, unique); change.patch text via difflib.
- `OpenCodeRoute`: reserve P01 disk → stage owned workspace copy (pinned tree untouched) → per-invocation proxy → config + whitelist env → isolation proof → ONE native `opencode run` under `bounded.run_bounded` (Job Object tree kill at the deadline/exit; tiny `python -I -c` launcher applies env because `run_bounded` has no env parameter) → parse events + ledger → result (status OK | NO_CHANGE | FAILED | VIOLATION | TIMEOUT | UNKNOWN) with native session id/turn/cursor, usage, actual endpoint/response models/provider request ids/lease ids. `resume_session` maps to `-s`. Disk released in `finally`.
- Usage: gateway (proxy ledger) is authoritative; OpenCode's native totals are reported beside it with `added_to_gateway:false`, `double_counted:false`, and a delta check that accounts for native input excluding cache reads. Original provider label (`lmstudio`) is kept separate from the actual endpoint/response model.
- T3 routes (`t3-codex`, `t3-claude`): `build_t3_brief` (child returns FULL final text per allowed file + echoes the request digest, never a patch to apply) and `result_from_t3` which validates parent-supplied delegate/read/control receipts: provider family, actual model present, delegate/read name the same child thread, digest echo, scope, usage presence/semantics (`None` ⇒ coverage `unknown`, never zero, never added to gateway totals). No receipts ⇒ `HostCallbackRequired` (fail closed).

## T3 discovery (honest)

No HIVE-callable authenticated subagent endpoint exists. `t3 --help` / `t3 thread --help` offer `list|start|send|show` only (`start` = top-level thread: out of scope, not run) and nothing for delegate/cancel; `delegate_task`, `task_status`, `task_cancel`, `t3_thread_read/send/interrupt` are MCP tools in the parent's own session. Credentials/pairing files were not read. ⇒ **host callback required**: the parent runs the native tools and passes the receipts to `result_from_t3`.

## Concrete source bridge (parent integrates after Opus releases `source_workflow.py`)

At the top of `source_workflow._propose(s, jid, c, jd, n, op, pk, stub)`, behind an optional contract key so the existing path is unchanged when absent:

```python
hc = c.get("harness")                                   # e.g. {"route": "opencode-local"}; absent -> existing M.source_call path
if hc:
    from . import harness_adapter as HA
    pkt = s.read_artifact(pk["packet_ref"]); j = s.get(JOB + jid)
    packet_text = "\n\n".join(m["content"] for m in pkt["messages"])
    req = HA.request_from_source(task_id=jid, requirement_revision=j["requirement_revision"], operation_id=pk_operation_id,   # stable: f"{jid}:{rev}:propose#{n}"
                                 source_dir=jd / "work", allowed_files=c["allowed_files"], packet_ref=pk["packet_ref"], packet_text=packet_text, route=hc["route"],
                                 fence={"owner": j["lease"]["owner"], "generation": j["lease"]["generation"]}, deadline_ts=time.time() + _left(j))
    verdict, res = HA.execute(req, runner, current=lambda: _current_projection(s, jid), evidence_dir=jd / "harness", base_texts=<allowed files at base>)
    if verdict != "CURRENT": raise Blocked("harness result is %s; evidence %s" % (verdict, res["evidence_ref"]), "re-run under the current fence/revision", "harness")
    rc = HA.to_propose_receipt(res)                     # same keys _propose returns; edits (or None + diagnostic) go through the EXISTING _parse/_plan_edits/_apply/check/delivery/rollback
    rc["reply_ref"] = s.put_artifact({"kind": "source_reply", "job_id": jid, "attempt": n, "harness": rc["harness"]})
    return rc
```
- `runner` = `HA.OpenCodeRoute(state_root=<jd/'harness'>, admission=HP.ResourceAdmission(<store>, model_id="openai/gpt-oss-20b", context_length=32768), packet_text=packet_text, check_commands=(<declared check>,), disk=(<store>, None), global_paths=<optional>)` bound as `lambda r: route(r, source_dir=jd/'work')`; for T3 routes the runner is a parent callback `lambda r: HA.result_from_t3(r, <receipts from the native bridge>, base_texts)` (it may raise `HostCallbackRequired`, which the caller maps to Blocked).
- Recovery by invocation: a recovered reply is matched by `(invocation_id, request_digest)`; `<inv>/result.json` + `proxy-ledger.jsonl` are the call log (the existing `_recover_reply` looks only at the Model log and cannot see harness calls). A DISPATCHED ledger record with no terminal ⇒ UNKNOWN ⇒ never re-dispatch (use `hive work reconcile`).
- `_bump` must book usage from `rc["usage"]` only when not `None`; harness usage is the proxy ledger (gateway) — do **not** also book harness-native numbers.
- Fence fields (`requirement_revision`, lease `generation`) must exist on the job (P02 owner); until then `_current_projection` can only compare owner/generation.

## Needed shared admission API (Opus/integrator-owned; NOT implemented here)

```python
resource_leases.reserve_harness(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, context_length, invocation_id, fixture=None) -> lease   # lease has "rid","in","out"; reused=True means "never dispatch"
```
Category `coding_harness` (LOCAL): skips the 4096/2048 role caps; refuses unless `input+output <= context_length` **and** `model_id`/`context_length` equal the captured resident configuration; keeps `gpu_concurrency` (one live lease; each *chat request* leases separately, serialized by the proxy); idempotent per `operation_key` (`harness:<invocation_id>:<ordinal>`); the existing `resource_leases.settle(store_root, rid, in, out, active_s, outcome)` is reused unchanged (`unknown` keeps the full reservation charged). Until it exists `ResourceAdmission.admit` raises `AdmissionRefused` — **nothing falls back to `local_inference`** (tested: no request leaves). Open decision for the integrator: whether a long-held per-request lease should wake queued maintenance between requests (current design releases between requests, so another job can win the GPU lease mid-session and the harness request then gets 429).

## Coverage matrix (what is actually proven)

| Item | Status |
|---|---|
| Proxy/adapter logic, identity, late handling, exact hashes, scope, T3 receipt validation | 36 fixture tests pass |
| Real installed OpenCode ↔ proxy ↔ scripted **stub** upstream: read/edit/check tools, streaming, usage, ledger, isolation, disk reservation, scope rejection, torn-call freeze | proven (stub, not a model) |
| Real `gpt-oss-20b` through the route | **not run** (needs the shared admission API + parent go) |
| OpenCode crash recovery with `-s <session>` | wired (`resume_session`), **not exercised** |
| Mid-session cancel | proxy `cancel()` + Job Object kill at the deadline only; no `/session/{id}/abort` use |
| Codex / Claude via T3 | boundary + receipt validation only; no start/observe/control exercised; host callback required |
| Source `_propose` bridge | designed above, **not applied**; no runtime-HIVE route coverage is claimed |
| Gateway/`m2_model` aggregation | not touched; harness usage is booked only from the proxy ledger |

## Known limits / next owner actions

- Context fit is unverified against the real model: the OpenCode system prompt + 6 tools estimates ≈7.8k tokens (bytes÷3, conservative) before any file content; the 32768 context is shared with a 4096 output cap.
- Edit-path patterns rely on `*/file` wildcards when the workspace sits inside a repo; the tree-diff is the actual scope control.
- The `LAUNCH` shim exists only because `bounded.run_bounded` lacks an env parameter; if the integrator adds one the shim can go.
- Model ids and config are pinned in `harness_adapter`; no weights, downloads, model swaps or LM Studio calls were made.
