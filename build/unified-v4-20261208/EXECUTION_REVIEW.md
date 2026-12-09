# Independent execution-bridge review — 8 December 2026

**Disposition: blocked for bridge integration.** Three P1 boundary failures reproduce on real disposable Store/tool execution: output writes can escape the Store through a parent junction; Pantheon binding checks can be bypassed through legacy dispatch and submit/run interleavings; a missing resume target clears the Store-wide STOP before failing. No source repair was performed.

Reviewer: native T3/Codex gpt-6.1-sol, independent source-first review, no author transcript. No agents or additional providers launched and no model/API/network calls made by the review. Source was already dirty/untracked; HEAD alone does not identify the reviewed working tree.

## Target, ownership and isolation

- Every launched shell/subprocess command used `C:/hive-work/cmp` as cwd. The cwd regression deliberately changes cwd *inside* its test process, then pytest restores it.
- Verified before and after: top level `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
- Reviewer owns/wrote only [tests/test_pantheon_execution_review.py](C:/hive-work/cmp/tests/test_pantheon_execution_review.py) and this report. Fixtures, Stores, ledgers, input files, redirected output and receipt corruption are under pytest's OS temporary directories.
- Canonical Store/service, evaluator data, private memory, models and external networks were not accessed. No commit, clean, deploy, source edits or repair. The existing regression which constructs a Supervisor uses a disposable Store, never the canonical service.
- Tests inherit the repository's development/resource isolation fixture and temporary campaign limits. Own fixtures also block socket connections and the planner/model path; subprocess cases exercise only the admitted deterministic site tools. Pytest cache and bytecode writes were disabled.
- Concurrent packaging edits changed default-resource loading in context_policy, slot_registry and pantheon_contracts, and added resources.py. A separate verifier module appeared but is not wired into this bridge and was not reviewed or invoked. Hashes below distinguish those changes from the unchanged bridge/executor.

## Reproduce and results

Run from the verified top level:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python -m pytest -q -p no:cacheprovider tests/test_pantheon_execution_review.py --tb=short
# Final: 13 failed, 22 passed in 15.37s; exit 1. No xfail or skips.
python -m pytest -q -p no:cacheprovider tests/test_pantheon_runtime.py tests/test_task_control.py tests/test_work_orders.py
# Final: 55 passed in 50.45s; exit 0.
```

Run any attack alone by appending `-k <test-name>` to the first command. Failure counts are test cases, not independent findings: three cases cover binding races/bypasses, three cover invalid slot IDs, and two cover unsupported recipe semantics. Final independent-run receipt base is `C:/Users/ianmy/AppData/Local/Temp/pytest-of-ianmy/pytest-275`; pytest may later rotate it. Durable reproduction is the owned test source. Selected actual receipt identities are transcribed below so findings do not depend on an author's assertions.

## Findings, highest impact first

### F01 — P1: output parent junction escapes the claimed R1 boundary

Source: [work_orders.py:782](C:/hive-work/cmp/src/hive/work_orders.py:782) constructs and creates a lexical Store output path; [site_tools.py:112](C:/hive-work/cmp/src/hive/site_tools.py:112) resolves the artifact parent but checks only input overlap and the final filename, not confinement to the Store. [work_orders.py:91](C:/hive-work/cmp/src/hive/work_orders.py:91) rejects a linked manifest root itself, but not a junction in an ancestor.

Repro: `test_output_parent_redirection_cannot_escape_store`. Submit; create a Windows directory junction `state/output/workorders -> outside-store`, where both locations are disposable; run the bridge. Actual result: `VERIFIED`, three files written under `outside-store/<job>/...`, and a Pantheon result recorded. Job `wo-8b904b5c51d247ce`; immutable result `artifacts/71d7812cb97032029424060c418561439a47b0f3de526699761d30ec44f70deb.json`. Audit invocation `e546f7814ebd45639bd46e4dc5c5c656`.

