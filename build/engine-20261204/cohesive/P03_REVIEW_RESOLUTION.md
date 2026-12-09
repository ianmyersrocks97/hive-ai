# P03 adapter review and integration record

## Current accepted scope and final review resolution

Coordinator acceptance follows the historical reviews below; their earlier pending statements are time-bound, not current status. The final Opus review (`p03-final-integration-review.md`) found no high-severity replay/release/booking defect and identified ten further issues. Final fixes and evidence:

| Finding | Final disposition |
|---|---|
| Capture failure froze an unsent invocation; capture held SQLite write lock | Capture precedes the write transaction; known OS/JSON/subprocess failures are REFUSED. Regression performs another Store write/lease during capture and proves final resource admission still fences it. |
| Disk refusal became UNKNOWN | Known pre-native disk refusal is REFUSED and reaches ordinary BLOCKED(disk) with dynamic wake. Post-start uncertainty remains held. |
| Shared capture request file/full environment | Read-only SDK request goes over stdin in a distinct admitted capture directory with a minimal environment. No inherited API keys/NODE_OPTIONS. Candidate checks still have user OS access; no whole-machine sandbox claim. |
| Operator recovery dead ends | Thin harness pending/status/supply/supersede/reconcile CLI; redo/accept retain old invocation/history and require resolved holds plus structured native terminal proof when uncertain. A dead/parked Mind or absent local holds cannot prove a T3 child stopped. No implicit hold release. Accept without a candidate carries a diagnostic and still cannot bypass apply/check. |
| Response model not compared | Missing/wrong response model freezes further calls and withholds edits; completed measured usage remains booked and the physical slot settles. Restart retains the mismatch. |
| Late T3 callback accepted | Deadline-bound late callbacks are evidence only; on-time durable results remain recoverable after deadline. |
| Non-object T3 result crashed | Diagnosed FAILED result retains usage; no edits. |
| Native Windows home/AppData missing | HOME/USERPROFILE/APPDATA/LOCALAPPDATA point into admitted invocation paths. Real Python home test and installed native runs pass. |
| Nested .git sizing mismatch | Sizing/staging/hash scopes agree; nested .git changes remain visible. |
| Resource provenance indirect | Exact lease IDs, logical resident identity/config hashes and capture artifact references reach bridge/source receipts. |

Root check `p02-test-p03-root-final-fixes` ran152 cases:148 passed, four new assertions used the wrong status dictionary key. Those assertions were corrected and all four passed in `p02-test-p03-capture-assertion-fix`; runtime bytes did not change. All real installed OpenCode stub cases passed. Only the disjoint bridge changed during that run, so it is not an exact-whole-tree pass claim. The final stable-source check/e2e receipts and p03-bridge-review-fixes.md close integration. The known pre-existing uncertain-send test failure remains separate, reproduced earlier at untouched HEAD.

Actual qualification includes the retained environment failure, failed syntax candidate, changed placement-first packet and final local public3/3 pass. Claude's separately frozen candidate delivered through ordinary source apply/check/behavior/deliver and passed held4/4/public3/3. OpenCode session recovery and unobservable T3 raw provider identifiers/usage remain named limits. See p03-acceptance-summary.json for exact hashes and current scope.

This is implementation review, not Prompt03 acceptance. No real resident-model
route, runtime-generated repair or held source evaluation has run yet.

The scoped adapter worker completed as actual `claudeAgent/claude-sonnet-5-5`.
Its original 36 checks include installed OpenCode against a scripted upstream;
they do not qualify a real model. Its disclosed first approximately 20 MB of
debug/stub output was unadmitted, and its later per-test fixture stores did not
provide shared canonical physical-volume accounting. Preserve that limitation.
Coordinator checks now use `p03_check.py` with a real canonical 128 MiB temporary
allowance plus 4 MiB Store metadata, held by the wrapper until pytest exits.

Independent review task `2f3b8e33-eff2-4b1c-b363-786cea4c628a` executed as
`claudeAgent/claude-sonnet-5-5`. Ruflo semantic match was 0.43 and model advice
Sonnet 68%; these are advisory. T3 records requested effort high; the child
reported its session appeared low, so actual effort is not independently proven.
The reviewer performed read-only and in-memory checks, with no native/model run.
It reviewed changing source; each finding below is assessed against the resulting
candidate rather than accepting its older line numbers as final evidence.

