# P03 source<->harness bridge — worker record

Requirement `hive-cohesive-20261204-r1`. Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (working tree dirty by other owners).
Worker: scoped `claudeAgent/claude-sonnet-5-5`, effort *requested* high (not independently verifiable), $0 extra spend, no subagents, no model/native/OpenCode/T3/service run, no commit/push.
Owned files only: `src/hive/harness_bridge.py` (466 lines), `tests/test_harness_bridge.py` (347), this file, `p03-bridge-check.py`, `p03-bridge-check-*` evidence. No existing file edited.

## What exists

`harness_bridge.propose(store, source_request, *, runner=None, clock, probe)` and `recover(store, ident)` are the targets of the parent's `HA.propose/recover` wrappers. Extras: `supply_host_result(store, invocation_id, receipts)`, read-only `pending_requests(store)`, operator `supersede(store, invocation_id, *, authority, evidence)`, `status(store, invocation_id)`.

- **Identity.** Preserves the source caller's `invocation_id`, `operation_id`, `source_request_digest`, `harness_request_digest` and mints nothing. `HarnessRequest.digest` is kept as a third `native_request_digest`. `harness_request_digest` is recomputed over the body (source `_canon`/`_sha` rule) and `source_request_digest` over the packet artifact (`messages`+`limits`); either mismatch is `Blocked` with no intent. Source int revision `n` maps to the adapter string `r<n>` (stored both ways); fence comparison stays on the int (`storage.check_fence` against the job lease).
- **Canonical contract.** Job -> `contract_ref` is read-only truth. The request's `harness`, allowed files, route and base commit must equal it; native config (`state_root`, `exe`, `upstream`, `context_length`, `max_out`, `call_timeout_s`, `timeout_s`, `read_files`) comes from the contract only. `state_root` is required (no `jd/harness` default). Native deadline = `min(source deadline, now + harness.timeout_s)`; `call_timeout_s` reaches `OpenCodeRoute`.
- **Task transform.** Drops the old JSON-only SYSTEM; passes the packet's user task with read/edit/check instructions, editable files, read-only API files (contract `context_files`, `harness.read_files`, and path tokens in objective/constraints that exist in the staged tree), and the exact declared check command(s) with `{work}` -> `.`. A check needing `cwd`/`env` is refused (not approximated). Packet text, base texts and request are content-addressed artifacts; `packet_digest`/`source_tree_hash` are bound in the native request.
- **Durability.** In ONE `BEGIN IMMEDIATE`: source fence re-check, identity re-check, same-operation unresolved-invocation guard, then `harness/inv/<invocation_id>` record (state DISPATCHED / HOST_PENDING), `harness/op/<operation_id>` index and an evidence event — all before any runner call. Result is recorded as an immutable artifact + KV ref (`RESULT_RECORDED`); a result ref is never replaced (conflicts are listed, original kept). Events are evidence-only (`record_evidence`), so `project_job` gaps are not introduced.
- **Recovery.** `recover` re-reads the exact invocation. DISPATCHED + the route's own `result.json` (path derived from the stored `state_root` with the adapter's sanitize rule) is hash-checked against the immutable request (`HA.check_result`, stored base texts, own request digests) then recorded; DISPATCHED with no durable result, UNKNOWN, INVALID, LATE, SUPERSEDED, HOST_PENDING are `NeedsReconciliation` (never a new run). Fresh-generation adoption needs unchanged revision + operation + the job's *current* source invocation and appends reattachment evidence; otherwise the result is kept as LATE evidence and `Fenced`/`NeedsReconciliation` is raised. A stale caller (`SW._FENCE`) cannot adopt.
- **Return shape** (`hive-harness-bridge-result-v1`): `finish`, `model`, `provider`, `native{turn_id,session_id,turn,cursor,provider_request_ids}`, `usage{in,out,coverage,...}`, `active_s`, `edits`, `diagnostic`, `output_refs`, `check_refs`, the three digests, int + string revision, `book_once_key`, `native_resulting_hash`, `source_plan_preview`, `result_ref`, `request_ref`, full `ha_result`. It passes the real `SW._harness_receipt`.
- **Usage honesty.** in/out only when the gateway ledger is `complete` (or the ledger proves zero calls and the status is known); partial/unknown stay `None` with `known_in/out` beside; harness-native totals are never added; T3-reported usage is evidence only (`t3_reported`), never booked as local-model usage.
- **CRLF.** `source_plan_preview` (read-only call of source `_plan_edits`) labels the planned/delivered hashes against `native_resulting_hash`; the native hash is *not* claimed to be the delivered hash when newline handling differs.
- **Host route (t3-codex / t3-claude).** Persists the brief + digest as HOST_PENDING and raises `Blocked(kind="host")`. `supply_host_result` validates through `HA.result_from_t3`, check_result and the live identity; stale, conflicting or invalid callbacks are evidence only; identical resupply is idempotent. The module launches no process (test patches `subprocess` to fail).
- **Missing real boundary** (default runner only): absent `state_root`, native executable, `reserve_harness/settle_harness`, or an unreachable pinned endpoint (TCP connect only, no request) is a concrete `Blocked` BEFORE any intent. Runner exceptions: `RequestInvalid` with no events/result/ledger dispatch = REFUSED (provable no-effect, retry allowed); anything else = UNKNOWN + `NeedsReconciliation`; a `result.json` present after an exception is honoured.