This requires filesystem access to plant the redirect; a submitted JSON document alone does not plant it. Nevertheless it falsifies the confinement premise used to justify executing Make/R1 with the v4 gate not ready. It is inherited from the legacy path and exposed by the bridge, not a newly implemented R2 capability. Reject ancestor redirection before directory creation/tool dispatch and recheck the resolved destination against the authorized Store boundary.

### F02 — P1: binding enforcement is outside the canonical dispatch boundary

Source: [pantheon_runtime.py:290](C:/hive-work/cmp/src/hive/pantheon_runtime.py:290) creates an ordinary runnable work order before the separate binding transaction; [pantheon_runtime.py:475](C:/hive-work/cmp/src/hive/pantheon_runtime.py:475) checks freshness only in the facade; [pantheon_runtime.py:498](C:/hive-work/cmp/src/hive/pantheon_runtime.py:498) then calls the unfenced legacy entry point. [work_orders.py:659](C:/hive-work/cmp/src/hive/work_orders.py:659) has no Pantheon binding check.

Three independent schedules reproduce:
1. `test_legacy_runner_cannot_execute_a_stale_bound_task`: bind at r1; `W.amend` to r2; `R.run` correctly refuses; `W.run_job` executes both steps and reaches VERIFIED at r2. Job `wo-d6c70939796b4d9c`; audit invocation `751bfb723bbf4baeb01cc8b5adfc84db`; audit observer `artifacts/707ae9821d72ad9833970f8384b337ff5e83f2a11aad000c6c5b82238c049a55.json`.
2. `test_amendment_between_bridge_precheck_and_executor_is_refused`: a deterministic test wrapper inserts the ordinary amendment immediately after the bridge precheck, before calling the real executor. Both steps execute. No production code/gate was replaced.
3. `test_submitted_job_is_not_runnable_until_binding_commits`: insert the real queue read/execution between TC new_task completion and _bind. `W.next_runnable` exposes the job and both steps execute before the contract is bound. Job `wo-1a445e5521e2fc5d`; audit invocation `069b084d2079412ead39232f5775d2cc`.

These are safe, local tool effects, but they execute outside the submitted immutable contract/revision gate. A post-run stale warning and refusal to record the result cannot undo them. Enforcement belongs in the shared executor with revision/lease checks, and new Pantheon submissions need a non-runnable pending state or an atomic handoff. Ordinary legacy jobs must remain runnable.

Historical OBS is not itself VER or acceptance: the passing stale-view test confirms the stale flag/problems remain explicit and _record_result refuses a stale result. It does not count historical OBS as an additional authority bypass.

### F03 — P1: failed resume removes the global STOP

Source: [pantheon_runtime.py:541](C:/hive-work/cmp/src/hive/pantheon_runtime.py:541), especially the unlink at [line 552](C:/hive-work/cmp/src/hive/pantheon_runtime.py:552). There is no target existence/binding check before clear_stop.

Repro: `test_invalid_resume_target_must_not_clear_global_stop`: submit an ordinary queued bound job; write STOP; call `R.resume(root, "wo-nonexistent", clear_stop=True)`. It raises KeyError during the later status read, but STOP is already deleted. A typo/failing request can therefore release other runnable work from the Store-wide stop. Validate the target and any revision/control conditions before changing STOP. The matched-pause/wrong-pause test separately confirms a wrong named pause currently preserves STOP.

### F04 — P2: accepted recipe semantics do not describe executed data flow/combine

Source: [pantheon_runtime.py:178](C:/hive-work/cmp/src/hive/pantheon_runtime.py:178) checks node-to-step identity, but only edge order, not admitted port schemas/data flow or implemented combine rules. [work_orders.py:784](C:/hive-work/cmp/src/hive/work_orders.py:784) supplies the original input directory to every tool. [pantheon_runtime.py:514](C:/hive-work/cmp/src/hive/pantheon_runtime.py:514) copies the declared combine into the immutable result.

