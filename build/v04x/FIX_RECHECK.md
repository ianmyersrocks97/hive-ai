# FIX_RECHECK: independent recheck of 89a1118 (FINAL_REVIEW defects 1-7, SQ-6 lift, FR-2/3/4)

Reviewer: independent (not the author). Read-only, except for this file. Scratch is under `D:/tmp/rvx-*`. No model inference. One real network run.

## Evidence run

| check | result |
|---|---|
| Targeted tests: `pytest tests/test_experiment_compare.py tests/test_experiment_driver_security.py` | **38 passed** (111 s) |
| Fresh real run: `ooda compare --plan experiments/v04x/country-list-compare.json --out D:/tmp/rvx-e` | rc 0; `network_requests: 4`; **4 `.pack` files** under `store/experiments/*/repo/objects/pack` (2 per base); `repo_object_bytes_on_disk` 10406 (was 21233) |
| `result_sha256`, fresh run vs `build/v04x/E_run2/receipt.json` | `e0d0ad5e…b574b193` in both: **identical** |
| Replay into a copy (`D:/tmp/rvx-e2`) with an unchanged copy of the plan | same `result_sha256`; still 4 packs (0 new requests) |
| `ooda verify --experiment-id exp-country-list-0c1a9b9 --manifest experiments/v04x/country-list-pass.json` against `D_run3/store` | `ok: true`, `anchor_manifest_matches_frozen: true`, `anchor_allowlist_is_canonical: true`; no tracked file changed |

## Per defect

1. **Slice E read outside the hermetic env, with uncounted lazy fetches: FIXED.**
   - `_load_items` now reads the driver's stored observation through `Store.read_artifact`, which is digest-checked against the file name. It then re-checks the result against the frozen sha256.
   - `experiment_compare.py` no longer imports `repo_intel` or `subprocess` and makes no git call.
   - On the real run, packs equal counted requests (4 = 4).
   - New test: `test_compare_makes_no_git_or_network_calls_beyond_the_driver`.
2. **Evaluator not isolated from callable candidates: QUARANTINED-OK (FR-2).**
   - The `copy.deepcopy(checks)` partial fix is in.
   - The FR-2 lift condition is correct and blocking: run candidates in a subprocess before any learned or code candidate exists.
   - The entry honestly states that the monkeypatch probe still works in process.
3. **Holdout derived from the learning source: FIXED (gate) + QUARANTINED-OK (labelling, FR-3).**
   - `holdout_unused_for_learning = not any(i.base == candidate_source for held)`. For this plan that is False (`eng-test-2`, `eng-next-1/2` come from `fail`).
   - The gate's `failed` list then forces REJECT, and a beating candidate becomes `REJECT_GATE`. The updated test covers this.
   - In the real run C1 ties 5/7, so the decision is `REJECT_NO_GAIN`, and the gate reasons list `holdout_unused_for_learning failed`.
   - `next_source` is still named like a source partition in REPORT.md. FR-3 discloses this.
4. **Preregistration not evidenced: FIXED (within stated scope) + FR-4.**
   - Reproduced on scratch: editing the plan (dropping one baseline) under the same `--out` gives `ExperimentError … preregistration is immutable`.
   - An unchanged plan replays fine. Editing a manifest's `checks` under the same experiment id is refused by the driver ("frozen inputs/checks changed").
   - The guard is not tamper-proof, which is accepted under FR-4: a new `--out`, or deleting `partitions.frozen.json`, bypasses it. The real preregistration evidence is the git commit.
   - The plan sha `221204b6…` equals the one in E_run2's freeze and is unchanged since 2832fbb.
5. **Dedup key ignored checks, expected and verifier: FIXED.** The key now includes `_sha([checks, expected, verifier])`.
6. **`_LOCAL_CONFIG_OK` accepted promisor keys for any remote: FIXED.**
   - The regex no longer matches `remote.*`. Promisor and partialclonefilter keys are accepted only as `remote.<exact url>.<key>`.
   - There is a test for a foreign URL. D_run3's real repos carry exactly `remote.https://github.com/datasets/country-list.{promisor,partialclonefilter}` and still replay and verify.
7. **NITs: PARTIAL.**
   - `critical_passed` is fixed: it now requires that the candidate passes every earlier task.
   - Still open: `ooda compare` ignores `--store`.
   - Still open: on replay, the receipt's `network_requests` reports the historical 4 although 0 requests were made (seen in the rvx-e2 replay), and the field is still unlabelled. Low; can ride with the next E change.
8. **SQ-6 lift: QUARANTINED-OK → LIFTED, with one wording caveat.**
   - `_read_blob` now runs `local_config_violations(repo, url)` before reading. The new test refuses a hostile `url.*.insteadOf` with `SOURCE_POLICY`, and legitimate replay passes (rvx-e2 and D_run3).
   - Caveat: `GitTransport.fetch` still runs `cat-file -e` / `ls-tree` (`_blob_oid`) **before** its config check, so "before any local read" is not literally true.
   - These reads are harmless: they run under `clean_env()` (`GIT_NO_LAZY_FETCH=1`, no global or system config), and in a bare repo `cat-file` / `ls-tree` exec no config-named program. That is the same residual SQ-6 originally accepted.
   - Suggest rewording the entry or moving the check above `have_commit`. NIT.

## FR entries honesty

| entry | verdict |
|---|---|
| FR-2 | Honest: severity, control and blocking lift condition are right. |
| FR-3 | Honest. |
| FR-4 | Honest: it says history can't be rewritten and that the guard only protects an existing `--out`. |
| SQ-6 | Honest apart from the caveat above. |

## New defects introduced

- **N1 (LOW, PLAUSIBLE, not exercised):**
  - **Gap:** the freeze hash covers the plan bytes and each item's `(id, kind, base, mutation, sha256, bytes)`. It does not cover the manifests' `checks`, `verifier` or `expected`.
  - **Bypass:** change a manifest's checks *and* its `experiment_id`. The driver then registers a new experiment instead of refusing. Partitions and plan bytes stay identical, so `_freeze` accepts it under the old `--out`. This needs a second network run, so it was not exercised.
  - **Fix:** add the manifest bytes (or `_guarded_files`' manifest hashes) to `plan_sha256`.
- **N2 (NIT):** `_freeze` refuses only after `_load_items` has already run `driver.run` for every base. A changed plan can therefore spend network requests before it is refused. Fix: check the plan hash before `_load_items`.
- **N3 (NIT):** `build/v04x/E_run/` still states `network_requests: 4` (9 were actually made), with no "superseded by E_run2" note. Only the commit message records the correction.
- **N4 (NIT):** the promisor-key comparison lowercases the URL, so a case-variant URL is accepted. This is harmless: github paths are case-insensitive and lazy fetch is off.

None of N1-N4 reopens a FINAL_REVIEW must-fix.

## A6 verdict: **PASS**

The must-fix items in FINAL_REVIEW are each fixed or properly quarantined:

| must-fix | status |
|---|---|
| #1 | fixed and proven on the real path (4 requests = 4 packs, receipt hash reproduced) |
| #2 | FR-2, blocking the campaign |
| #3 | gate fixed + FR-3 |
| #4 | SQ-6 updated |

Carry N1 and the open #7 NITs into the next E change.
