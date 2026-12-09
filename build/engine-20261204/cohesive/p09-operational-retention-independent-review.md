# P09 operational learning: retained-delivery successor seam (independent review)

**Verdict: PASS. No blockers.** The seam is safe to use. Using it on canonical needs two root-run steps, neither of which I executed:
1. Normalize the legacy v1 retention through `retain_candidate`.
2. Register the successor.

The limits listed below are design limits, not code defects.

Reviewer: Claude Opus 5.5, independent and read-only. I did not spawn a nested worker.

## Repo and constraints
- The first shell action verified:
  - cwd and git root are `C:/hive-work/cmp`
  - the branch is `build/prototype`
  - HEAD is `561aa33f0887cd6b1d135939e04327a4ba83fd87`
  - the dirty tree is preserved
- I made no source edits.
- I made no model, torch or GPU calls.
- I made no supervisor or control calls.
- I made no canonical mutation and did not execute `retain_candidate` or `register` on canonical.
- I read no private inputs and did not use the brain.
- I ran no tests and no scratch probes, so I made no disk admission.
- Canonical `C:/hive-work/demo/c5d` was read only through `ReadOnlyStore`, with an explicit close.
- Python was the explicit Python311 with `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=src`.
- The only files I wrote are three read-only check scripts in the session scratchpad, plus this .md and its .json.

**Write admission.** Immediately before writing, I read `resources/disk/dk-bb2e4055a3ec` canonically. It is RESERVED, with pid 21792 and token 134410452943140077, which equals a fresh `storage._start_token(21792)`.

**Tests.** I did not rerun them. The root's final run log `C:/hive-work/p09-checks/operational-20261206T111439/pytest.log` ends with `56 passed in 19.73s`.

## Hashes
| file | start | end |
|---|---|---|
| src/hive/operational_learning.py | b83fc23ff37c42011d96b070c437a6de62a0dba9502dce02188033798d0759fa | same |
| tests/test_operational_learning.py | 3cde84567da3a8af0d3e75616965b745f7e02fcf5b1460edd41e00535e9495bf | same |
| cohesive/p09-operational-before-reviewed-retention.py | ed7ebb926ca52d94971c2b65b2ae53576e8bb1c70ea395af69f967040059d37c | same |
| cohesive/p09-operational-tests-before-reviewed-retention.py | ef647c6de3bfa69d4255014714f060b582e80bb8e9f5c862ec57f9d883f8501c | same |
| cohesive/p09-operational-reviewed-retention-report.json (root-owned) | 348227da2e89de1ac54d1f5729dc0ac328307f51e64c8cbedd673cf18856487c | b89a92f2d944c3ef9b46db74a30a8d2fa5dc9483d9b4ae4b60b650cd69a247ea |
| cohesive/p09-terminal-retention-decision.json (legacy local copy) | 3762ddbefd9796f10e9870c0e5c4969de1e6bd21a4edabde88b1c2dac2581dc7 | not re-hashed |

The root-owned report changed during my review. The root updated it at 11:16:26 with its final 56-passed run. That change is expected and is not mine.

## The delta (diff against the before-copies)
The source changes, in four places:
1. **`_diagnose`:** DELIVERED → layer `unknown`.
2. **`_validate_evidence`:** DELIVERED is accepted only with a canonical bound `retention_ref`. When accepted, `retention_ref` is added to the observed dict.
3. **`register`:** stores `evidence.retention_ref`.
4. **`_do_submit`:** re-runs the full `_validate_evidence` instead of only re-hashing `_observed`.

The new `retain_candidate` API is the only other source change. The tests add 4 cases (8 with parameters).

`_observed` is untouched (not in the diff).

## Checks
**Evidence binding**
- A DELIVERED job is evidence only when all of the following hold for the review:
  - kind is `oplearn_retention`, and its job_id and delivery.job_id both equal the evidence job
  - the reviewed hypothesis state is NONPROMOTED or SUPERSEDED, and its `retention_ref` equals this ref (it is the current canonical review)
  - the state's job_id, candidate, comparison and delivery all equal the review's
  - `promoted` is False and the review's `evidence_refs` are non-empty
  - `_delivered_ok` passes: the job is still DELIVERED with the same receipt
  - every evidence ref and both delivery refs read with a verified digest
- `retention_ref` enters the observed dict. That dict is hashed into `evidence_sha256`, and `evidence_sha256` is in `_core`, so the hid is bound to the exact review.
- If the stored top-level `retention_ref` is tampered, the observed dict changes and the result is EVIDENCE_REFUSED, never a silent swap.
- Every failure is mapped to one Refused message. That covers None refs, scalar artifacts, non-dict delivery, KeyError, AttributeError and digest mismatch.

**Idempotency**
- `retain_candidate` compares the new record with the current `retention_ref` artifact, ignoring `at`, with `evidence_refs` sorted as a set. Repeating the call returns `created: False` with no write.
- Register stays idempotent through the hid.

**Concurrency**
- `_load` runs outside the transaction. The state check, evidence binding, `put_artifact` and `_move` all run inside one `BEGIN IMMEDIATE` on the caller's own Store.
- No nested Store is opened.
- Register validates evidence outside its family transaction, which is the pre-existing pattern. If a review is replaced between validation and commit, the submit re-read catches it and the successor becomes EVIDENCE_REFUSED before anything is queued. `test_successor_rechecks_retained_review_before_submit` covers this.