| Finding | Coordinator disposition |
|---|---|
| Proxy restart forgot terminal UNKNOWN; waiting calls ignored a new freeze | Fixed in source with restart and simultaneous-request regression cases; final check pending. |
| Pending dispatch omitted from usage coverage | Pending and explicit UNKNOWN remain unknown; measured totals cannot become complete. |
| Disk release ignored active evidence writers; Store metadata demand omitted | Proxy stop reports actual handler exit; adapter retains uncertainty until writer exit. Added Store demand and admitted parent spool directory. Native runner exceptions keep the hold uncertain. |
| CRLF/LF hashes collapsed; returned fence fields unchecked | Hashes retain exact bytes; full source tree, packet, owner, generation and execution owner are bound. A successful result requires base texts and edits. |
| Check outputs caused scope failures; reserved-name directories hid changes | Fail closed on undeclared output rather than blanket-ignore arbitrary caches. Only the owned root git metadata is omitted. Bound task.md is included in the before/after manifest; child Python disables bytecode. The frozen source checker writes its temp outside source. |
| Source bridge/API and recovery shapes differ | Open integration dependency. P02 owns existing source_workflow; coordinator owns adapter compatibility and exact invocation recovery after the interface is released. No runtime route claimed. |
| New-file/post-run validation exceptions lost usage | New files remain unsupported by ordinary source edits and are diagnosed. Tree-validation errors produce VIOLATION with retained gateway usage/output references. |
| Known rejection ruined otherwise measured usage | Known zero-effect rejections are counted separately; they do not erase measured totals. Unknown observations remain unknown. |
| DISPATCHED ledger write failure leaked an unsent model lease | Release a positively unsent lease at zero after failed intent persistence; freeze on accounting errors. Regression added. |
| Ancestor repository could widen native tools' scope | Each owned staging copy now has its own observed git project root; removed suffix wildcard edit permissions. Native negative test still required. |
| Batch launcher quoting / placeholder native version | Refuse .cmd/.bat fallback; capture installed executable version and hash. |
| OpenCode -s used a fresh data directory | Fail closed: OpenCode session recovery remains unqualified. Read/edit/check qualification can proceed; Codex recovery is a separate required route. |
| GPU unknown conflated with completed-but-unmeasured | Shared resource-owner API remains with P02 integration. No real upstream dispatch until it is checked. |

First coordinator focused run `p03-check-4ef1c4cf13` had 35 passes and three
failures that exposed a completion-acknowledgement race: the HTTP stream ended
before the durable terminal record was appended. Coordinator moved terminal
persistence before the final HTTP completion. The receipt records unchanged
source during the run and disk hold `dk-5d677799e838` RELEASED. This failed run
is retained. Further exact-candidate results will be appended, not substituted.

`p03-check-0fadacf625/receipt.json`: 46 passed, unchanged source, canonical
reservation `dk-f3794c91c97a` RELEASED. These are fixture checks, including
installed OpenCode against the stub.

`p03-check-5306b900c9/receipt.json`: 47 passed and one native boundary assertion
failed. The actual OpenCode event shows the outside read was denied by its
external_directory rule; no synthetic private bytes were returned. The adapter
misclassified this denial as NO_CHANGE because it recognized only the other
permission-error wording. The coordinator added the observed denial wording.
The exact-source receipt and released hold `dk-e556bf68afe9` are retained.

Pinned full source footprint was measured separately with `git ls-tree`:
2,322 files / 51,447,051 logical bytes at `ce512f7`. This is larger than the
diagnosis-only src/config archive. Staging now uses the measured source-copy
demand, rather than an unrelated half-cache-size limit. The ordinary source
job stays on C:/hive-jobs; the runtime harness will declare a separate owned
`D:/hive-work/harness` destination to avoid overlapping the source job's disk
hold. Its demand is 64 MiB plus twice the measured source bytes, with 8 MiB of
canonical Store metadata charged separately. These are conservative declared
allowances, not native measured peaks or OS quotas. No runtime copy or inference
has happened yet.

`p03-check-050091193b/receipt.json`: six targeted regressions passed with
unchanged source and RELEASED reservation `dk-603073a0b794`. The installed
OpenCode refused both read and edit of a synthetic same-named sibling outside
its own project; the bytes remained unchanged and did not appear in events.
The run also checked measured source-copy sizing, post-run validation failure
with retained usage, and shared settlement completion flags. This remains a
stub upstream, not actual model qualification.

The prepared [runtime contract](p03-runtime.contract.json) is an explicit derived
route amendment, not a replacement for the frozen original. SHA256
`6fced7dfce9b80b8307df0f7d419a6a4c9a7a4343aa6b8a97568f95e03482524`;
original contract SHA256
`190ca50a7813ac9d95bdc1c554060804ad8c03fed3af6eca63c6abba1dc13cc5`.
It preserves defective commit, file/region scope and original immutable checker,
and adds the read/edit/check method and explicit D: harness destination. Legacy
packet limits stay unchanged. New harness requests are bounded by captured
32768 context, 4096 output cap, 180-second per-request timeout and 900-second
native invocation timeout. Preparation used and released the 1 MiB canonical
disk hold `dk-a07541e738ea`. The contract has not been submitted.

## Final fixture capacity and disk accounting

The wider bridgefix-9 run retained three failures: the independently reproduced baseline uncertain-send failure, and two Body fault tests that reached the real disk refusal before their injected fault. Their isolated fixture capacity is now deterministic; production admission and the canonical outer test reservation are unchanged. The final stable-source receipt records their rerun with the bridge/source/CLI checks. That earlier wider run measured 54,186,467 bytes against its 40 MiB temp estimate; this is a documented estimate overrun, not an OS quota claim. The final focused run declared 48 MiB temp plus 8 MiB report/Store overhead, and its measured footprint and released hold are retained in the receipt. No files were deleted to obtain a pass.
