# P08 integration worker report (Opus integrator)

- Worker: Claude Opus 5.5 (`claude-opus-5-5`), Anthropic, running in the T3 Code / Claude Code harness. Native token, cache
  and subscription usage is unknown to this worker. No subagents, no model or native-app execution, no canonical task
  mutation, no brain writes, no push.
- Checkout: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, proven by the
  first shell command. The P07 dirty aggregate was preserved; nothing was reset.
- Disk hold `dk-62d21e5abd16` (owner 38048, token 134409963067554557) was verified live, read-only, before each write
  phase and again by `p08-check.py` on every run.

## Files (sha256 after)
| file | before | after |
|---|---|---|
| src/hive/selection_pipeline.py (new) | — | a3a2a30db2c11ee5d1926d7b5d37b46a74f6ad00b81ec7617235c4d0ac2c229c |
| src/hive/lineage.py | e17c9c80…a50e | 650d0ffce709c18743c2144e4c9c5e296d37f7f7d0f79208696fce40c89c13c3 |
| src/hive/checkpoint_manager.py | 1551ead3…b952 | 4d25676ae0a17cd5496ed1e7157c6bd509c73d470ca39f4b26f3a01617d66476 |
| src/hive/cli.py | 1574183e…f008 | 82a07a39424f8c458af799c596e89e7259d990e3738b218dab85fddba1148e22 |
| tests/test_selection_pipeline.py (new) | — | c0612da276d6f872329b7e01296cccc2fa6d8cd1689b396f367ade8b7028758d |
| tests/test_lineage.py | 00461f59…601e | dcff4a93fc6dcd6820a490ee59ecc4dcf199cc988a49b8cc3073b1d59d0c0091 |
| docs/LEARNING_SELECTION_RUNBOOK.md (new) | — | 979f025715827c25f48625ebf800a09ae23233c83bbcbdf3779770e89764b035 |

Byte notes:
- `cli.py`: CRLF kept; 5 inserted lines. Its large diff against HEAD was already there before this work.
- `checkpoint_manager.py`: BOM and the original 4 CRLF lines restored after the edit tool normalised them.

## API (exact)
The full lifecycle and coordinator usage are in `docs/LEARNING_SELECTION_RUNBOOK.md`.
- `register_candidate(store, *, kind, requirement, candidate_ref, output_refs, method_lineage, source_refs, applicability,
  predictions, author, predecessor=None) -> genome hash`
- `freeze(store, *, requirement, candidates, incumbent, evaluator, cases, operating_conditions, retention, output_type, author,
  evidence_class="natural", unit=None, direction=None, label_rule=None, min_groups=1, independent_checkers=(),
  retention_mode="independent") -> cid`
- `frozen(store, cid)`, `make_check(store, *, ...) -> ref`, `ingest(store, cid, report) -> ref`, `evaluate(store, cid)` (pure),
  `decide(store, cid)`
- `activate(store, cid, *, gate_input=None, fixture=False)`, `revert(store, target_checkpoint, expected_current)`,
  `active(store)`
- `incumbent_route_decision(executor, task, requested_route, policy)`, `open_readonly(root)`, `status(root, cid=None)`
- CLI: `hive selection status|outcomes --task|readiness`
- lineage additions: `register_metadata`, `metadata_of`, `shared_ancestors`, `split_conflicts`
- checkpoint_manager additions:
  - `Checkpoints.mark_fixture` / `is_fixture` / `promote_fixture` / `rollback_compatible`
  - an additive typed compatibility check in `promote`, applied to `selection_activation` policies only; legacy policies are
    unchanged.

## Clarification round (coordinator, mid-run), all applied
1. `incumbent_route` (which wrapped `model_choice.choose`, source-model ranking) is REMOVED. It is replaced by
   `incumbent_route_decision`, which times the real `Executor._decision` (`_route_checks` + `governor.decide`) in the caller's
   context. It is instrumentation only; no route fit.
2. `retention_mode="same_source_mechanism"`: an explicit label for evaluation and retention cases that share one source.
   - Spec and decision carry `independent_dataset_holdout: false` and keep `same_source_conflicts`. No fake groups.
   - Non-fixture activation refuses it.
   - The strict default split is unchanged, and candidate-source leakage is still refused in both modes.
