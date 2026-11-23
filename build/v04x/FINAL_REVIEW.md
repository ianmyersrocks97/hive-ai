# FINAL_REVIEW: f2c9297 (verification + Git security closeout) and 2832fbb (slice E comparison)

Reviewer: independent. I did not author this code.

Directive: `docs/NEXT_BUILD_V04X_DIRECTIVE.md` sections 2D, 2E and 5 (A5, A6).

Constraints I kept:
- Read-only on the repo; this file is the only write.
- All scratch work is under `D:/tmp/rvf-*`; the probe scripts are in `D:/tmp/rvf-scripts/`.
- Zero model inference, no subagents, no full suite.
- One real network run: the slice E rerun into `D:/tmp/rvf-e`.

**Disclosure.** I made one unplanned network contact. A bare `git ls-tree` with my own shell environment, run on the D_run3 store repo with a mistyped commit, triggered a promisor lazy fetch to github.com. It failed (`not our ref`) and no objects were written. That accident is how defect 1 below was found.

## Commands and probes
| Probe | Result |
|---|---|
| Targeted tests: `pytest -q -p no:cacheprovider --basetemp=D:/tmp/rvf` on compare, driver_security, driver and driver_hardening | **77 passed** (228 s). None of them covers defect 1 (fakes or a pre-filled store) or defect 2. |
| **Slice E rerun:** `python -m hive --store D:/tmp/rvf-e/store ooda compare --plan experiments/v04x/country-list-compare.json --out D:/tmp/rvf-e/out` (the store actually lands in `<out>/store`, see defect 7) | exit 0, REJECT_NO_GAIN, strongest `tool_scrub_delete`. **`result_sha256` c626d1c1305f…2abe2d is identical.** `partitions.frozen.json` is byte-equal after canonical JSON, and the freeze hash 811e63a7… is equal. The per-arm table and evaluator hashes are equal. Only `runtime_total_s` / `receipt_body_sha256` / `base_experiments` sizes differ. |
| DF1 forged-frozen store (prior reviewer's `D:/tmp/rvdf-forge-frozen`, copy at `D:/tmp/rvf-forge-frozen`): `verify` on the failpath id | Plain: ok:true, anchored:false (SQ-2, honest). `--manifest experiments/v04x/country-list-failpath.json`: **ok:false, anchored:false**, `anchor_manifest_matches_frozen=false`. **Fixed.** |
| D_run3 store copy: `verify --manifest` on both ids | ok:true, anchored:true |
| DF2: 26 repo-local keys set with real git 2.55 on a fresh bare repo, then `local_config_violations` | **Refused:** `http.<url>.sslVerify`, `url.*.insteadOf`, `include.path`, `includeIf.*.path`, `core.sshCommand`/`gitProxy`/`fsmonitor`/`hooksPath`/`askPass`/`alternateRefsCommand`, `http.proxy`, `http.<url>.proxy`, `http.extraHeader`, `credential.helper`, `remote.origin.url`, `protocol.allow`, `http.sslCAInfo`/`sslBackend`/`curloptResolve`/`version`, `extensions.partialClone`, `gc.auto`, `fetch.negotiationAlgorithm`. **Accepted:** `remote.https://evil.example/x.promisor`, `remote.a.b.partialclonefilter` (defect 6), `CORE.BARE`. No accepted key runs a program or sets a URL/transport. |
| D5 transport (`probe_s3.py`, real git for local ops, network fetch intercepted) | Wrong tree oid vs frozen `blob_sha`: **refused, 0 network**. A 500 KB pack landing against a 100 KB cap: **PermanentFetchError after 1 call** (post-hoc, SQ-4). The want-line is exactly `-- <url> <oid>`. Hostile `http.https://github.com/.sslVerify=false` planted with the commit present and the blob missing: **refused, 0 network**. |
| D6 / D7 / D10 (not listed in SEC report) | Present in code: `b"\0" in raw` (`experiment_driver.py:540`), id regex `[A-Za-z0-9][A-Za-z0-9_.-]{0,79}` (`:186`), `_stop_check` between retries (`:507`). Fixed. |
| DF3 / DF4 | `kind is None` filter at `lab.py:99` and `adaptive.py:312`. Replay counters are deltas (`_measured`). The proxy is recorded. Fixed. |
| **Lazy-fetch check:** pack inventory of the E stores | `D_run3` country-list repo: 2 packs, matching the driver's 2 counted requests. **E stores (mine and the worker's committed `build/v04x/E_run/store`): country-list 5 packs, failpath 4 packs, so 9 real fetches against a receipt `network_requests: 4`.** The extra packs hold exactly the non-target blobs (ATTRIBUTION.txt, README.md, datapackage.yml…). Offline, `GIT_NO_LAZY_FETCH=1 git ls-tree -r -l` on a D_run3 copy prints `BAD` sizes for exactly those three blobs. (defect 1) |
| Evaluator isolation: extra candidates via `run_compare(..., extra_candidates=...)` on an offline replay copy (trap transport, `GIT_NO_LAZY_FETCH=1`) | A candidate that monkeypatches `_Scorer.score` on its first call gets **held-out 7/7 vs strongest 5: `QUARANTINE_FOR_REVIEW`, "beats strongest baseline"**. `evaluator_unchanged_by_hash: true`, state QUARANTINED, promoted false, gate REJECT. (defect 2) |
| Level A | Neither commit touches `level_a_manifest.proposed.json`, `docs/LEVEL_A_*`, `prototype_approval.py` or approval files. E's two sources are on the Level A `exclusion_list` (`level_a_manifest.proposed.json:14`). Separation holds. |
| Repo state after review | `git status` on `src tests experiments build/v04x docs`: clean except this file |

