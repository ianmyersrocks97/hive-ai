# P11 C1v2 independent review

**C1 is closed statically; the two exact tested source files are cleared for root integration with exact backups and disclosed EOL normalization. The root controller is not cleared as written: four control/observation blockers remain. This is not full P11 acceptance.**

Target proved first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. No existing edits, tests, native/model/runtime/controller calls, canonical writes or staging. Only these two new review reports are written.

## Candidate identity and exact-byte integration

I reconstructed each v2 patch against its current baseline **in memory**, requiring every removed/context line to match; then compared that candidate to the retained tested overlay. Both normalized texts match **exactly**, and serializing the candidate as CRLF reproduces the tested bytes exactly.

| File | Current before | Tested after | EOL |
|---|---|---|---|
| maintenance.py | `7576d1eb?` | `820196718004b3108ac3818fb327c61d1a6b1a8f3b645ab0030065077224bf7d` | 1142 LF ->1194 CRLF |
| supervisor.py | `86c4ec68?` | `44fac47fdd6ab2a24f63a94bcd8007eee656abd3a56a4d920f9c6aedb1b2c2ee` | 735 CRLF ->763 CRLF |

Exact tested inputs are `C:/hive-work/p09-checks/p11-scope-v2b-20261206T131533/full/src/hive/{maintenance,supervisor}.py`. Tests match `c6ca30f105c20a6363eb6d3619df369dec43f8cece4b5a3a0c634a1658019cee`.

The MT v2 patch is byte-identical to v1, SHA256 `5cd176ab?`. Its LF candidate hashes to v1's `74f50c30?`; the same candidate serialized CRLF hashes to v2's `82019671?`. There is no unexplained semantic delta. SV v2 patch is `91111984?`. Root reports that `git -c core.autocrlf=false apply --check` rejects SV hunk386 because the patch is LF and the baseline CRLF; I did not rerun it.

**Qualified integration method:** under root's fresh admission, verify both exact before hashes; preserve exact binary backups and their hashes; copy only the two named tested byte streams; verify the exact after hashes above. Explicitly disclose MT's whole-file LF?CRLF conversion??CRLF preserved? applies only to SV. Avoid a fresh text-mode rewrite or an unverified forced patch. No criteria/runtime change is authorized by this EOL reconciliation. Integration and backup writes were not performed here.

## C1 and default-path assessment

- Matching exact ordered scope reads its own `MAINT.scoped` counters. First/different scope falls back to full counters; only the latest scoped slot is retained.
- Scoped due calculation drops expired CM evaluations. COMPLETE and FAILED consume only scoped episode/composition/time counters plus shared `n`; all prior full fields remain unchanged. Old backlog plus expired CM therefore cannot retrigger unchanged scope.
- YIELDED consumes no MAINT counters, remains due and reuses/archives the ordinal.
- Absent/null scope retains the original full due formula, CM/full dispatch, and original four-field completion write, dropping the scoped slot.
- Scope restriction, owner fencing and foreground/pause/stop/STOP gates remain. Scoped dispatch itself excludes full CM/promote/repair/ranker/cleanup. Tier/id ordering and first-unit-that-did-work behavior remain.

A different scope is **not unconditionally due**: it inherits full episode/time triggers, and deliberately ignores expired-CM-only triggers. No new timer or force-run authority is introduced.

## Root-controller blockers

Reviewed helper SHA256: `68fa4889129ed23f0db246a8c4eea1568bae6c931ad7b0f34de960279daaced7`. It remained unchanged.

**B1: No prospective due/STOP gate and no finite observation exit: a valid scope which is not due leaves an alive supervisor idling inside while True forever.** (`p11-runtime-scope-control.py:95-121`)

v2 _due ignores expired CM for scopes and uses matching scoped counters; first/different scopes use full counters, not an unconditional force. Controller only checks scope syntax, alive owner, foreign work and refusal count. A STOP file also keeps the owner paused without changing those conditions.

Smallest repair: While still paused/held, evaluate the requested scope's existing cadence from a read-only snapshot (no temporary supervisor/numbering/counter edits); return a saved NOT_DUE/STOP result before releasing if false/blocked. Add a bounded observer failure exit for no progress, owner/control/ordinal divergence; an observer budget is not a new maintenance timer or work authorization.

**B2: Finally does not guarantee pause/hold or a failure receipt when the owner dies or is displaced.** (`p11-runtime-scope-control.py:122-127; p09-runtime.py:44-50`)

Loop asserts owner alive, then finally calls ctl.flags; flags itself asserts the same owner is alive and current. On owner death it deterministically raises before snapshot/save. A root-hold error at line123 also prevents the restrictive write/receipt; cleanup exception masks the original.