3. Natural evidence: every qualifying check must cite at least one intact immutable external receipt. The receipt must contain
   the frozen evaluator sha256 AND the evaluated output digest, or a stage/ZIP sha256 recorded inside the output artifact.
   `ingest` refuses a qualifying check without one, and `evaluate` ignores any whose receipt no longer verifies. Controlled
   fixtures may omit receipts (they are labelled).
4. `output_ref` must be one of the candidate's frozen `output_refs`.

An additional issue found by the regression guard: `test_dispatch_gate` forbids `.promote(` outside checkpoint_manager. The
production `activate` therefore no longer promotes. It saves the checkpoint and records the unchanged `review_gate`
verdict (`promoted: false`); switching the governing checkpoint stays owner-only.

## Tests (focused only; no whole-suite claim)
| receipt | tests | result |
|---|---|---|
| p08-integrator-focused1-7357d964 | first version | 29 passed |
| p08-integrator-affected1-1d56b294 | | 96 passed, 1 skipped, 1 FAILED (dispatch_gate promote guard); fixed |
| p08-integrator-focused2-8df81716 | | 1 failed (my test regex); fixed |
| p08-integrator-focused3-cd0f91e3 | selection + lineage + dispatch_gate | 65 passed |
| p08-integrator-affected2-fbb88431 | console, experiment_compare, m0_workflow, m1_campaign, p_cli, task_cli | 64 passed, 1 skipped |
| p08-integrator-final-ee5c9782 | selection + lineage + dispatch_gate + console, after the CRLF restore | 76 passed, 1 skipped |

Every run reported `same_source: true`. Concurrent Sonnet edits may land later; the coordinator must re-verify stable
integrated bytes.

Adversarial coverage in `tests/test_selection_pipeline.py`:
- the report is refused for: stale freeze; wrong candidate/check binding; evaluator swap (sha, and author as evaluator);
  evaluator code tampered after freeze; missing attempt; resubmitted attempt with different content; a case outside the
  assignment; a status flag without checks; a tampered immutable check;
- retained failure and UNFINISHED give INCONCLUSIVE with no promotion;
- tie gives INCONCLUSIVE; KEEP_INCUMBENT rejects the challenger;
- controlled wrong-majority (3 author self-claims vs an independent FAIL) selects the independently supported candidate;
- correlated same-key repeats against one independent key give CONTESTED;
- partial checks do not certify code;
- scalar unit mismatch and artifact blending are refused, and a mixed-kind freeze is refused;
- unreconciled research claims count as unknown; a label comparison without calibration is refused;
- transitive split leakage and sibling parameter-variant leakage are refused, while P0 alone is not treated as shared lineage;
- the independent retention contract is enforced and a retention regression gives INCONCLUSIVE;
- a metadata genome is not executable;
- fixture activation, stale/incompatible revert, stale activation and the incumbent all survive a restart;
- the production gate is unchanged (n=23 gives QUARANTINE, the production path records `promoted:false`), and the fixture
  label is fenced off the canonical store;
- the read-only CLI status creates no store; the CLI stays robust when the outcome module is absent;
- natural receipts and frozen output identity are enforced;
- same-source mechanism mode is explicit and never reaches production;
- `incumbent_route_decision` delegates to the real executor.

## Limitations
- Readiness is unchanged: 2 labels (1 positive / 1 negative), 1 group, no checkpoint. No real route fit or route performance
  is claimed.
- Receipt binding checks content only. Who wrote a receipt rests on the coordinator's evaluator role assignment.
- `open_readonly` uses SQLite `mode=ro`. On a WAL store, SQLite itself may touch the `-shm` file, but no tables, artifacts
  or directories are created.
- The natural seekable-review comparison has not been run here; the coordinator supplies its outputs and receipts.
- `outcome_learning.py` now exists (Sonnet). The CLI calls `collect(root, task_ids)` and `readiness_snapshot(root)` by
  contract only; it was not exercised against Sonnet's live module.
