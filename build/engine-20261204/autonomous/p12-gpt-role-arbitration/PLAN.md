# P12 feasibility: same-backend candidate roles

P12 status: **NOT RUN**. Automatic arbitration is absent; no actual specialist
conflict was observed. Optional contracts are prepared, not submitted. No inference, source mutation, canonical-store
access or residency/service changes were performed. Both roles are explicitly
`openai/gpt-oss-20b`; they are not separate models or independent model families.

Recommendation: **do not run the UTF-8 pair only to close P12**. The incumbent is
already a verified two-argument repair. Another two proposals add generation and
same-backend role evidence, but probably duplicate that result. No genuine
conflict is currently observed. Retain P12 as unproven rather than inventing one.

## Existing paths and actual gap

The ordinary source workflow supports pinned snapshots, queued proposals, immutable
check commands, candidate delivery/rollback artifacts and gateway/lease accounting.
Those paths can produce two real candidate artifacts without changing production.

`executable_skills.run_improvement/verify_candidate/promote_candidate` operate on a
grounded skill failure and one candidate version; they do not jointly arbitrate
two specialist answers. Recipe improvement compares built-in deterministic
procedures on original/changed inputs, not conflicting model testimony.
`model_route.shadow_route` always leaves switching unexecuted. `skill_specialist`
is a grounded skill ranker. `experiment_compare.run_compare(extra_candidates=...)`
is a tool-only comparison for its CSV/data-rule protocol, not a general source
patch arbiter; its model-route arm is explicitly N/A. None should be relabeled
as an existing automated P12 arbiter.

The proposed evaluation would therefore be **manual, independent-checker
selection over ordinary engine source jobs**, not automated HIVE arbitration.

## Smallest concrete next implementation (not present)

Add one bounded `compare_candidates` operation to the existing source workflow,
with an ordinary `work` CLI entry point; do not create another agent scheduler,
model router, database or residency manager. It should accept two completed
source-job IDs and an incumbent artifact/revision, verify a common frozen base,
allowed scope and checker/input hashes, then run the existing tool-check path on
their isolated artifacts under normal resource admission. Preserve actual role,
backend, response identity and candidate hashes, plus both generation receipts,
checker time and any unavailable cost fields. Reject incomplete/unbound evidence.

Write one immutable comparison/selection receipt through the existing Store
artifact path. Derive conflict only from actual incompatible answers or per-case
behavior, never role names or patch-text differences. Apply the predeclared
correctness/regression gate before measured cost; retain the incumbent on ties
or insufficient checks. Candidate generation cost must be included rather than
confused with future execution savings. Record duplicate consensus separately
and leave production application/promotion as a separate existing review action.

That small source-workflow operation would make cross-candidate arbitration a
real engine capability. It still needs a genuine observed disagreement and a
checked live run before P12 could be claimed. These files do not implement it.

## Optional fixed trial

Both contracts use the exact faulty `55cf917` base, identical correctness checks,
two bounded source regions, one proposal each, at most 4096 input/1024 output
tokens, 180-second operation timeout, no repairs, and stats enabled. The two role
perspectives are a Windows portability auditor and a minimal-change maintainer.
Neither is told to be wrong or to disagree. The only allowed source file is
`src/hive/resource_leases.py`, restricted by the contract to `_resident_snapshot`.

The frozen oracle reuses the existing resident behavioral tests. Its native calls
are all mocked and capture-only. It checks ASCII compatibility, Unicode path and
SDK configuration fidelity, traversal refusal, exact size binding, and load-config
mismatch refusal. Historical-target/current-mocked-dependency probes show:

* `55cf917` target: four controls pass; Unicode fidelity fails.
* `46d0bcd` incumbent target: all five pass.

`freeze.json` records source/oracle hashes and those observed results. Neither
file contains fabricated model proposals or a claimed specialist disagreement.

## Exact normal-engine commands (not executed)

The existing supervisor can service these if they are deliberately queued; do
not start another service or bypass a busy resource lease.

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
python -m hive --store C:/hive-work/demo/c5d work submit --contract C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/portability_auditor.contract.json
python -m hive --store C:/hive-work/demo/c5d work submit --contract C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/minimal_change_maintainer.contract.json
python -m hive --store C:/hive-work/demo/c5d work status sj-ROLE_A_RETURNED_ID
python -m hive --store C:/hive-work/demo/c5d work inspect sj-ROLE_A_RETURNED_ID
python -m hive --store C:/hive-work/demo/c5d work status sj-ROLE_B_RETURNED_ID
python -m hive --store C:/hive-work/demo/c5d work inspect sj-ROLE_B_RETURNED_ID
```

After the normal engine produces actual candidate trees, independently reopen
them using their returned job directory (substitute the actual IDs):

```powershell
python C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/oracle.py C:/hive-jobs/sj-ROLE_A_RETURNED_ID/work
python C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/oracle.py C:/hive-jobs/sj-ROLE_B_RETURNED_ID/work
python C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/oracle.py C:/hive-work/cmp --target-file C:/hive-work/cmp/build/engine-20261204/autonomous/p12-gpt-role-arbitration/incumbent-resource-leases.py
```

Record each job's `usage` and the actual `propose#1` receipt, model ledger, lease,
response-model identity and artifact hashes through the ordinary inspect/API
output. Count both roles' charged input/output, calls and active seconds; include
the independent oracle wall time. Limits are maxima, never measured usage. The
incumbent incurs zero *additional local inference calls* for this comparison;
its historical authoring cost is unavailable and must not be reported as zero.

## Frozen adjudication labels

Correctness precedes cost; a lower-cost failing candidate never wins. Keep the
already passing incumbent unless a checked candidate offers a measured benefit.
Any manual decision must reference the actual candidate/check/cost receipts.

* Both candidates behave identically on the checks: consensus/duplicate result,
  **no specialist conflict observed**, regardless of patch-text differences.
* One candidate fails a fixed check and another passes: record that exact observed
  behavioral disagreement and the check-backed rejection. Label the adjudication
  manual; do not claim an automated engine arbiter or general model superiority.
* Invalid/truncated/no-artifact output: generation failure, not a fabricated answer.
* Both pass but make incompatible claims outside the fixed checks: unresolved;
  cost cannot substitute for an independent correctness test.

An Ornith comparison after P03 would only be justified by an actual unresolved
choice and a common frozen task/oracle with equivalent context and cost records.
It would require its own real model execution and identity evidence. These
prepared same-backend contracts authorize no residency change or future switch.
