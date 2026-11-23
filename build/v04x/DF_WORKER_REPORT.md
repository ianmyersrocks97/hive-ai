# DF worker report — slice D hardening (D_REVIEW must-fix + should-fix)

Base: build/working-prototype @ ff9141c. Not committed. Zero model inference. Edits: `src/hive/experiment_driver.py`, `src/hive/storage.py` (claim filter, 1 line); tests `tests/test_experiment_driver.py`, `tests/exp_fakes.py`, new `tests/test_experiment_driver_hardening.py`. `orchestrator.py` untouched.

## Per-defect fix and fails-on-old proof
Each new test was run against the old `experiment_driver.py`/`storage.py` (HEAD) and fails there; 15 failures on old, 0 on new.

| # | Fix | Test that fails on old |
|---|---|---|
| 1 HIGH forged receipt | `_verify_evidence` now binds the receipt to the chain: verdict == chain terminal == controller verdict; run-state == verdict; artifact refs rebuilt from chain payloads; frozen_ref == store key == first OBSERVE step; diagnosis/failure_class; source == frozen manifest. For ACCEPT/REJECT it re-runs the frozen verifier on the stored source bytes and requires source hash/blob/bytes, the frozen verifier source hash, and the verdict plus failures to match the stored verification. Malformed artifacts fail closed. Replay returns `EVIDENCE_INVALID` (no verdict, no receipt) when verify fails. | `test_forged_accept_receipt_with_recomputed_body_hash…`, `test_chain_relinked_to_accept_still_fails_because_verifier_is_rerun` (chain digests recomputed too, only the verifier re-run catches it), `test_forged_artifact_refs_and_frozen_ref_are_detected` |
| 2 MED net undercount | `GitTransport.has()`; `_fetch` persists `net_calls+1` before any call that is not already local. The `finally` accounting is removed. | `test_hard_kill_mid_fetch…` (receipt net_calls == call-log == 1), `test_hard_kill_during_transfer_counts_the_retry_honestly` (== 2) |
| 3 MED git env/config | `GitTransport.clean_env()`: PATH/SYSTEMROOT/SYSTEMDRIVE/WINDIR/TEMP/TMP only, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=devnull`, no prompts, no lazy fetch, no ASKPASS. Fetch adds `-c http.sslVerify=true core.hooksPath=devnull credential.helper=`. `init --bare --template=`. Proxy only via `GitTransport(proxy=)` or `HIVE_GIT_PROXY` (ambient HTTPS_PROXY ignored). `run()` strips all ambient `GIT_*` for repo_intel's local git calls and restores them after. | `test_git_subprocess_ignores_hostile_env_and_global_config` (real git `config --list`), `test_git_proxy_only_when_explicitly_configured`, `test_driver_scrubs_ambient_git_env_during_run_and_restores_it` |
| 4 (a) shared queue | `Store.claim(owner)` with no `job_id` skips jobs whose spec has a `kind`; claim by id still works. | `test_shared_claim_never_takes_experiment_jobs` |
| 6 low | NUL anywhere in the blob → `SOURCE_POLICY` | `test_nul_byte_beyond_first_8000…` |
| 7 low | experiment_id must start alphanumeric (`.`/`..` refused) | `test_dot_experiment_ids_are_refused` |
| 10 low | STOP checked before each retry attempt | `test_stop_between_retry_attempts_halts…` |

## Real proof: `build/v04x/D_run2/` (fresh store)
`a5_real_proof.py` / `a5_real_proof.json`, `failpath/` and `pass/` receipts and REPORT.md.
- Failpath: real fetch (1), STOP mid-stage, rerun under STOP with the network blocked, `hive resume`, restart, replay. Result: REJECT, net_calls 1, same receipt on replay, replay 0 network and 0 model, consumption unchanged.
- Pass: one real fetch under a **hostile ambient git env** (TLS off, github.com redirected to evil.example, proxy). The scrubbed env ignored it. ACCEPT, net_calls 1. Replay with the network blocked: 0 network.
- `ooda verify` ok for both. A forged REJECT→ACCEPT copy of the store fails verify (verdict, refs and diagnosis bindings).
- The old committed `build/v04x/D_run/store` still verifies ok under the stricter verify.
- No usage ledger created; model dispatches 0.
- The network block in this proof uses `HIVE_GIT_PROXY`, because ambient proxies are now ignored on purpose.

## Counts
Narrow (driver + hardening): 42 passed (28 → 42). Full suite: see bottom (787 collected = 769 + 15 new + 3 skipped).

## Defects left
- (b) / D_REVIEW 5: still `--filter=blob:limit=N` (fetches all blobs ≤ N in the commit). repo_intel has no fetch-one-blob path, and fetch-by-blob-oid support on remotes is unverified, so it is documented, not fixed. Bounded by the allowlist (`max_blob_bytes`/`max_files`) and the 90 s timeout.
- 8 (allowlist hash not re-checked by verify), 9 (verifier freeze hashes the function, not the module), 11 (repo hygiene): not one-liners or they change frozen_ref semantics. Left.
- Trust ceiling: verify is unkeyed. An attacker who can rewrite the chain, run-state and artifacts, and also `exp:<id>:frozen`, could forge; the verifier re-run plus the frozen verifier hash is the independent check, not a signature.

Est. tokens ≈ 0.45M incl. cache reads (price unknown). Checkpoint appended to `.hive/agent-budget.json`.

## Full suite
Full run: **782 passed, 3 skipped, 2 failed/errored** (47 min). The two (`test_adaptive_integrity::test_substituted_valid_artifact_for_wrong_task_is_rejected`, `…::test_corrupted_saved_evidence_is_not_reused` / `test_campaign::test_full_synthetic_campaign…`) are an artifact of my own mistake: a first background launch survived and two pytest runs shared `D:/tmp/hdf1full`, so one deleted the other's tmp dirs (FileNotFoundError on `.tmp`). Re-run in isolation with a fresh basetemp: both pass (2 passed, 2:53). Net: 784 passed / 3 skipped by test, but I did not do a clean single full re-run (another ~45 min); the conductor should if it wants a single green line.