- `test_wrong_typed_data_edge_is_not_silently_ignored`: create a structurally well-typed audit-report -> preview-input edge by declaring preview's site port as an audit report. Support says executable; execution succeeds by passing the original site directory instead. Actual job `wo-61e5e2872496d6fe`; result `artifacts/9cccdfde3fb3ac8542a671e5899805ca6081ecf49a1346216d5d15d9bed9efff.json`; preview invocation `09f42a4528d441dc86cd99bea831f3b3`. Its persisted packet contains the original `.../public` path.
- `test_unimplemented_combine_is_refused_instead_of_reported_as_executed`: change combine to `judge` on the zero-model recipe. Both tools run sequentially; result `artifacts/3f791dd546005ba1428a05e1602cc6f0cf683b2ef33027e11e15992627fd4208.json` records `combine: judge` for job `wo-cbf7712d40a94095`.

No judge/model was actually called. This is unsupported semantics silently admitted and misrecorded, not proof of a model capability. The bounded bridge can refuse unsupported edges/schemas/combine values rather than implement broader composition.

### F05 — P2: OBS evidence does not resolve/verify its actual observer artifact

Source: [pantheon_runtime.py:362](C:/hive-work/cmp/src/hive/pantheon_runtime.py:362) trusts the inline winning observation; [pantheon_runtime.py:381](C:/hive-work/cmp/src/hive/pantheon_runtime.py:381) synthesizes an authority receipt from the observation_ref string without reading that artifact or authenticating its linkage. The Store already provides digest checking at [storage.py:97](C:/hive-work/cmp/src/hive/storage.py:97).

Repro: `test_corrupt_observer_receipt_cannot_continue_issuing_obs`: complete the real tools; corrupt only the first step's observer artifact bytes to `ok:false`; inspect. Both first-step OBS claims remain issued without a problem. Job `wo-6101c40ae722a80a`; expected receipt SHA `62b64a3813f5573f9f25bba0cfa35ca7a33d0779650c12d224ee04332ba4a10b`, actual corrupted SHA `c462325010b5c4d8022b37d895657ca99a0ab3cd6795c20333eba1e006d4bcdf`.

The output bytes remain genuine and no VER is granted; the defect is an unresolved/corrupt evidence reference being presented as an exact validated receipt. Resolve and authenticate the native receipt before emitting OBS, and withhold affected observations on corruption.

### F06 — P2: namespace-qualified invalid slot identities pass the bridge

Source: [pantheon_contracts.py:172](C:/hive-work/cmp/src/hive/pantheon_contracts.py:172) checks slot/domain prefixes without consulting the versioned registry. The bridge never performs that task-side registry validation. Recipe.binding admission, when supplied, does use the registry; leaving it absent bypasses task-side range/kind validation.

Repro: the three cases of `test_namespaced_slot_collisions_are_rejected_before_submission` first prove the existing registry rejects the reference, then submit a task with `domain=slot:domain:S05`, `slot=slot:position:D03`, or `domain=slot:domain:D99`. All three are bound successfully. This fails the T51 planted-collision/range requirement; it does not demonstrate a permission escalation. Bare S05/D03 references are safely refused in separate passing tests.

### F07 — P2: explicit revision skips bound-target validation for halt

Source: [pantheon_runtime.py:533](C:/hive-work/cmp/src/hive/pantheon_runtime.py:533). The only bound-job validation is inside rev(), which is skipped when expected_revision is supplied.

Repro: `test_explicit_revision_must_not_let_pantheon_halt_unbound_legacy_job`: create an unbound legacy work order, call `R.halt(..., expected_revision=1)`; its held_pause becomes `legacy-halt`. Omitting expected_revision correctly refuses the same unbound target in the author suite. This changes an unrelated legacy job through a bridge API documented to require a bound job.

### F08 — P3: read APIs create WAL/SHM sidecars, despite the no-write claim

Source: [selection_pipeline.py:537](C:/hive-work/cmp/src/hive/selection_pipeline.py:537) says it never creates WAL; its connection uses SQLite mode=ro. Existing Stores use WAL at [storage.py:82](C:/hive-work/cmp/src/hive/storage.py:82).

