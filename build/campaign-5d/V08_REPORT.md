# V-08 report: site.change-impact 1.0.0 (B goal: "the broken references they affect")

Campaign c5d-20261128. Independent evaluator / fixture author. No model calls, no commits; only new files (nothing under `capabilities/` (existing), `evaluator/`, `configs/`, `src/`, `tests/` changed).

## Files (all new)
- `capabilities/site.change-impact/contract.json`: modelled on release-diff (schema v2, g2 evaluator, harness, pinned python:3.11-slim, json+base64, no network, filesystem none). `inputs.types` [broken_ref_report, release_change_report], arity [2,2], limits 2 files / 2 MiB each / 2 MiB total; output `change_impact_report`, `change-impact.json`. `capcontract.validate` accepts it; pin 89f500ab...e1a0.
- `capabilities/site.change-impact/suite/{spec.md,oracle.py,gen_public.py,gen_private.py,baseline.py}` (same APIs as release-diff: `expected(env)`, `cases()`, `build/generate/set_sha`, `run(env)`).
- `build/campaign-5d/V08_TYPES_PATCH.json`, `build/campaign-5d/IMPACT_ANSWERS.json` (sha256 only), this report.
- Private: `C:/hive-work/eval-private/c5d-impact/<pair>/{release-changes.json,change-impact-1.0.0.json,change-impact-1.1.0.json}`.
- Note: the registry scans `capabilities/*/contract.json`, so the new contract becomes visible to `capcontract.contracts()`; any test that counts capabilities would see +1.

