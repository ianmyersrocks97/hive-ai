# P11 root controller rereview

**Launch verdict: CLEARED for root's supervised registered scoped observation. B1?B4 and the named ReadOnlyStore compatibility issue are closed on final helper `81b16f80b4869aa1ab2d3bb1476bde106ec7d1a252215def7292741882d15ed6`. No concrete blocker remains. This is not live-cycle success or full P11 acceptance.**

Target proved first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Review was static/read-only; no helper import/execution, tests, probes, network, runtime actions, staging or canonical writes.

## B1?B4 closure

- **B1:** Pure prospective cadence checks exact scoped counters and excludes expired CM triggers. NOT_DUE, STOP and uninitialized MAINT return while still held. Positive finite observer budget is mandatory; monotonic expiry becomes a recorded refusal followed by restrictive cleanup. Planned 300 seconds limits observation only, without changing cadence, work deadlines or kill authority.
- **B2:** Exact admission pid21792/token134410452943140077 is checked before opens/writes. Preflight uses a finally-closed ReadOnlyStore. Cleanup covers partial release failures, can restrict the same exact dead owner, and refuses a displaced instance. Original, cleanup and validation errors remain separate. Persistence failure prints the unpersisted result. Exit0 requires a qualified unit, confirmed pause/hold and no errors.
- **B3:** Existing slot/history is captured; an unchanged stale terminal record cannot satisfy observation. Fresh scope/n/start time, prior-history archival, current registered identity/liveness, controls and cadence ordinal are checked. Fresh YIELDED never qualifies completion.
- **B4:** Quiet checks source, supervisor jobs, hooks, WO runnable predicate, side tasks, OL submit/watch readiness and open graphs before/during observation. Registration remains separate; cycles only release controls and observe the real registered supervisor, with no direct unit execution.

**Named RO fix:** the intermediate `a860?` helper is superseded. Final quiet avoids `ctl.no_foreign_work/WO.next_runnable`'s incompatible Store-only wrapper. Its WO predicate matches the existing state/disk/live/hold/combine conditions; other predicates borrow the read-only view. The added fixture opens an actual ReadOnlyStore, accepts quiet state, detects queued WO and explicitly closes it. Final tests hash `9c62a50b1f9f0eda8951cc4959999a96f3874f2c76423ea6140b78e0c470e289`.

## Final source and restart evidence

Current MT `82019671?` and SV `44fac47f?` match the previously cleared exact tested bytes. Integration receipt discloses binary backups and MT LF?CRLF normalization. Current readiness SHA256 is `213f0c4010f183eaba487a0cdf4b491484e621553ea9cdee74ba146577aacea5`: **all 131 listed file hashes match; zero stale entries**.

Retained restart receipt records old11088 dead and new `sup-3416-b8004d`, pid3416/token134410670836214207, paused. Its token creation time is after the latest readiness-listed source timestamp. I checked that comparison from file metadata/receipt only; I did not probe the process. The helper's existing fresh preflight must still pass at invocation.

Successful UP qualification now requires the exact watch ID, one new observation, verified supervisor-step origin with matching owner/pid/token/ordinal, and persisted last_ordinal. Evaluate requires the target hypothesis and state change. Empty/wrong-kind COMPLETE is rejected. Full lease-record digests and work-order/source/composition/checkpoint boundaries are checked, replacing the old lease-index-only proof.

## Retained validation and limits

I read the actual logs: final controller **30 passed in 2.40s**, earlier 29 passed in 2.37s, integrated real-checkout focused source family **242 passed in 65.99s**. The initial nonexistent-filename attempt ran zero tests and remains retained; reported holds were released. These are root's executions, not mine; I executed/collected zero tests. The 242 run is the nine-file focused family, not broad regression.

Root reports no helper registration/cycle yet. Proceed through its planned supervised registration and separate UP then OL scope calls, using the frozen helper and explicit 300-second observation budget. No additional features or runtime criteria are requested.

Known limits remain disclosed: queued work can race after quiet (observer re-holds/refuses; no queue lock); pause/hold controls future boundaries rather than killing in-flight work; a hard-killed helper cannot execute finally. Lost admission or displaced ownership can prevent re-hold, but cannot be reported as success: held_confirmed/error fields and nonzero exit retain that outcome.

Only these two new reports are writable. Exact root reservation and live start token are freshly verified through explicitly closed ReadOnlyStore before each report write. Router tester .95/Sonnet .715 heuristic; reused authorized Codex gpt-6.1-sol high, $0 extra, native usage unknown, no subagents.