Repro: `test_query_paths_are_sqlite_query_only_and_leave_all_bytes_unchanged`: finish a disposable job, hash every file, call only inspect/list/status, hash again. Two new files appear: `hive.sqlite3-wal` (empty SHA `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`) and `hive.sqlite3-shm`. Existing DB/artifact contents are unchanged. The final probe injects no write statements. A separate passing test proves SQL writes are refused; PRAGMA query_only=0 on a mode=ro connection is **not** evidence of a writable DB. This is a physical read-only/documentation guarantee gap, not a job-state mutation or authority bypass.

## Supported scope and reported limitations

- Actual supported journey: two deterministic local tools, site.audit/site.preview, R1 output generation, zero model calls, exact output-byte rehash, OBS only. Restart/checkpoint and held pause/STOP persistence pass; ordinary replay, changed-input refusal, immutable recipe binding, live-lease/reentrant protection and repeated execution do not double the effects in tested schedules.
- Tool-code drift is **safely refused**, contrary to the earlier reported warning-only limitation. The test changes the identity returned by W.builtin_identity without editing source; the real work_orders descriptor gate blocks before any invocation. Qualification fingerprint_current becomes false. Source enforcement is at work_orders._tools_now (line 241), dispatch line 792 and the native-effect recheck line 878. No claim is made that every transitive runtime/environment change was tested.
- The cwd limitation initially reproduced as BLOCKED with `PolicyError: policy file not found: configs\\agent_context_policy.yaml`. After the authorized concurrent default-resource changes, the same retained cwd test passes. It was a safe refusal, never a policy bypass.
- Effects still report gate.ready=false because there is no wired S08 policy receipt. The bridge knowingly executes the legacy Make/R1 path. This is an explicit partial v4 policy integration, not by itself evidence of external/spend/R2/R3 authorization. F01 demonstrates the confinement weakness that prevents accepting that legacy boundary as sufficient.
- RCP01 and RCP02 can label the same effective graph and produce the same recipe ID. pantheon_contracts intentionally excludes the experiment-template label from that hash. This alone is not a bypass. It does not establish a broader classical retrieval capability beyond the tools actually exercised.
- No S05 VER/REF issuance is wired. A separate verifier module appearing on disk does not expand this bridge's scope. Qualified status is UNKNOWN; mechanical required-output presence is not a verifier verdict. Models, SOLO/PANEL/CHORUS/RELAY, R2/R3, grants and broad learning are deliberately unsupported and were not reported as bugs.
- Editions expose identical slot authority and seven controls; Butler rejects an advanced interface level. No submitted edition field can grant authority. This is bounded admission/projection evidence, not proof of a deployed edition-entitlement runtime. Locked/split authority admission refuses learned recipes and forbids the split advisory member's VER/verdict/grant/state_change emissions.
- Read AGENTS.md, minimal README/brief, the supplied spec sections 3/5/6, T51/T52 definitions and all T34/T41/T42/T45 references. The supplied consolidated file *references* T34/T41/T42/T45 but does not include their original V3 pass-condition rows; no missing definitions were invented. The review exercises zero-model execution, halt/restart, fingerprints, identity/attribution and composition locks as supported by the supplied sections. It does not claim full T34–T52 conformance.

## Source hashes and attribution

SHA-256 before substantive testing vs post-review snapshot. Initial manifest: 147 Python/config/existing-test files; later manifest: 149. Across those manifests, only the three declared packaging-owned modules changed and resources.py plus pantheon_verification.py appeared. All other initially hashed files were unchanged, including bridge, CLI, canonical executor, controls and existing tests. Neither new module was added by this reviewer. pyproject packaging work is outside this hash manifest and was not edited here.

