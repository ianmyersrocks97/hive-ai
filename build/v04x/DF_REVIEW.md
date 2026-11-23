# DF_REVIEW: independent re-review of commit accdcdb (D_REVIEW fixes, slice D / A5)

Reviewer: independent (did not author). Scope:
- `accdcdb`, covering the `experiment_driver.py` verify, net accounting and git env changes, plus the `storage.py` claim filter.
- `99674a2` and `bee8da6` (orchestrator at-most-once), only as they affect A5.

Evidence: `build/v04x/DF_WORKER_REPORT.md` and `build/v04x/D_run2/`.

Constraints I kept:
- Read-only on the repo; this file is the only write.
- Every tamper and replay ran on copies under `D:/tmp/rvdf-*`.
- Zero model inference, no subagents.
- One fresh real fetch, into `D:/tmp/rvdf-store`.

## Commands run
| Command / probe | Result |
|---|---|
| `python -m pytest -q -p no:cacheprovider --basetemp=D:/tmp/rvdf tests/test_experiment_driver.py tests/test_experiment_driver_hardening.py tests/test_ooda*.py tests/test_dispatch_at_most_once.py` | **62 passed** (96.7 s) |
| Forgery level "receipt" (`D:/tmp/rvdf-scripts/forge.py`, store copy `D:/tmp/rvdf-forge-receipt`). Failpath REJECT→ACCEPT in the receipt; `receipt_body_sha256` recomputed. | `ooda verify` → **ok:false**: `verdict_matches_chain`, `artifact_refs_match_chain`, `diagnosis_matches_chain` false. Replay `ooda run` → **EVIDENCE_INVALID**, 0 network. |
| Forgery level "chain" (`D:/tmp/rvdf-forge-chain`). OODA step 6 changed to `VERIFY→ACCEPT` and the diagnosis_ref dropped. **All OODA digests recomputed.** `ooda_experiments.verdict=ACCEPT`. Run-state `final` set to ACCEPTED with the run_events digest chain recomputed. Receipt rebuilt from the forged chain (artifacts, tail digest, run_state) with the body hash recomputed. | `ooda verify` → **ok:false**: only `verifier_rerun_matches` fails, because the frozen verifier re-run on the stored bytes still finds `Bahamas (The)`. Replay → **EVIDENCE_INVALID**, 0 network. |
| Forgery level "frozen", the strongest store writer (`D:/tmp/rvdf-forge-frozen`). Same as "chain", plus a new frozen artifact whose `checks.forbid_pattern='(?!x)x'`. Re-pointed `exp:<id>:frozen` and the first OBSERVE `frozen_ref`, and stored a re-run "pass" verification. | `ooda verify` → **ok:true** (see defect 1). Replay with the real manifest → `ExperimentError: frozen inputs/checks changed`, which fails closed. |
| Hard kill, the previous reviewer's probe `D:/tmp/rvd-killtest/test_k.py` (`os._exit` after the objects land, then restart) | `REAL_FETCHES 1  RECEIPT_NET_CALLS 1  ATTEMPTS 2  VERIFY True`. It was `0` on 1c23b74. The new worker test covers kill-during-transfer (2 real = 2 counted). |
| Hostile env probe (`D:/tmp/rvdf-scripts/envprobe.py`, run against real git 2.55, no network). Sets `GIT_CONFIG_GLOBAL` to a hostile file (insteadOf → evil.example, sslVerify=false, proxy, include of `http."https://github.com/".sslVerify=false`), `GIT_CONFIG_SYSTEM`, `GIT_CONFIG_COUNT/KEY/VALUE`, `GIT_CONFIG_PARAMETERS`, `GIT_SSL_NO_VERIFY`, `GIT_SSL_CAINFO`, `SSL_CERT_FILE`, `CURL_CA_BUNDLE`, `HTTPS_PROXY`/`ALL_PROXY`, `GIT_PROXY_COMMAND`, `GIT_SSH_COMMAND`, `GIT_ASKPASS`, `GIT_EXEC_PATH`, `GIT_DIR` and `HOME`/`XDG_CONFIG_HOME` | Transport `_git` env = PATH/SYSTEM*/WINDIR/TEMP/TMP plus 4 hermetic GIT_ vars. `config --get-urlmatch http.sslVerify https://github.com/datasets/country-list` → `true`; the http.proxy urlmatch is empty; `url.*` is empty. `--show-origin` shows only the repo config and command line. The repo_intel side (the driver's `os.environ` scrub) shows only the repo config. Leftovers are `HTTPS_PROXY`/`SSL_CERT_FILE`/`HOME`, which are harmless there: no network, `GIT_NO_LAZY_FETCH=1`. |
| **Fresh real run** under the same hostile ambient env: `python -m hive --store D:/tmp/rvdf-store ooda run --manifest experiments/v04x/country-list-pass.json` | **ACCEPT**, net_calls 1, attempts 1, model 0, consumption unchanged. observation_ref and verification_ref are **byte-identical** to `D_run2/pass/receipt.json`. Replay with `HIVE_GIT_PROXY` pointed at a dead port: ACCEPT, evidence ok. |
| D_run2 store copy (`D:/tmp/rvdf-replay`): `ooda verify` both experiments, replay under STOP, then replay after clearing STOP | verify ok:true for both. Every replay returns the same receipt_ref, 0 new artifacts, consumption unchanged. No `usage-ledger.jsonl`. |
| Instrumented replay: `GitTransport` subclass whose `has`/`fetch` raise on any call, run on the D_run2 copy for both manifests | REJECT / ACCEPT with **0 transport touches**. Network-free replay is measured, not just asserted. |
| Old `build/v04x/D_run/store` copy: `ooda verify` both | ok:true (the stricter verify is backward-compatible). |
| Claim filter: audited every `enqueue`/`enqueue_once` site in `src/` (adaptive, cli, code_mission, integration, lab, orchestrator retry, pressure, structured_data, video_mission) | No normal spec has a top-level `kind`. Only `experiment_driver.py:290` sets `kind`, and the driver claims only by id (`:300`, `:642`). `orchestrator.py:440` is the only other `claim` caller. |

## Checklist verdicts
1. **Forged REJECT→ACCEPT, with or without recomputed OODA and run-state digests: PASS.** Both fail `ooda verify` and replay, as shown above. The verifier re-run is what catches the chain-rewrite case. Residual: a store writer who also rewrites the *frozen checks* passes `ooda verify`, though not replay (defect 1).
2. **net_calls equals real fetches after a hard kill: PASS.** The pre-call durable increment is at `experiment_driver.py:455-457`. Kill after landing: 1 = 1. Kill in flight: 2 = 2. The remaining error is only an over-count, when the kill lands between the increment and the git spawn. That is an honest upper bound.
3. **Hostile ambient git env/config: PASS.** It cannot disable TLS or redirect off the allowlist, on the transport or on repo_intel's local calls. A real fetch under the hostile env succeeded with identical artifacts. Residual: a store writer can still use the repo-local config (defect 2).
4. **Store.claim kind filter: PASS.** It strands no normal job, and the worker loop cannot claim experiment jobs. Recovered or resumed experiment jobs stay QUEUED until `hive ooda run`. Side effect on queue-drain guards: defect 3.
5. **STOP/restart/replay on D_run2: PASS.** Zero duplicate fetches and zero model calls, measured with the trap transport. Same receipt, consumption unchanged, verify ok.

At-most-once commits: `99674a2` adds `effect_digests` to `RunStates.resume`, which is additive, and the driver's verify reads only `state`. `bee8da6` moves `effect_begin` inside the GPU lock. Both act only on `:model_dispatch` effects of Executor jobs. Experiment effects are `fetch:*`, and experiment jobs are no longer claimable by the Executor. Non-`local_` routes in `experiment_runner.execute` are tool or fixture only, so they make no model call. **They have no adverse effect on A5.**

## A5: **PASS**
STOP → rerun under STOP → `hive resume` → restart → replay never repeats the network fetch or makes a model call. I checked this with real fetches, a hard kill and an instrumented replay. Consumption is unchanged. The evidence is hash-linked and bound to the chain: the receipt verdict, refs, frozen_ref, diagnosis and run state are re-derived, and the frozen verifier is re-run on the stored bytes. The two must-fix D_REVIEW defects (1, 2) and the env defect (3) are fixed and independently reproduced as fixed. The remaining items below are not A5 blockers. Defect 1 is a trust-ceiling hardening that should land before evidence is relied on without the manifest.

## Remaining defects
1. **MEDIUM: `ooda verify` has no anchor outside the store.** `experiment_driver.py:657-720` (`_verify_evidence`/`_bind_to_chain`), `cli.py:95-96`.
   - **Counterexample** (`D:/tmp/rvdf-forge-frozen`):
     - Rewrite the frozen artifact so `checks.forbid_pattern='(?!x)x'`, and point `exp:<id>:frozen` and the OBSERVE `frozen_ref` at it.
     - Store the re-run "pass" verification, flip the chain to ACCEPT and recompute the OODA and run_events digests.
     - Rebuild the receipt.
   - **Result:** `hive ooda verify` → **ok:true** with every check true. Only replay with the real manifest refuses, at `:283-284`.
   - The worker report states this ceiling. Combined with old D_REVIEW #8 (the `--allowlist` override is never re-checked), a standalone `ooda verify` proves internal consistency, not "this was the registered experiment".
   - **Minimal fix:** give `ooda verify` an optional `--manifest` (and the canonical allowlist). Require `validate_manifest(file) == frozen["manifest"]` and `frozen["allowlist_sha256"] == _sha(load_allowlist(DEFAULT_ALLOWLIST))`, and report `anchored: false` when no manifest is given. Optionally also compare against the git-committed `receipt.json`.
2. **LOW (store-writer only): repo-local git config is trusted.** `experiment_driver.py:84-118`: an existing `<store>/experiments/<id>/repo/config` is reused unchecked.
   - **Counterexample (real git):** `git config http.https://github.com/.sslVerify false` in the repo config gives `--get-urlmatch http.sslVerify` → **false** despite `-c http.sslVerify=true`, because the URL-specific key beats the generic one. Likewise, `url.https://evil.example/.insteadOf https://github.com/` is applied.
   - Content integrity still holds, because the commit pin and frozen sha256 are checked. TLS and the endpoint allowlist do not.
   - **Minimal fix:** before a network fetch, run `git config --local --name-only --list` and fail closed unless every key is in {`core.*`, `remote.<url>.promisor`, `remote.<url>.partialclonefilter`}. Alternatively, wipe and re-init the repo whenever `has()` is false.
3. **LOW: QUEUED experiment jobs block the queue-drain guards that the worker can no longer drain.** `lab.py:99-100` and `adaptive.py:312-313` refuse to start while any job is QUEUED/RUNNING.
   - **Counterexample:** STOP mid-experiment → `hive resume` (`cli.py:262-264` re-queues the experiment job) → `hive lab …` raises "Drain existing queue". The loop reports "no eligible work", and the only drain is `hive ooda run --manifest …`.
   - **Minimal fix:** apply the same `spec.get("kind") is None` filter in those two guards, or name the experiment job in the error.
4. **NIT: the replay's `network_calls_this_invocation`/`model_dispatches_this_invocation` are literals** (`experiment_driver.py:645,650`), not measurements. They are true today, as the trap transport shows, but they are asserted rather than observed. **Fix:** report the `self.transport.calls` delta. If `HIVE_GIT_PROXY` was set, record `proxy: true` in the observation artifact. Today it is an un-recorded ambient knob, though TLS is still verified through CONNECT.
5. **Carried open from D_REVIEW, and acknowledged by the worker:**
   - #5 (LOW-MED): `--filter=blob:limit=N` fetches every blob of N bytes or less, not only the needed blob.
   - #8 (LOW, compounds defect 1 above): the allowlist hash is not checked by verify.
   - #9 (LOW): the verifier freeze hashes only the function source. Hash `experiment_verify.py` bytes before slice E.
   - #11 (NIT): `D_run2` again commits bare repos, packs and the sqlite file. `worker.lock` is no longer committed.