## Rules (full text in spec.md)
- Inputs: exactly 2 files told apart by `schema` (`broken-refs-v1` + `release-changes-v1`), any order or name.
- Affected row: its page is in `added` (reason `page-added`) or `modified` (`page-modified`), or its target is removed (`target-removed`). Target removal uses the ref-check candidate rule: T itself (if not ending `/`) or `D/index.html` (root: `index.html`) is in `removed`; exact, case-sensitive (a removed `logo.png` does not affect target `Logo.png`). Escapes-root rows (target null) can only be affected by page. A row carries every reason that holds (`affected_by`, sorted). A page that was only removed or untouched with a kept target is unaffected. Duplicate rows judged separately.
- Output: `{schema change-impact-v1, old_commit, new_commit, affected [{affected_by,kind,page,raw,reason,target}] sorted (page, target or "", raw, kind, reason), unaffected_count, counts {page-added,page-modified,target-removed}}`; counts are per reason (a two-reason row counts in both). Canonical JSON.
- ERROR: not exactly one of each schema; bad JSON/base64; broken report commit != changes `newer.commit` (the older release's report is refused); `broken` not a list; row with a missing/non-string field, unknown reason, null target with a non-escapes reason or string target with escapes-root; `older`/`newer` without a string commit; added/removed/modified not lists of strings or a path repeated within/across them.

## Self-check
- gen_public: 8 cases (3 random, 2 hand-written with hand-computed answers: all rules incl. two-reason row, directory with and without `/`, root `/`, case decoy, removed-page decoy, duplicate rows, escapes-root; and an empty broken list; 3 ERROR: older-release report, one file, bad row). Oracle equals every expected on the first run, including the hand-written answers.
- gen_private: 24 cases per seed (12 of 19 error-slots valid, 7 ERROR kinds: wrong-schema, commit-mismatch, one-file, two-broken, bad-row, bad-changes, bad-json). Deterministic per seed (same set sha twice, seed 5 and 20261128). 4800 cases over seeds 0-199: by-construction truth equals oracle every time (about 37% ERROR; reasons exercised across seeds 0-49: page-added 4786, page-modified 4668, target-removed 6296, two-reason rows 2536). Seed 20261128: set sha 7fb787f9...3050, n 24.
- `evaluate.py` (separate `python -I`, container, `--image-id sha256:07d4824...`, 256 MB): scripted baseline FAIL 1/24, run_error none, container_runs 1. The oracle wrapped as a candidate (temp only, not stored) PASS 24/24 through the same path.

## Types patch (proposal, not applied)
`V08_TYPES_PATCH.json`: `types.change_impact_report` (from [broken_ref_report, release_change_report, site_manifest, site_scope], schema_tag `change-impact-v1`, label, keywords incl. "broken references they affect", "affected broken", "change impact", and a `compare ... releases ... broken references they affect` alternative) and `change_impact_report` added to `deliverables` (sorted).
Checked against `goal_runner.make_contract` (patched types in memory): `deliverable` not in `deliverables` -> Refused, otherwise explicit deliverable skips keyword matching entirely, and input typing reads `from` of the REQUESTED deliverable, so the original B goals with `--deliverable release_change_report` give identical deliverable and input types before and after. Auto-detect of the A goals and "what changed in the release" is unchanged. The B goal text, which today is NEEDS_CLARIFICATION (it matches `broken ref` and `compare`=inventory_diff), resolves to change_impact_report only because of the `compare ...` alternative (the longer span swallows the other two). Drop that alternative if auto-routing of that phrase is not wanted.

## Real-data answers (4 original B pairs; newer release by `committed_at`)
Inputs: release-diff oracle on the g1 manifests (3 of 4 stored manifests have `committed_at` null; filled from each scope file, UTC-normalised, exactly as pack-manifest does) and the ref-check oracle on the stored reference tables (1.0.0, byte-equal to the stored answers) and on the V-07 1.1.0 tables.
Pair 2 is chronologically reversed: 0b3854a (2026-11-26) is NEWER than e3fcce6 (2026-11-24), so its newer release is 0b3854a.

| pair | older -> newer | added/mod/removed | broken (1.0.0 / 1.1.0) | affected 1.0.0 | affected 1.1.0 | unaffected 1.0.0 / 1.1.0 |
|---|---|---|---|---|---|---|
| 2633d9b-0b3854a | 2633d9b -> 0b3854a | 111/45/0 | 58 / 1 | 1 | 1 | 57 / 0 |
| 0b3854a-e3fcce6 | e3fcce6 -> 0b3854a | 264/14/0 | 58 / 1 | 1 | 1 | 57 / 0 |
| e3fcce6-fd6d09b | e3fcce6 -> fd6d09b | 302/15/0 | 58 / 1 | 1 | 1 | 57 / 0 |
| 2633d9b-fd6d09b | 2633d9b -> fd6d09b | 149/55/0 | 58 / 1 | 1 | 1 | 57 / 0 |

The one affected row everywhere: `apps/coach/index.html` `./signin.html?return_to=%2Fpose.html` -> `apps/coach/signin.html` (missing), reason `page-added` (the coach page is new in each newer release and its sign-in link is broken: the V-06 hidden-link finding). Semantics 1.0.0 vs 1.1.0 change only the unaffected count (the 57 `play/*` base-href rows were never on a changed page). No real pair has a removed file, so `target-removed` is covered by the generators and hand cases only, not by real data. The page-modified reason is also 0 on real data.

Order-independence (swapped file order) and refusal of the older release's broken report were asserted for all 8 real answers. sha256 only in `IMPACT_ANSWERS.json`.

## V-08b (evaluator): site.change-impact public dev cases
gen_public.py cases(): added wrong-schema, two-broken, bad-changes, bad-json "-is-an-error" cases (appended, so earlier cases and rng draws are unchanged); renamed "older-release-report-is-an-error" to "commit-mismatch-is-an-error" (same case, name now matches the hidden class). Private generator, oracle, contract, evaluator, spec untouched.
Checks: public cases deterministic; oracle matches all 12 public expected answers; private set (seed 1) deterministic; baseline on it passes 1/24 (crashes on errors, so it still fails acceptance as designed). pytest test_p_dev_split + test_change_impact_route: 15 passed. basetemp removed, no .hive left.