| File | Pre-review SHA-256 | Post-review SHA-256 |
|---|---|---|
| `src/hive/pantheon_runtime.py` | `0c2bf86dd3de73b685e68ba01f266f1392504880a670edf1f48b68f0f305d14e` | `0c2bf86dd3de73b685e68ba01f266f1392504880a670edf1f48b68f0f305d14e` |
| `src/hive/pantheon_cli.py` | `76ab0f00270f7204ab3f99162d350faf86cd8ea6d4d08c76bd57cef7112d8e3b` | `76ab0f00270f7204ab3f99162d350faf86cd8ea6d4d08c76bd57cef7112d8e3b` |
| `src/hive/work_orders.py` | `756063676b405441ceeb3499e664da01030492f31e3204991ea74f6e4f7217b5` | `756063676b405441ceeb3499e664da01030492f31e3204991ea74f6e4f7217b5` |
| `src/hive/task_control.py` | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` |
| `src/hive/site_tools.py` | `80f2cc3bc2402882253c092a56bfb28e1979577744ba8587e853c85cef51ec92` | `80f2cc3bc2402882253c092a56bfb28e1979577744ba8587e853c85cef51ec92` |
| `src/hive/storage.py` | `011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92` | `011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92` |
| `src/hive/selection_pipeline.py` | `b66e5ea23df17851480da225fd64387921f74ff00a2a8d4eb42911c32b6e47f0` | `b66e5ea23df17851480da225fd64387921f74ff00a2a8d4eb42911c32b6e47f0` |
| `src/hive/context_policy.py` | `ea48429cd5a92a67722d52ec4b1943d4bda6242cf85018e77d21d8c0983af765` | `fe8e7bb038652ada682272e5bbb554fd52658742740d3eb7ea234cf6b801a613` |
| `src/hive/pantheon_contracts.py` | `07e6620e824c410e0d5bc16528e07a2de57e7941743119f85cd27a34c0ca733e` | `5bc6e0f4ab16138ddf82ad8d4317514714d29ca73fcde22d7573bdd4accff45e` |
| `src/hive/slot_registry.py` | `13daa6d4a07e2dfba20682d2567bead082cdea4d59b1d8dfd3c9e94f24b65d9b` | `b540727bd8c4121f0f478ac4d814957c2fb15e3e9941e312ff2f76db17ec86fe` |
| `src/hive/resources.py` | `absent` | `7481948718a35946153b5c3287451c12a5773e35364d82bed87d863d14da5c02` |
| `src/hive/pantheon_verification.py` | `absent` | `b91dcb8f876f1b06d4935b9e89b5d15914fc2fa1fc17701578e00f14f02b91b0` |
| `tests/test_pantheon_runtime.py` | `0d59428b9fc9134b0872227244b902ac87405f9e909deef20c248d7377dbf93f` | `0d59428b9fc9134b0872227244b902ac87405f9e909deef20c248d7377dbf93f` |
| `tests/test_task_control.py` | `b88554479c42d9c07be97570700139ccebfbe46a6ede671919cd6548730b58b8` | `b88554479c42d9c07be97570700139ccebfbe46a6ede671919cd6548730b58b8` |
| `tests/test_work_orders.py` | `31a5724989e8568552be5af591a701ab92d81d2df1fc554935138f5e6caf9e88` | `31a5724989e8568552be5af591a701ab92d81d2df1fc554935138f5e6caf9e88` |

The source manifests were obtained by hashing src/hive/**/*.py, the shipped Pantheon example JSONs, agent_context_policy.yaml and the three existing focused test modules. No canonical production Store was opened to obtain hashes or verify isolation. Production non-interference is supported by explicit temporary Store paths, inspected test isolation, command history and unchanged reviewed source; this report does not claim an audit of unrelated concurrent production processes.

## Integration handoff

Keep the 13 failing attack cases visible. Address F01–F03 before claiming enforced execution boundaries; handle semantic/evidence/identity/control findings in explicitly owned integration work. Re-run the independent attacks plus the same 55 focused regressions after changes. No repairs, commits or publication were performed by this reviewer.

