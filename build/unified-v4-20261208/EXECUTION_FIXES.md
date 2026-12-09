# Execution boundary repairs — 8 December 2026

Local implementation evidence, not independent acceptance. The original execution
review run remains **FAILED/incomplete** because its provider interrupted
finalization; its saved attacks/results remain useful reproduction evidence.
`EXECUTION_REVIEW.md` is preserved unchanged as the historical report.

## Target and isolation

Verified before and after: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. All launched commands used that explicit
working directory. Existing dirty/untracked work was preserved. No git mutation,
model/network call, service change, canonical `C:/hive-work/demo/c5d` Store,
private evaluator, holdout or brain access. Execution fixtures, redirected output,
receipt/source corruption, and concurrent SQLite writers used OS temporary
directories only. No campaign allowance was created or renewed.

Owned repairs: `work_orders.py`, `pantheon_runtime.py`, `site_tools.py`, the
read-only helper in `selection_pipeline.py`; new regression tests and this report.
`task_control.py` was read but not changed. Parent's F03/F06/F07 and receipt-pin
fixes were preserved. No CLI, operator, resource, slot, verifier, projection or
S08 integration was added.

## Changes

- **F01:** canonical executor checks every existing output ancestor for symlink,
  junction or reparse redirection before mkdir, at dispatch preparation, at the
  native effect boundary and inside the shared tool invocation. Physical output
  must remain inside the authorized Store. Site tools independently reject linked
  artifact ancestors and recheck a supplied Store output boundary. This also
  protects ordinary legacy jobs using those shared paths.
- **F02:** creation writes an immutable submission pin into the canonical
  work-order definition in the existing creation transaction. Queue/run refuse a
  pinned task until binding commits; interrupted binding replays through the
  existing intent journal. No second queue or runnable pending interval exists.
  Binding has an immutable authority artifact and a matching owner event; current
  job projection, definition, task, recipe, mapping and revision are authenticated
  by the canonical queue/executor, dispatch commit and effect boundary. Bounded
  zero-model tool execution holds the existing SQLite writer transaction around
  its final fence/authentication check and effect, serializing amendments with
  that effect. Pending jobs amended before binding refuse binding. Ordinary
  legacy work remains runnable. Converting an already-runnable unbound legacy
  collision is refused; submit a distinct order.
- **F04:** executable recipes require the exact known site input/output schemas,
  no graph edges, sequential combine, sequential/omitted run, empty context
  policy, and supported settings only. Unused member configuration cannot claim
  behavior. Every tool still consumes the original site directory. RCP02 remains
  a template label and grants no additional retrieval implementation.
- **F05:** OBS requires rehashing and resolving the real observer artifact,
  equality with the accepted attempt, packet/artifact linkage, an immutable
  executor observation event, current typed job projection, unchanged source
  manifest and unchanged output manifest. Corruption/source drift withholds
  observations and reports evidence problems. Claims pin the producing attempt's
  revision rather than relabel historical bytes to a later requirement revision.
  Binding records are authenticated before claims/control authority is used.
- **F08:** read-only queries never open SQLite against the source Store. They
  capture a bounded main+WAL pair twice and require byte equality (at most five
  attempts), then open a disposable copy with `mode=ro`, query-only, and a frozen
  read transaction. Committed WAL remains visible. Source sidecars are not
  created; temporary SQLite sidecars are removed when the view closes. A changing
  Store fails closed after bounded retries; the maximum copied pair is 512 MiB.
  `immutable=1` is deliberately not used on live WAL databases.

## Retained tests and measured results

Commands used `PYTHONPATH=src`, `PYTHONDONTWRITEBYTECODE=1`, pytest
`-q -p no:cacheprovider --tb=short`.

- Historical reviewer result: **13 failed, 22 passed**; author's original focused
  suite **55 passed**. Those historical runs do not constitute acceptance.
- Repaired retained reviewer suite: **35 passed in 16.94s**.
- Existing runtime/control/work-order suite: **55 passed in 57.77s**.
- Initial new regression suite: **15 passed in 11.22s**.
- New regression + selection suite during development: **41 passed in 28.56s**.
- Combined development run (review, new, runtime, controls, work orders,
  selection): **132 passed in 107.50s**. Small final binding/control/OBS
  authentication changes overlapped that run; it is not claimed as the final
  source-frozen combined run.
- Final source-frozen review + new regression run: **53 passed in 34.07s**
  (35 retained attacks + 18 new cases).
- Final source-frozen runtime/control/work-order/selection rerun: **79 passed in
  79.71s**. Together the two final source-frozen runs cover all **132 cases**;
  no failures, skips or xfails.

The 18 new cases exercise interrupted binding/replay; amendment while pending;
binding edit/deletion/definition substitution; dispatch-before/after amendment;
source drift; cross-step observer substitution; unsupported recipe semantics;
real late junction redirection in the shared invocation; committed WAL visibility,
frozen reads, SQL-write refusal, source byte/path preservation and transactional
consistency with a concurrent writer.

Only two objectively stale retained assertions changed: stale legacy work now
requires zero cursor/OBS because execution is refused; untouched legacy initial
records may omit `held_pause`, so the assertion uses `.get`. No boundary attack
was removed, skipped or weakened.

## Source identity

SHA-256 before this worker's repairs and final snapshot. The before runtime hash
already includes the parent's F03/F07 fixes; the historical reviewer hash differs.

| File | Before | After |
|---|---|---|
| `work_orders.py` | `756063676b405441ceeb3499e664da01030492f31e3204991ea74f6e4f7217b5` | `401b0bbf69ce019a244332286fab4c27b48f5005f50a9d43d1ea9d3fa7f1d34a` |
| `pantheon_runtime.py` | `1bd83bd7da2053a1db1cb2986d5eff1fbc6788a92e7686cb09b79b7e8d1a849a` | `17d497e034b529031fc3756854f7f2f90def523540345a5253b2277794e098e6` |
| `site_tools.py` | `80f2cc3bc2402882253c092a56bfb28e1979577744ba8587e853c85cef51ec92` | `71a9b758540430787fd552b28edde3732bbe6e1499ad952c646cc85779e0df67` |
| `selection_pipeline.py` | `b66e5ea23df17851480da225fd64387921f74ff00a2a8d4eb42911c32b6e47f0` | `edc68936a60f9c4dea60feee56bc5a45238a3d4400a90084843a1471675a3e00` |
| `task_control.py` (unchanged) | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` | same |

Final test hashes: retained review
`3f9acb3350a17d92c10473538f21b2fdb6b23fe79e381605958f164fdde715fe`;
new fixes `1f9b9640db126b97cd14cb407d631ddec14620c7406eaaf639173435531c6e0`.
Preserved historical report hash:
`bb532c8ce8832e369d03fd71907a538d7de895ba1389db2920729a480dc19b66`.

## Remaining integration limits

S08 policy readiness remains false and no new VER/REF authority, external tools,
models, spending, network, R2/R3 or grants are wired here. Next integration work
owns those connections. Existing pre-repair bindings without the new immutable
authority record fail closed at execution; no silent migration is attempted.
Site-tool source pins changed, so previously frozen descriptors correctly refuse
code drift. New tests are local deterministic mechanism evidence, not device,
live campaign or independent acceptance evidence. Portable ancestor checks do
not claim an OS sandbox against an adversary continuously replacing filesystem
paths between individual system calls.