Smallest repair: Separate failure capture, restrictive cleanup and evidence persistence with nested try/finally; record cleanup_error and held_confirmed explicitly. For unchanged exact INST but dead owner, a root-authorized restrict-only transaction may fence that same identity and set pause/hold without requiring it alive. If owner changed, do not control the foreign instance; save/report that hold was not confirmed and require fresh root recovery. Never label success unless paused+held was read back. Pin hold() to pid21792/token134410452943140077 as well as live state.

**B3: An existing terminal/YIELDED record at MAINT.n+1 can be mistaken for the new observed cycle; owner registration changes are not checked in the wait.** (`p11-runtime-scope-control.py:97-118`)

YIELDED intentionally leaves n unchanged and reuses that ordinal. The controller does not snapshot the existing slot/history or require a fresh started_at. Same-scope old YIELDED is accepted immediately; different-scope old YIELDED causes immediate assertion. B.identity_state(owner) checks the process, not whether INST still names it.

Smallest repair: Snapshot the expected slot/history before release; require a newly changed/fresh record for this release with exact scope and n, without requiring that polling catch fast MAINTENANCE. Revalidate exact INST owner/pid/token and requested control scope each poll; reject unexpected n advance. A fresh YIELDED remains non-completion (return2), with its receipt preserved.

**B4: Unpausing can run an earlier unscoped supervisor lane before the requested maintenance cycle.** (`p11-runtime-scope-control.py:67-75,104-107; supervisor.py:_step/_operational_cycle; p09-runtime.py:no_foreign_work`)

_step runs graph/jobs/source/orders/side drain and _operational_cycle before maintenance_hold/scope. The reused no_foreign_work guards source/orders/supervisor jobs/hooks but not runnable side tasks or OL.actionable. A REGISTERED/SUBMITTING hypothesis or SUBMITTED+terminal job is actionable and can invoke oplearn_submit/watch in the earlier lane, even though the requested scope forbids them.

Smallest repair: Add explicit read-only refusal for runnable side work and OL.actionable before release (and recheck during observation), plus other earlier-lane readiness relevant to this root run. Keep the owner paused/held and save a preflight refusal if present; do not execute units directly to clear it. The helper cannot guarantee prevention of newly queued work racing after release; abort/re-hold and retain evidence on any such change.

## Correct controller path and remaining evidence limits

The helper correctly separates registration from runtime execution: `UL.register` registers; `cycle` releases fenced controls and observes the existing supervisor. It does not directly invoke a maintenance/unit function or construct a supervisor. Normal `ctl.flags` atomically checks exact current owner/pid/token and liveness; normal finally restores scope and pauses/holds; outer finally closes Store. The failure cases above prevent a general safety clearance.

For UP-before-OL ordering, root should use separate commands: register; `cycle --scope upstream_watch`; then `cycle --scope oplearn_evaluate --scope oplearn_observe`. A mixed scope does not express that sequence. COMPLETE alone proves a cycle record, not a target unit: inspect actual kind/id, fresh watch ordinal/origin and target hypothesis change. The lease-index-only snapshot cannot prove each lease record stayed unchanged.

Reused `p09-runtime.py` review was restricted to `checked/observed/flags/no_foreign_work` and needed bindings. `checked` invokes real Node/LM Studio capture; none of those functions was executed here. Root's promised fresh final readiness and registered restart remain necessary; helper `hasattr/co_consts` checks are not hash qualification. Also, helper `preflight` opens writable Store before its hold check; executing it is not a pure ReadOnlyStore observation. Its `hold` should enforce the specified root pid/token, not just whichever valid holder the record names.

Author evidence: patched **242 passed**; baseline **189 passed /53 skipped**; mutant failures X1?X5 **7/4/6/18/9**, historical v1 **11 failed /42 passed**. I read the corrected tests (24 static test definitions, 53 reported parameterized cases) and author report; **I collected/executed zero tests and did not independently recount JUnit results**. The overlay excludes four generated deep trees and this is the focused maintenance/supervisor/learning family, not broad final regression. Root clarified that no v2 report JSON exists; the Markdown and actual retained logs/patches are authority, so absence is not a blocker.

Before each report write I freshly verify `dk-bb2e4055a3ec` RESERVED, pid21792/token134410452943140077 matching `storage._start_token`, through explicitly closed ReadOnlyStore. No brain/private evaluator/reserved TV/P08 oracle access, Store writes, tests, cleanup or staging. Router weakmemory .43/Sonnet .84115, complexity .41114; reused Codex gpt-6.1-sol high, $0 extra, native usage unknown, no subagents.