## A5: **PASS**
The security pass does not regress A5:
- Anchored verify works and catches the strongest prior forgery when the operator's manifest is supplied.
- Replay counters are measured.
- A wrong blob oid or a hostile repo config is refused before any network request.
- D_run3 STOP/restart/replay evidence still verifies, now anchored.

The slice-E lazy fetches (defect 1) happen only on a *first* compare run against a store whose blobs are missing. A replay finds every object local: my offline replay with a trap transport and lazy fetch disabled completed. So defect 1 is **not** a duplicate dispatch on replay. It is a false count on the first run and a hermeticity hole.

## A6: **PASS on the decision; the E receipt's resource accounting FAILS (defect 1)**
What holds:
- **Partitions frozen before any arm ran.** `_freeze` runs at `experiment_compare.py:230`, before the arms; the freeze hash is re-checked at the end.
- **ENGINEERED variants clearly labelled.** `KINDS` admits only REAL_PINNED/ENGINEERED, and the report, receipt and partitions file say "NOT unseen, NOT Level A". Nothing calls them unseen.
- **No regression during search.** P0 regression is re-checked over everything seen after every partition step, with abort; tests cover a test-step abort.
- **Decision rule rejects ties.** It requires `gain > 0`, zero losses vs strongest, and strictly more than P0 and learning_off. The tie gives REJECT_NO_GAIN.
- **No promotion path.** `state` is always QUARANTINED and `promoted` false, and `review_gate` PROMOTE is overwritten. Nothing in `src/` consumes `candidates.json`.
- **Aliases are correct.** {P0, learning_off, tool_profile_only} and {C1, tool_scrub_lowercase} are aliases, and the 39 dedup skips are consistent.
- **Result is reproducible.** The rerun gives the same `result_sha256`.
- **Strongest-baseline choice is conservative.** It uses held-out passes, so it can only make the candidate's bar *higher*. It cannot inflate a win.

What does not hold:
- (a) The reported request counts are false. The receipt says 4 network requests; 9 were made, through an unscrubbed environment (defect 1). Section 2E explicitly asks for request counts.
- (b) "Evaluator outside candidate write scope" is true only because C1 is fixed library code; the API admits in-process callables that can rewrite the evaluator (defect 2).
- (c) Preregistration is asserted, not evidenced (defect 4).
- (d) The `holdout_unused_for_learning` evidence is a tautology (defect 3).

None of these changes C1's verdict, but (a) means the committed `E_run/REPORT.md` cost line must not be cited for A9.

## Remaining defects