**Candidate and review tamper**
- Artifacts are content-addressed with digest-verified reads, so a rewritten review file fails to read.
- A re-authored copy is not the canonical `retention_ref`.
- A delivery whose receipt changed, or a job rolled back, fails both retain and the successor.
- A state set back to SELECTED fails the successor.
- The parametrized test covers all five damage modes.

**Author separation**
- The authority is refused if it equals the author, backend, harness model or route.
- This is audit identity only (see limit L1).

**Preservation**
- `retain_candidate` writes only one new artifact and the hypothesis state, through `_move`, which appends history.
- It does not touch the source job, the comparison or outcomes, `SP.decide`/`SP.activate`, or the checkpoint. The test asserts the job, the result artifact, `SP.evaluate` and `current_checkpoint` are unchanged, and that the history prefix is unchanged.
- On supersession the head goes to SUPERSEDED and keeps its `retention_ref`, so the successor stays valid.

**No false label or promotion**
- The successor's diagnosis is `unknown`. Before this change it would have been the false label `code`, "failed before any model proposal", because attempts are 0.
- The retention sets `promoted: False` and `activation_decision: REFUSED`.
- Observe still scans only FAILED jobs.

## Canonical (read-only)
- **Retained v1 confirmed.** `ol-6016c644f585de41`:
  - family `hive-source-terminal-disk-release`, author `p09-root-coordinator`, `_load` ok
  - state NONPROMOTED; its history is the six steps through SELECTED_AWAITING_ACTIVATION, then NONPROMOTED with detail `coordinator_assisted`
  - job `sj-f732ca364858` is DELIVERED with outcome VERIFIED; `_delivered_ok` is true
  - comparison `20cd0c2e…`, candidate `c5b911d1…`
  - `retention_ref` is the legacy `artifacts/32294a27….json`, schema `p09-coordinator-activation-retention-v1`, with no `kind`
  - the selection records for `20cd0c2e` are present, and I did not change them
- **The legacy record cannot be successor evidence as it stands.** It has no `kind`, `hid`, `delivery` or `evidence_refs`, so `_validate_evidence` refuses it.
- **The new API can normalize it** (I simulated this against canonical reads only):
  - `retain_candidate(c5d, "ol-6016c644f585de41", reason=..., evidence_refs=["artifacts/32294a27340f2fe3cdbf1aba327e4fe0512b5771243862d6a324b6ac55bc175f.json"], authority=X)` meets every precondition:
    - NONPROMOTED is an allowed state
    - the comparison, candidate and delivery are present, and `_delivered_ok` is true
    - the legacy doc's `comparison`, `candidate` and `job_id` all match the state
  - The `authority` X must not be any of {`p09-root-coordinator`, `claude-sonnet-5-5`, `t3-claude`}.
  - The prior record is the legacy one, so the call is not idempotent with it. It writes a new `oplearn_retention` artifact and appends NONPROMOTED→NONPROMOTED to the history. The legacy ref stays in the history detail and in `evidence_refs`.
- **The successor can then register:**
  - family `hive-source-terminal-disk-release`, `supersedes="ol-6016c644f585de41"`
  - evidence `{job_id: "sj-f732ca364858", expect: {state: "DELIVERED"}, retention_ref: <new ref>}`
  - These checks pass: head in FINAL, S1 own-job rule (`jid == head.job_id`), and NO_NEW_EVIDENCE (new evidence sha).
  - At submit, the head is SUPERSEDED, which is accepted.
- **Successor contract must differ from v1.** If it were identical, the expected job id would be `sj-f732ca364858`, which exists without the new intent, so the submit would go OWNERSHIP_CONFLICT.
- **Also present:** `ol-d67c8ab8f10b5455`, family source-prepare-pathlength, is still SELECTED_AWAITING_ACTIVATION with `sj-b5e23e47217a` DELIVERED. It is outside this review, but it is an open activation decision.

## Blockers
None.

## Limits (not defects; document or accept)
- **L1. Authority is not authentication.** It is a string check against producers only.
  - The same root actor that authored `ol-6016…` (`p09-root-coordinator`) can retain under another label.
  - Retention can only refuse, never promote, so this is safe in direction. Separation is still nominal.
  - Unlike `attach_comparison`, `retain_candidate` does not include the episode's models in producers. They are identical on canonical.
- **L2. Nothing in selection_pipeline knows about the refusal.** `SP.decide`/`SP.activate` could still activate comparison `20cd0c2e`. The refusal binds only OL.
- **L3. The successor depends on the candidate job staying DELIVERED until submit.** A rollback of `sj-f732ca364858` before the successor is SUBMITTED gives EVIDENCE_REFUSED (fail-closed). Do not roll it back until the successor is queued.
- **L4. A second `retain_candidate` on a still-NONPROMOTED head replaces `retention_ref`.** Any successor in another family that cited the old ref is then refused at submit. Same-family successors are safe, because a SUPERSEDED head cannot be re-retained.
- **L5. Anyone with Store write access can forge state.** The STATE record is not hash-bound, so such a writer could point `retention_ref` at a hand-made `oplearn_retention` artifact. The review's evidence docs are bound only at retain time. This matches the existing trust model.
- **N1 (nit).** If `retain_candidate` moves a hypothesis out of AWAITING_EVALUATION while `_do_evaluate` is in flight, evaluate's guarded `_move` is a no-op. It still writes a result artifact and reports a transition that did not happen.

## Deviations
None. I did not rerun the tests, because the root's final 56-passed run covers this unchanged code.
