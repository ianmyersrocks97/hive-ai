# D worker report — slice D: durable OODA experiment driver (uncommitted; conductor commits)

Branch `build/working-prototype`, base HEAD `bc0450c`. **Zero model inference** (no adapter/ledger touched; `usage-ledger.jsonl` never created).

## Files
- NEW `src/hive/experiment_driver.py` — `ExperimentDriver`, `GitTransport` (the only network code), manifest/allowlist validation, deterministic tool `csv_profile_v1`, diagnosis.
- NEW `src/hive/experiment_verify.py` — independent verifier (raw bytes + frozen checks only; shares no code with the extractor).
- NEW `configs/experiment_sources.allowlist.json` (exact URL + 2 exact commits + 1 exact path), `experiments/v04x/country-list-{pass,failpath}.json`.
- EDIT `src/hive/cli.py` — `hive ooda run|verify`. EDIT `src/hive/ooda.py` — 4 lines: OBSERVE/ORIENT/DECIDE/ACT may end INCONCLUSIVE (observational failure before a verifier can run; `test_ooda` 17/17 still green). Reviewer files (`dispatch_gate`, `usage_ledger`, `model_route`) **not touched**.
- NEW tests `tests/test_experiment_driver.py` (28), `tests/exp_fakes.py`. `.hive/agent-budget.json`: one checkpoint appended.

## Chain (all on existing kernel; no new scheduler/DB)
register (OODA row + frozen manifest/allowlist/verifier-source hashes, `Store.enqueue_once`, RunStates ADMITTED) → `store.claim` → `ContextPolicy.preflight` (STOP/eligibility/context/budget; block = no OODA step, retryable) → OBSERVE (`effect_begin`, bounded retries with attempts persisted *before* each call, `GitTransport` → `repo_intel.RepoTreeIndex/SelectiveFetcher`, blob-sha + sha256 + bytes vs frozen, UTF-8, instruction scan, `effect_receipt`) → ORIENT → DECIDE (`DecisionGateway` TOOL_SELECT + PERMISSION_CHECK typed records) → ACT (approved pure tool) → VERIFY (independent verifier) → ACCEPT/REJECT/INCONCLUSIVE → CHECKPOINT → hash-linked receipt + `REPORT.md`. Job ends `BLOCKED` (accept, experimental — same convention as Executor, never PROMOTED) / `REJECTED` / `BLOCKED` (inconclusive); STOP → `RETRY_READY`.
Guards: https-only, no redirects/credentials/lazy fetch, `--git-dir` + `GIT_CEILING_DIRECTORIES`, full-SHA allowlisted revisions only, `blob:limit` fetch, max bytes/files, binary/NUL, traversal, oversize, source-instruction patterns; fetched text never executed or put in a prompt/gate/path.

## Real run (A4) — source `github.com/datasets/country-list`, `data.csv` @ `0c1a9b92…` (4048 B, ODC-PDDL; license caveat disclosed in allowlist)
```
python -m hive --store build/v04x/D_run/store ooda run --manifest experiments/v04x/country-list-pass.json --report-dir build/v04x/D_run/pass
```
→ **ACCEPT**, 1 network call, 0 model dispatches. Receipt `build/v04x/D_run/pass/receipt.json` (+`REPORT.md`, `pass.stdout.json`). Second real source `02b3e31c…` (earlier real commit of the same file, **not seeded**): **REJECT** `VERIFICATION_FAILED` ("Bahamas (The)" violates the frozen style check), diagnosis + `PROPOSED_QUARANTINED_NOT_APPLIED` repair preview (lowercase → would pass; not applied, not compared, not promoted — slice E): `build/v04x/D_run/failpath/`.

## A4: PASS (engineering demonstration of the driver). A5: PASS — `build/v04x/D_run/a5_real_proof.json`
Real fetch → STOP raised in-flight (`STOPPED` at ORIENT, net_calls 1) → rerun under STOP: STOPPED, no fetch → `hive resume` → restart with **HTTPS_PROXY→dead port** (control: `git ls-remote` fails): completes REJECT, net_calls still 1, attempts 1, `effects_unknown []`, consumption unchanged, 0 model dispatches → replay: same receipt ref, 0 network, 0 model; `hive ooda verify` true for both experiments (receipt body hash, artifact hashes, OODA chain, tail digest, run-state chain). Tests count calls with a fake transport: replay 0, STOP-then-resume 0 extra, hard `os._exit` mid-fetch then restart 0 extra (objects reused; call-log file proves 1 fetch total).

## Controlled failures (tests, fake transport)
bad hash → `OBSERVATION_INTEGRITY` INCONCLUSIVE (verifier never ran); remote unavailable → exactly `max_attempts` calls + backoff then terminal `OBSERVATION_TRANSIENT_EXHAUSTED`, replay never retries; recovery after 2 transient errors; permanent error not retried; verifier missing → INCONCLUSIVE (never ACCEPT); STOP before/mid fetch; preflight block; binary/oversize/too-many-files/instruction text refused; 11 manifest rejections (non-https, userinfo, unlisted source/commit/branch, traversal, tool, limits, regex) touch no state and make 0 calls; frozen inputs can't change under an id; tampered OODA row detected.

## Tests
- New 28 pass; with ooda/repo_intel/run_state/decision_gateway: 125 passed (59 s), `--basetemp D:/tmp/hd1`.
- Full suite: see "Full suite" below.

## Defects / limits (honest)
- Two proof-script bugs (string escaping) ran the fail-path manifest with the network blocked, burning ids `exp-country-list-02b3e31` and `…-failpath` as **genuine real-`GitTransport` remote-unavailable terminal failures** (3 bounded attempts, backoff, INCONCLUSIVE). Kept as evidence (`a5_attempt1/2_*.json`, same store); the clean fail-path is `exp-failpath-02b3e31`.
- Hard kill mid-network call: the durable `net_calls` counter undercounts that one in-flight request (attempt is counted, effect stays "unknown" until receipted); the call-log/transport counters are the check.
- Preflight uses model `local-tool` (deterministic), requested_tokens 0; role registry not used (no model role involved).
- Not done (other slices): E candidate comparison, UI path, MODEL_ROUTE/ledger changes. Real run exercised only the `GitTransport` path against GitHub; no `git` lazy-fetch/`ls-tree -l` problems seen with `blob:limit`.
- Est. agent tokens for this slice ≈ 0.55M incl. cache reads (price unknown; proxy only).

## Full suite
**766 passed, 3 skipped, 0 failed** in 30:22 (`D:/tmp/full-D.log`, run on the final code). Baseline 736/3 + 28 new driver tests + 2 from slice BC/other in the tree; the 3 skips are pre-existing.