1. **HIGH: slice E's repo_intel read runs outside the hermetic git environment, lazily fetches every other blob, and does not count those requests.**
   - **Where:** `experiment_compare.py:173` (`SelectiveFetcher(...)` in `_load_items`, after `driver.run` has restored `os.environ`). The trigger is `repo_intel.py:106` (`ls-tree -r -l`, which needs blob sizes), whose subprocess inherits the ambient env (`repo_intel.py:24-30`).
   - **Counterexample (my rerun, and the worker's own committed E_run store):** 9 packs against `network_requests: 4`. The 5 extra requests used the ambient environment: global/system git config, `GIT_CONFIG_*`, `GIT_SSL_NO_VERIFY`, proxies and credential helpers. This silently reopens D_REVIEW #3 on a new path. It also undoes D5's "fetch only the needed blob" on disk (`repo_object_bytes_on_disk` 21233), and makes SQ-6's stated compensating control ("the ambient `GIT_*` environment is scrubbed for repo_intel's calls") false for this caller.
   - **Minimal fix:** in `_load_items`, read the base text from the driver's stored observation artifact (`store.read_artifact(r["artifacts"]["observation_ref"])["text"]`, already sha-checked), with zero git calls. Alternatively, run the read under the same guard env as `ExperimentDriver.run`, at minimum `GIT_NO_LAZY_FETCH=1` plus `GitTransport.clean_env()`. Add a test asserting the pack count equals `net_calls` after a fresh compare. Regenerate `build/v04x/E_run` and correct the cost line.
2. **MEDIUM (latent; blocks any generated or code candidate): the evaluator is not isolated from callable candidates.**
   - **Where:** `experiment_compare.py:90`, `:134`, `:221` (`extra_candidates`). Candidates run in the evaluator's process, and they receive the shared, mutable `item["checks"]` dict, which is the same object used by the verifier and by `collateral`.
   - **Counterexample:** the monkeypatch candidate above records "7/7, beats strongest baseline", and the file-hash guard still reports unchanged. It stays quarantined, so there is no promotion.
   - **Minimal fix:** pass `copy.deepcopy(checks)` and accept only data candidates mapped to a fixed registry. Before any learned or code candidate, run candidates in a subprocess with no handle on the evaluator, and score the returned text in the parent.
3. **LOW-MED: held-out items are derived from the candidate's own learning source, and the gate evidence claims otherwise.**
   - **Where:** `country-list-compare.json` (test `eng-test-2`; next_source `eng-next-1`, `eng-next-2` are mutations of base `fail`) and `experiment_compare.py:281-282`. `holdout_unused_for_learning` is `provenance.experiment_id in {candidate_source id}`, which is always true.
   - `next_source` is not a different source.
   - **Fix:** compute the evidence as "no held-out item has `base == candidate_source`". Rename the partition, or add a genuinely different pinned source as next_source and label it.
4. **LOW: preregistration is asserted, not evidenced.**
   - The plan, code and results landed in one commit (2832fbb). `partitions.frozen.json` is overwritten on every run, and nothing refuses a changed plan under the same `compare_id`.
   - The rule string in the plan is descriptive only; the rule is hard-coded at `experiment_compare.py:248`.
   - **Fix:** commit the plan, with its sha256, before the first run. Have `run_compare` refuse when `<out>/partitions.frozen.json` exists with a different freeze hash or plan hash.
5. **LOW: the dedup cache key ignores checks, expected and verifier.**
   - **Where:** `experiment_compare.py:141`, key `(input sha, output sha)`.
   - Two items with identical text but different bases or `expected` (REAL_PINNED vs ENGINEERED identity) would share a verdict.
   - **Fix:** add `_sha([item["checks"], item["expected"], item["verifier"]])` to the key.
6. **LOW (store-writer, PLAUSIBLE):** `_LOCAL_CONFIG_OK` (`experiment_driver.py:100`) accepts `remote.<any name>.promisor`, including a name that is itself a hostile URL. It is harmless under the driver's `GIT_NO_LAZY_FETCH=1`, but combined with defect 1 a lazy fetch may try that remote. **Fix:** anchor it to `remote\.` + `re.escape(manifest url)` + `\.(promisor|partialclonefilter)`.
7. **NIT:**
   - `ooda compare` ignores `--store` and always uses `<out>/store` (`experiment_compare.py:228`); the worker's reproduce command implies otherwise.
   - On a replay the receipt's `network_requests` is the bases' historical count, not this invocation's. Label it.
   - `critical_passed` (`:280`) is a tautology (`failures is not None`).
8. **Quarantine register honesty.** SQ-1..5, 7, 8 and BC-4..8c are accurate, and each has a real control. **SQ-6 is understated:** its control does not cover slice E, and the gap is lazy *network* effects, not just config reads (defect 1). It should be one shared guard used by every repo_intel caller.

## Must fix before the next architectural expansion
1. Defect 1. Every repo_intel/git read goes through one hermetic guard, or reads stored artifacts. Then regenerate `E_run` with true request counts, and assert pack count == counted requests.
2. Defect 2. Isolate candidates (subprocess, or deep-copied inputs plus a fixed registry) before any learned or generated candidate exists.
3. Defect 3. Compute `holdout_unused_for_learning` from the partition bases, and fix the `next_source` labelling, before any E-style result is cited as transfer.
4. Update SQ-6 in `docs/SECURITY_QUARANTINE.md` to match the facts (defect 8).

Defects 4-7 can ride with the next E change.
