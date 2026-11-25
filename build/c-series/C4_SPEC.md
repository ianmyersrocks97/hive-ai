# C4 worker spec — generalized capability admission, signed authority, restart reuse, rollback

Repo D:/Repos/hive-ai, branch build/working-prototype @ 0e2770c (C1–C3 committed). Do NOT commit. LF endings.
Forbidden: evaluator/m1, evaluator/m2, evaluator/c3/* (read-only now: pinned), build/m2, configs/m2_*,
configs/operator_policy.json, build/c-series/c3-run (copy it, never modify it), the M2 registry semantics in
operator_runtime (convert/merge chains stay as they are).
Read only: src/hive/goal_runner.py, src/hive/discovery.py (record shape, receipt_problems, evaluator_pin),
evaluator/c3/harness.py + oracle.py + evaluate.py (interfaces only), src/hive/operator_runtime.py (_event/history/
_txn/independent_verify/run_task/_finish/_write patterns), src/hive/adapters/isolation.py (PINNED_IMAGE),
build/c-series/c3-run/store/... experiment d-563f4dc928c28acb7944 (record + cand-e5765a1c....py + receipts).

## Gate C4 (build prompt): a genuinely new accepted capability enters the ordinary registry, survives restart, runs on
different unused inputs without regenerating; corrupt evidence and unauthorized promotions are rejected; working-
version rollback is demonstrated (explicit test fixture allowed).

### 1. Admission authority (separate from runtime writer and from the candidate)
scripts/hive_admission.py (stdlib + OpenSSH `ssh-keygen -Y sign/verify`, verified working on this PC; resolve the
binary with shutil.which and record its path+version in the statement; no new pip deps):
- `init [--key-dir DIR]`: create an ed25519 key OUTSIDE the repo and store (default %USERPROFILE%/.hive-admission/
  admission_ed25519; refuse if DIR is inside the repo); write the PUBLIC key line to configs/admission_signers
  (allowed_signers format, principal `hive-admission`). Runtime reads only configs/admission_signers.
- `admit --store S --exp EXP_ID [--key PATH]`: read the experiment record + files READ-ONLY; independently re-check:
  state CANDIDATE_PASSED, frozen_sha recomputes, receipt sha recomputes and matches the record, candidate body sha
  matches, evaluator pin == current evaluator_pin(), verdict PASS and pass_count == n, scripted baseline receipt
  valid; then RE-RUN evaluator/c3/evaluate.py itself (separate python -I process; 1 container run) and require
  PASS with the same per-case hashes. Build the statement (schema hive-capability-admission-v1): cap_id
  "inventory-diff", version (prev+1), in/out types, arity [2,2], ordered, impl_sha256, body (text), harness sha,
  env {image reference+digest from PINNED_IMAGE, backend container, network none}, permissions {imports:["json"],
  network:false, files:false}, limits {timeout_s, max_out}, verifier {path evaluator/c3/oracle.py, pin}, evaluation
  {exp_id, frozen_sha, receipt_sha256, pass_count, n, admission_rerun receipt sha}, lineage {prev_version
  statement sha or null, gap key, proposer model id}, authority {signer principal, ssh-keygen path/version},
  admitted_at. Sign the canonical JSON bytes with `ssh-keygen -Y sign -n hive-admission`; write statement +
  signature as ONE registry event (see 2) in a single transaction. Any check failure -> append a `rejected` event
  (unsigned, reason) and exit non-zero.
- `revoke --store S --cap inventory-diff --version N --reason R` (signed too).
Document in docs/ADMISSION_AUTHORITY.md (short): what the key protects (candidate code, model output and the
ordinary runtime writer cannot mint admissions; runtime verifies with the public key only) and what it does not
(anyone running as the same Windows user can read the private key file; an administrator controls everything).

### 2. Generalized registry (new chain, beside the M2 chains)
In a new small module src/hive/capability_registry.py: chain key `operator/capreg/<cap_id>` using the same
append-only hash-linked event pattern as operator_runtime._event. Event types: admit, rejected, revoke, rollback,
supersede (admit of v(n+1) supersedes v(n) implicitly; record it). `resolve_discovered(store, cap_id)`:
current = latest admit/rollback target that is not revoked; on EVERY use verify: signature via `ssh-keygen -Y
verify -f configs/admission_signers -I hive-admission -n hive-admission`, statement canonical bytes, impl_sha256
recomputes from body, harness sha + verifier pin match current files, env digest == PINNED_IMAGE digest, event
chain links intact. Any failure -> refused (reason), never executed. `rollback(store, cap_id)` -> previous admitted
non-revoked version if one exists, else state UNAVAILABLE with a clear reason (rollback events are signed by the
authority script: add `rollback` subcommand). Partial write: admission must be all-or-nothing (statement artifact +
event in one _txn); a crash before the event leaves no eligible version.

### 3. Planner + execution (goal_runner)
eligible_caps also lists admitted discovered capabilities (types from the verified statement; kind "discovered").
The inventory_diff plan becomes [convert(input:0), convert(input:1), inventory-diff(step:s1, step:s2)] with no
gap and no discovery. Execute the discovered step: body wrapped by evaluator/c3/harness.py-compatible single-env
wrapper, run via experiment_compare.run_isolated(..., backend="container", operator_class="generated"), then
independent output verification with evaluator/c3/oracle.py in a separate `python -I` process (mirror
operator_runtime.independent_verify); only PASS -> VERIFIED and export diff.json + report.json under
output/goal/<goal_id>/. Count container_runs in operator counters; model_calls/proposal_calls must stay 0.
Step record mode `retained_capability_execution` (new inputs) vs `saved_result_replay` (same inputs: reuse the
existing replay rule pattern; label it). Console/API goals table shows cap version + verifier verdict.

### 4. Tests: tests/test_capability_admission.py (temp key via init into tmp dir; real ssh-keygen; container
monkeypatched except ONE real-docker end-to-end test marked like the existing docker tests)
valid admission -> eligible; restart (reopen store) -> still eligible and verified; tampered body / statement /
signature / wrong key / signers file changed / receipt sha mismatch / evaluator pin changed / env digest changed
-> refused, no execution; unauthorized admission (event written without the authority, unsigned) -> refused;
rejected event never eligible; interrupted promotion (exception injected between artifact write and event) -> no
eligible version, recovery consistent; revoke -> plan has no diff step (goal UNRESOLVED, no discovery when not
allowed); two accepted versions v1, v2 (explicit fixture: v2 = scripted baseline body admitted with the test key)
-> rollback returns v1 and executes it; rollback with one version -> UNAVAILABLE, clear reason.

### 5. Real exit evidence: scripts/c4_demo.py -> build/c-series/c4-run/summary.json
Copy build/c-series/c3-run/store to build/c-series/c4-run/store. `init` a real authority key (default location),
`admit` d-563f4dc928c28acb7944 (record the admission re-run receipt). Then in a NEW process (restart): make two
FRESH snapshots from a DIFFERENT read-only copy of a real folder never used before (not D:/MOM Rig/assets; e.g.
a small subtree of D:/MOM Rig/mom-station or D:/production; AFTER = copy with a few files added/removed/resized;
delete the bulk copies after snapshotting, keep the CSVs), submit the inventory_diff goal WITHOUT allow_discovery
through the console API (real server) and the CLI; expect plan [convert, convert, inventory-diff], VERIFIED,
diff.json downloadable with matching sha256, the diff matches the known edits, model_calls 0, proposal_calls 0,
no new experiment opened. Then: same goal again -> replay labelled; revoke -> goal UNRESOLVED without execution;
corrupt a COPY of the store's statement -> refused. Report pass/fail per check.

## Report back (<= 400 words): files changed, test commands + counts, summary path + per-check result, statement
sha + signer fingerprint, anything not done. pytest with --basetemp D:/tmp/c4 -p no:cacheprovider; do not run the
full suite.
