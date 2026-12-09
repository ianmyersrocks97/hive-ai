# Fixture recipe selection bridge — 8 December 2026

Local engineering implementation, not independent acceptance. Source target:
`C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. Existing dirty work preserved.
No commit/publication, canonical c5d Store, private evaluator/holdout/character
memory, service/network/model call/download/inference or additional spend.
Ian's shared studio context was consulted through its explicitly instructed CLI;
no private agent brain was consulted. All execution Stores and input directories
were disposable labelled OS-temporary fixtures with `HIVE_RESOURCE_FIXTURE=1`.

Parent dispatch record: router no-match coder 30%, heuristic Sonnet 50%; parent
selected native Codex Sol high as the cheaper capable bounded worker. That is
dispatch provenance, not an independently measured provider/model identity.
No nested workers. Studio-brain and Ponytail coding instructions applied.

## Delivered APIs and authority

- `pantheon_selection_bridge`: `initialize`, `validate_plan`, `champion_key`,
  `slot_binding`, `freeze`, `run`, `inspect`, `activate`, `reuse`, `rollback`.
- `pantheon_trials`: standalone `python -m hive.pantheon_trials --store <path>`
  with `validate/init/freeze/run/inspect/activate/reuse/rollback`.
- Minimal additive `pantheon_cli` registration/dispatch exposes the same actions
  as `python -m hive --store <path> pantheon trials <action>`.
- `configs/pantheon-trial-example/`: two-arm plan, handwritten references,
  later disjoint public input, runnable PowerShell instructions. `setup.py`
  adds that directory to the existing package-data copy tuple.
- `selection_pipeline.register_candidate(..., recipe_case_refs=...)` is a typed
  additive seam. Existing candidates still require evaluated `output_ref` to be
  one of their pre-frozen `output_refs`, with unchanged legacy receipt/promotion
  gates. Typed recipe candidates must have `output_refs=[]`, freeze actual
  recipe/case/job/input/acceptance bindings, and later resolve actual output
  identities through the package-owned S05/runtime resolver. No caller callback
  or positive allowlist exists.

The bridge uses `R.submit/R.run`, canonical `task_control/work_orders`,
`PV.validate_stored_claim/read_verdict`, and existing
`SP.register_candidate/freeze/make_check/ingest/evaluate/decide/activate/revert`.
It adds no scheduler, queue, Store implementation, learning service or promotion
authority. The trial KV index contains immutable references/routing only; it
cannot substitute job/candidate assignments different from the frozen comparison.

Both arms, all cases, conditions and reference checks are frozen before effects.
An owner freeze event is sealed under the existing SQLite writer transaction;
every relevant submit/bind must precede it and every attempt must follow it.
Previously executed jobs cannot be retrofitted. This order is revalidated at
ingest, evaluate and activation. Authentication checks the exact immutable
binding, job projection, recipe ID, node-step mapping, qualification/run
fingerprints, current source/tool pins, payload bytes, acceptance/reference refs,
actual S05 output snapshot, receipt and stored claim. REF scores zero; missing,
tampered or stale evidence becomes UNKNOWN/INCONCLUSIVE or refuses consumption.
Scalar score unit is `s05_exact_reference_acceptance`, direction `higher`,
value 1.0/0.0 derived only from authenticated S05 acceptance/refutation. Output
digest is separate from recipe identity. Caller scalar/unit/verdict mismatch is
refused.

Champion key is family version + capability set + fixture version + regime.
`slot_binding` maps slot/family/activity/regime to that key for display/routing;
the governing pointer remains the existing selection checkpoint journal. No
pack/theme field is accepted by the trial plan. Activation is explicitly fixture
only; compatible rollback checks the expected current and prior checkpoint.

## Identity and truthful scope

The example's two methods share the same underlying `pantheon.lexrank` operator
recipe graph and may share its qualification fingerprint. The current executable
recipe contract supports only `work_order_step` node settings; method is an
immutable operator payload parameter. The reusable **procedure candidate** pins
that method in its content identity. Per-run fingerprints differ because actual
inputs differ. Later reuse reads the exact retained/active procedure method and
executes its recipe through the existing runner. No recipe-level qualification
is issued or reused: both methods and capability C07 remain UNKNOWN.
The existing runtime's actual qualification scope currently uses
`fixture_version="none"`. Its unmodified actual fingerprint is stored alongside
the bridge's separately frozen champion fixture version and acceptance refs;
the bridge does not invent a newly qualified runtime scope. Existing checkpoint
authority is one governing compatible chain per Store, not a new multi-family
champion service.

The conventional baseline is case-sensitive substring ranking; the fixed
challenger is tokenized BM25. Handwritten public synthetic cases deliberately
include a trap, so constructed advantage estimates no natural-corpus gain.
Evaluation and retention intentionally share one declared fixture component;
`same_source_mechanism` and `independent_dataset_holdout=false` are preserved.
No fake independent groups, authors, empirical calibration or holdout claims.
The later input is disjoint public fixture reuse, consumed after the candidate
and decision freeze. `reuse_kind=deterministic_recipe_replay` comes from actual
fixed recipe provenance; no model-assisted reuse or procedure-memory learning
record is invented.

No-gain leaves the incumbent retained and activation refuses without SELECTED.
Losing/failing candidates and all reports remain stored; a strictly losing
challenger is REJECTED by existing lineage. Paused/unfinished work stays resumable
through the existing job and subsequent report attempts, rather than another
queue. Completed replay creates no new invocation, S05 receipt or usage entry;
canonical duplicate submission timestamps may refresh.
Incomplete success probability and no-gain are null/unknown. Authenticated
report effort is the incremental delta from canonical cumulative job cost, so
pause/resume or repeat observations cannot charge the same execution twice.

Source manifests pin actual module/config bytes. Repository source records
`dirty:true`; an installed package records `git_commit:null`, `dirty:null` and
`layout=installed_byte_snapshot`, without running repository Git. Module paths
come from the installed package and config from `resources.config_path`.
Natural learning acceptance remains false with explicit reasons
`source_not_cleanly_pinned`, `controlled_fixture_only` and
`independent_learning_receipt_chain_missing`. The stricter existing
`learning_status`, receipt chain and procedure-memory gates are unchanged.

Model calls/spend are actual zero for pinned deterministic local programs. Wall
seconds are executor-measured active time, separate from end-to-end test elapsed
time. RAM/energy are null; unmeasured token counters remain null. No U row or
full-runtime capability is declared implemented_verified by this cycle.

## Validation status

Combined scalar/corrected-W/source+relocated-package/legacy-selection/CLI run:
**42 passed in 306.48s**, bridge `3b64abd3…`, SP `13404a6c…`. After expanding the
fixed source dependency manifest: **11 bridge tests passed in 234.10s**, bridge
`bf794e48…`, same SP. These are earlier exact source snapshots, not verification
of later edits. The latest worker-invoked combined run includes the final
pending-status, authenticated report cost deltas and real pause/resume changes:
**44 passed in 320.03s** (13 bridge tests + 31 legacy selection/CLI tests).
Command, with `PYTHONPATH=src`, `PYTHONDONTWRITEBYTECODE=1`:

```powershell
python -m pytest -q -p no:cacheprovider --tb=short tests/test_pantheon_selection_bridge.py tests/test_selection_pipeline.py tests/test_pantheon_cli_surface.py
```

Parent subsequently identified a separate multi-step S05
observation-event duplication issue (E2E-01) and owns its verifier/config fix.
Authoritative final combined source-pin/E2E/installed verification must use that
corrected verifier in a fresh process and fresh labelled fixture Store. This
worker never upgrades mutable-dependency results to a final frozen claim.
Post-run dependency hashing found the parent's new verifier/config bytes
`cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd` /
`67c7fbd05c81038f6e7b98110e13d2c6bc1e4f95bc23f0a99265e249bb36b34f`.
Consequently the 44-pass result is intermediate with respect to this newly
released dependency snapshot; it is not claimed as its frozen verification.
Worker-owned implementation/test/example/CLI/setup files are released after
this run. No further worker edits are pending.

Intermediate development run: 7 passed / 2 failed;
failures were test expectations about mutation replay byte equality and the
layer issuing unsupported-topology refusal. Those tests were corrected without
weakening receipt, chronology or legacy output gates. A final scalar/source
change supersedes the intermediate run. Three fast final-source validation
checks passed (installed resolver, fixture opt-in/no relabel, unsupported plan
before effects). Two superseded in-progress runs were stopped before source
changes; neither is claimed as completed verification.

Checks use actual disposable canonical job effects and S05 receipts: exact
before-effect freeze ordering, REF-as-zero, caller output/score/unit/receipt
refusal, source and binding-fingerprint drift, no retrospective freeze, false
trial-index routing/method changes, no-gain incumbent retention, losing
challenger REJECTED history, checkpoint compatibility/stale rollback, read-only
source bytes/sidecars, standalone subprocess restart and relocated installed
modules/defaults plus both CLI spellings. Pause/resume retains the same four
jobs and four invocations/receipts/usage entries; report deltas avoid counting
canonical active seconds twice.

### Observed current-worker-source fixture (before parent's E2E-01 verifier fix)

Comparison `35e48fd600a49657882589c195b4a487920fa8475104e5723e2a95f3901fdceb`:

| Arm | Executed cases | Exact accepts / refutations | P_correct_completed | Active wall seconds | Seconds per exact accept |
|---|---:|---:|---:|---:|---:|
| Conventional substring | 2 | 1 / 1 | 0.5 | 0.656 | 0.656 |
| Fixed tokenized BM25 | 2 | 2 / 0 | 1.0 | 0.781 | 0.3905 |

Both retention checks passed. Existing SP selected the challenger, explicitly
fixture-activated it, retained the prior checkpoint, and compatible rollback
restored the baseline. Later disjoint public fixture reuse executed the exact
tokenized method and passed its S05 property in **0.329 active seconds**. Actual
later envelope file SHA-256:
`73998ef7407c8a2bc3720dcd0ac5e7cca3eb5125de92f9a17cec181815c4fbc7`.
All five jobs used zero model calls/spend; RAM/energy/token counters are null.
Numbers describe these constructed public reference properties only.

Immutable source manifest
`artifacts/b968f9ece915ec0902e48c911f1431b4f22cce650166991be1a5e2d61698b837.json`,
aggregate SHA-256
`d09938cd0fc6fa74eac2d2f762cf060cfa80b453f804fd727f5645547b4e62c9`,
pins the worker's final bridge/SP and corrected W hashes below. It honestly says
dirty=true. Verifier/config at measurement were respectively
`1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` /
`63ba68d83bd59ca7ea85f2c92cdf3a3c202228a74675da869d449f98c4c270cb`.
The parent's verifier release is expected to invalidate this old snapshot;
these retained historical measurements must not be relabelled to new bytes.

Separate valid no-gain comparison
`665846cde2a0ba0400cc96fb1ed79a80b2806b419405cdd5e92641392b41858d`:
both arms accepted 2/2 references with no unknowns. SP returned INCONCLUSIVE on
the strict reference-quality tie and retained the incumbent. Active seconds
were 0.765 / 0.672; these two cases establish no robust cost gain. Later retained
incumbent reuse passed. A separately reversed fixed-method trial returned
KEEP_INCUMBENT and retained the losing challenger's REJECTED lineage/history.

## Source hashes

| File | SHA-256 |
|---|---|
| `pantheon_selection_bridge.py` | `8ee1fb780b710b4b4ef5808c8354ece8984f5e00a8388e1e19897762722ac3f7` |
| `pantheon_trials.py` | `76e44600ca8efd1f379247bc1008888f0bac01ee1938cdd1f9cf700debe48d0c` |
| `selection_pipeline.py` | `0eeff180442afbc1c73cf53dd4bf24a02b5c7cf43acc028cb443393fb8b2c6a9` |
| `test_pantheon_selection_bridge.py` | `449a250735156767478195a15995ebce221a149549ad2af0a373742f316fb950` |
| `work_orders.py` (parent IR-01 fix) | `47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c` |
| `pantheon_cli.py` before hook | `f4201005d7ad9b57927b26a9fec5053c06050909dd98ebd9c71e1e4502b6193a` |
| `pantheon_cli.py` after hook | `f61785e4242b5bedd78fc4e4582b80d1eea7f001dc627350220432c11f1efcd6` |
| `setup.py` before tuple addition | `b4e925f6ba4df6f89501b0140dc833cc40c367255e1243ed4e96aa5d87f17615` |
| `setup.py` after tuple addition | `0d72acf6767d726080d4c3bb7e0e88e712bf37bc4a2a4c9ddd56c8bbbba9399d` |

## Remaining limits

Only the bounded two-arm, one checked deterministic operator per case workflow
is supported. No model/null-model arm was executed because this task prohibited
inference. R2/R3, grants, production promotion, real relevance/generalization,
PANEL/CHORUS, model training and natural learning acceptance remain unsupported.
The relocated-package test is separate from the packaging owner's eventual
actual wheel build. This worker performs no publication. The existing Store
owner trust boundary remains; this is not protection from arbitrary same-user
rewriting of the entire SQLite journal and filesystem.