## Evidence

Wrapper `p03-bridge-check.py` reserves a real canonical disk hold (56 MiB temp + 4 MiB Store output = 60 MiB <= 64) via `hive.disk_admission` and holds it until pytest exits.

| Run | Result | Disk hold |
|---|---|---|
| `p03-bridge-check-a4793773e2` | 18 failed / 3 passed — a bug in my test helper (`Runner.__init__` tuple unpack), plus the wrapper crashing while printing non-UTF-8 output afterwards. **Retained, not a bridge verdict.** | `dk-73894a679a72` RELEASED |
| `p03-bridge-check-ba1b318814` | **21 passed** in 5.81 s (`checks.xml`, `receipt.json`) | `dk-41a70f656006` RELEASED |

Source hashes (identical before/after the passing run; source may move under Opus): `harness_bridge.py a776888c…41f8`, `test_harness_bridge.py c0de2ca7…3fc`, `harness_adapter.py df026a2b…ef63` (was `4176d459…` when first read), `harness_proxy.py f6ba2241…`, `source_workflow.py 635afcbf…`, `storage.py 49c80880…`, `resource_leases.py 4217da13…`, `disk_admission.py 5b9467ac…`, `operator_runtime.py d3a4885f…` (full hashes in the receipt).

Covered: identity/three digests/source receipt acceptance, intent-before-effect, crash after result before ack (fresh generation, reattachment, immutability, no rerun), lost-result refusal, 4 tamper kinds, source/full digest mismatch, contract forgery, displaced generation (before and during), amendment (before and during), same-operation attempts + supersede, runner failure classification, host pending/supply/duplicate/conflict/stale/failed-receipt, partial/unknown/zero usage, no double accounting, CRLF labelling, default-route boundary refusals.

## Integration needs in files I do not own (not edited)

1. **`source_workflow._harness_receipt` must be idempotent/atomic per invocation** (`book_once_key` = invocation_id). Today `_bump` + `usage.unknown` run unconditionally, so a crash after the receipt books but before `source.step_done` followed by `recover` would double-book. Record the booked invocation in the same `_mut` that books it, skip on repeat.
2. **`_recon_propose`**: `recover` returns `None` only when no intent exists or the invocation was provably REFUSED before any effect; current source turns every `None` into `NeedsReconciliation`, so a retry after a pre-intent `Blocked` is over-blocked. Propagate `None` as "safe to retry" (the bridge already raises `NeedsReconciliation` itself for every unresolved case).
3. A displaced producer gets `storage.Fenced`; source already re-raises `Fenced` without parking.
4. Coordinator for T3 routes: read `pending_requests(store)`, run native delegate/read/control, call `supply_host_result`, then resume the job (recover returns the receipt).

## Limitations (honest)

- **No real route was run.** All native behaviour is an injected fake writing a route-shaped `result.json`; the default `OpenCodeRoute` path is exercised only through its pre-intent refusals. Real-route qualification, OpenCode bash permission for a checker script that lives *outside* the staged workspace (absolute path, `external_directory` deny), and the real proxy/lease/disk path remain parent work.
- Read-only API files are a heuristic over contract text. The derived runtime contract's objective does not name `storage.py` or the transaction helper; add `harness.read_files` (or `context_files`) so the harness is told to read them.
- `source_plan_preview` calls the private `SW._plan_edits`; if renamed it degrades to `available: false`.
- The tree is hashed by `request_from_source` and again by `OpenCodeRoute` (cost on a 2,322-file base); the bridge adds only a name walk.
- A same-operation RESULT_RECORDED invocation also blocks a new invocation until `supersede` (e.g. `reconcile --redo` after acknowledgement); `supersede` records evidence only and releases no disk/model hold.
- The native disk reservation held by a dead Mind stays UNCERTAIN under P01 rules; the bridge does not touch it.
- OpenCode session resume stays unqualified (never passed). Ruflo semantic match 0.45 and Sonnet 65% were advisory only.
