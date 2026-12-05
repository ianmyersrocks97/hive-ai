# Ornith escalation comparison - executed result

**Result: FAILED; no verified patch and no valid arbitration result.** The normal source-workflow job `sj-a2f73d47a37b` ran the frozen maintenance-history task on `ornith-1.0-9b` and failed after three calls (4,736 input tokens, 4,190 output tokens, 35.781 s active; 49.391 s run wall). Independent provider request/response evidence confirms all three calls were Ornith and matches canonical usage. Attempt 1 lost the exact earlier `YIELDED` snapshot despite passing source-boundary/owner-fence checks; attempt 2 failed repeated-yield and interrupted-owner-fence checks; attempt 3 was truncated before the JSON closed, so no edit or check was applied. The GPT reference job `sj-f3b2b87dfb69` also failed after three calls (4,386 input, 652 output, 4.687 s active). These are two failed runs of one exposed repair task, not conflicting specialist answers or an automated arbitration test.

The exact original GPT configuration was restored after the comparison. The later provenance repair preserves the historical incorrect GPT episode label and reports model identity unknown for records without saved provider IDs; the independent gateway receipt is the basis for identifying the three calls above as Ornith. See [independent attempt audit](independent-result.md), [source provenance review](../source-provenance-final-review/result.json), and [lifecycle receipts](.).

## Historical preparation (before submission)

Hypothesis: the existing installed `ornith-1.0-9b` backend can solve the exact
maintenance-history behavior that `openai/gpt-oss-20b` failed, under the same
frozen task, counterexample, source revision, checker, and resource limits.
This is a useful changed-model hypothesis after three unsuccessful GPT attempts;
it is not the redundant already-solved UTF-8 pair.

This is an **exposed debugging case and operator-selected fallback**. The
counterexample was supplied after earlier failures. There is no automated router
selection, automatic arbiter, held-out quality result, or general specialist
superiority claim. This prepared contract alone establishes none of those.

`ornith.contract.json` differs from the exact contract used by
`sj-f3b2b87dfb69` only at `/backend`: `openai/gpt-oss-20b` → `ornith-1.0-9b`.
Canonical hashing of the original JSON reproduces that job's ID and artifact
reference in the saved submission receipt. `verification.json` records the
recursive field diff, file hashes and registered-local-backend validation.
The original GPT contract/terminal receipt and checker are copied here unchanged.
The contract still points to the original fixed external checker, whose SHA-256 is:

`cce8a5c2b1f5967c26cb19278180b5370953f89c2f523ee5357cd39f9bc817e0`

The checker also depends on the sibling frozen `ce512f7` supervisor source; its
SHA-256 is `2458bcccf6943087690bc191eedfdbe127d5aa5791099266ec4077b76c4118b5`.
Preflight refuses if either changed. Objective, all counterexample text, base
`ce512f7b753b9b71bde61d92e40cc2f56b198d8b`, allowed file and source region,
checker argv/timeout, stats flag and all other fields remain identical. Limits:
4096 input / 2048 output tokens per proposal, two repairs (three attempts),
three edits, 180-second call timeout. Limits are not actual usage.

The preserved GPT terminal receipt reports FAILED after three calls, with 4386
input and 652 output tokens and 4.687 active seconds. Its last checker diagnosis
is loss of the exact previous YIELDED snapshot; the interrupted-owner-fence
subcase passed in that last output. Parent's independently authored incumbent
already passed the fixed checker. Do not overwrite the working parent fix.

Root may execute `commands.ps1` only after the 85-minute run drains and it has
separately verified Ornith residency through the existing governed lifecycle.
The commands do not change residency/service state or apply patches. They use
the normal `work submit`, `work status` and `work inspect` paths. Keep gateway
response identity and every proposal/check/accounting receipt; retain cold-load
cost separately from inference so the changed residency does not disappear from
the comparison. Label warm/cold conditions rather than treating wall time as
controlled across the earlier GPT run and later Ornith trial.

After the actual run, compare the same per-case executable results and actual
all-attempt usage. An Ornith pass would show this one exposed repair succeeded
where the recorded GPT run failed. Both failing leaves the hypothesis unproven.
Invalid/no-artifact output is generation failure. Different patch text alone is
not a conflicting specialist answer. Any selection remains operator/checker
adjudication; it does not close P12's absent automatic arbitration capability.

Preparation made zero model/native calls, opened no canonical Store, changed no
source/service/model state and submitted no job. No trial result is claimed.

