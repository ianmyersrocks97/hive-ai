# P09 residual source jobs: independent review

Reviewer: independent review sub-agent, actual model claude-opus-5-5 (Claude Code). This review has not itself been independently reviewed.
Checkout: C:/hive-work/cmp, build/prototype @ 561aa33f, accepted dirty P08/P09 preserved, 0 source/config edits. No model calls, GPU, downloads, canonical job mutation, held evaluator, reserved TV, P08 private cases or brain reads.
Machine record: [p09-residual-independent-review.json](p09-residual-independent-review.json) (sha256 e2c557da655b9a55cb9c73f1d942688ce5ae8e2642d2de96afb447189b308aa1) and [addendum](p09-residual-independent-review-addendum.json) (sha256 b968683ab291939174958b1dc552ba4838efe838478360217cc3bfa81ae373f3).

## Verdict: NOT ELIGIBLE. No defensible specialist target.

| Job (origin) | Group | Raw | Independent verdict |
|---|---|---|---|
| sj-bddbc30736d9 (sj-81174d119a2f) | hive-gpu-headroom | DELIVERED | ACCEPTED_SCOPED, development only. Pristine apply equals final, frozen checker passes, base fails, rollback restores base byte-exact. Same as the parent's own fix. |
| sj-fb0d146b1ce4 (sj-8229c79e9709) | hive-maintenance-history | DELIVERED | REJECTED on whole-result review despite a frozen-checker PASS. History nests inside itself, so storage doubles on every reuse of a slot (1 to 512 snapshot objects, 148 to 76,031 bytes over 10 yields; parent: 10 objects, 1,360 bytes). The required source documentation is also missing. |
| sj-1d99fba7bbc6 (sj-0088a449f7a9) | hive-resource-readiness | FAILED | Preserved. Work file equals the original; defect reproduced at the base by the frozen checker. |

These are same-group retests, not new independent groups. collect: 6 records, 3 split groups, 15 attempts counted from propose steps (job.attempts is 0), one lease per propose step, refs_failed_or_missing 0 of 62. Three check logs were skipped as `not_opened_protected_path` only because their names contain "reserved". I hashed them by hand: the recorded log_sha256 matches the LF-normalised text, not the CRLF bytes on disk (true for all 5 logs I checked).

Usage, independently corroborated: 7 calls, 10,206 input and 1,487 output tokens (708 reasoning tokens inside output), provider latency 9.235 s, gateway lease active 10.501 s. All calls finished stop/eosFound. Cache counts unknown.

## Why no specialist
- Recurring residual defects exist:
  - first replies miss one of the required edit sites (all 3 groups); the existing repair loop fixed this in 2 of 3;
  - a rejection check placed after an early-return exemption (readiness, in both origin and residual);
  - leading whitespace made up for a mid-line find anchor;
  - diff `+` markers leaking into the replacement text.
- The only unresolved group still has cheaper fixes to try: return the exact source line when a find anchor misses, restate every unmet objective clause in the repair packet, and state the ordering in the contract.
- There is one matched run per group. Maintenance sent byte-identical messages with the same seed and still got a different output, so a procedure effect cannot be separated from sampling.
- All 3 groups are now development data. There are 0 untouched holdout groups, 0 retention groups, 0 hash-backed natural-task declarations and 0 skill labels.
- One of the two VERIFIED deliveries fails whole-result review, so a checker pass alone is not a label.
- The model with the defect (gpt-oss-20b GGUF) is not the installed trainable base (Qwen3-0.6B), so there is no train-to-serving path for it.
- The origin sj-81174d119a2f actually ran ornith-1.0-9b, but provenance and collect say gpt-oss.

Data gap: a target needs a declared defect and model with a compatible trainer and serving path, development data beyond these 3 correlated families, untouched holdout and retention groups from unseen sources frozen before fitting, labels that passed whole-result review, and task-class declarations. That target's own admission criteria set the counts; none are invented here.

## Development-only examples (not training labels)
- E1: verified gpu output, file f6bdaa08 to cd76b629.
- E2: the parent's linear-history hunk applied to the ce512f7 base (not a model output). Frozen checker PASS. Growth rerun after 10 yields: 10 snapshot objects, 1360 bytes, keys supervisor/maintenance/1, supervisor/maintenance/1/history.

## Other findings
- Failed source jobs leave their disk hold UNCERTAIN. `source_workflow._run_claimed` releases with outcome unknown on any exception after start. dk-3db07001f553 (379,900,077 B, C:) and dk-f6999e890aa0 (539,704,996 B) stay held until someone runs confirm_released. Not touched here.
- collect counts the readiness WRONG_OUTPUT failure as infrastructure_failure.
- In the per-call model logs, attempt is always 1 and the ledger task_id is always source_edit#1.
- Tooling note: the machine-wide git core.autocrlf=true broke byte equality in session a. Session b reran with autocrlf=false and all byte checks pass.

## Next useful HIVE tasks (real receipts)
1. Release terminal model-failure disk holds as error, with a frozen checker. This is also a new natural source group.
2. A versioned maintenance-history checker v2 that bounds growth and requires documentation (v1 stays frozen).
3. A find-anchor miss diagnostic that quotes the exact line, then a matched readiness rerun.
4. Collection-fidelity fixes: failure class, the protected-name rule, model identity from the call logs, the log-hash basis, per-call attempt ids.

Holds: root dk-bb2e4055a3ec verified RESERVED with a live, token-matching owner before every session. Own holds dk-63cb78ea6a2d, dk-3b4c2f396f89 and dk-0971c5134daa were released ok; dk-a6b5c49ac8c2 is released right after this file is written. Scratch: C:/hive-work/p09-checks/residual-independent-20261206-a/-b/-c/-d.
