# Independent operator/runtime integration recheck — 8 December 2026

**Sign-off withheld.** The core functional paths passed, but one narrow S08
preparation-effect assertion remains failed. The full disk-suite substitution
also exceeded the review's no-network/no-service/no-commit execution constraint;
that procedural exception is recorded below rather than presented as compliant.
No implementation or retained test was edited to make this review pass.

## Target, ownership and frozen identity

Actual command cwd was verified first and again at close:
`C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`.
All shell commands explicitly used that working directory. The very dirty tree
was preserved; no checkout/reset/add/commit was run against this repository.
Reviewer owns only `tests/test_pantheon_integration_recheck.py` and this report.
No delegation, brain/private-memory/holdout access, canonical `c5d` Store access,
live MOM/OBS work, deployment, download or external model/provider call was used.
Fixture file/process mutations were under pytest temporary directories.

Read before testing: repository `AGENTS.md`, README/brief,
`OPERATOR_INTEGRATION.md`, `EXECUTION_FIXES.md`, `docs/PANTHEON_RUNTIME.md`,
focused author/review tests and implementation. The router/model choice is the
parent's supplied record, not independently measured routing evidence.

All seven supplied frozen SHA-256 values matched before and after the runs:

| File | Before SHA-256 | After |
|---|---|---|
| `src/hive/pantheon_operator_adapter.py` | `3c802a97371d1a625f641f6eb718b9ffa6db3a818cbd9207b7b6a708a431c015` | same |
| `src/hive/pantheon_policy.py` | `4f061184a6c624db7bc0ed60558af36da90e3e2660193501c577a49b23dd90ba` | same |
| `src/hive/pantheon_runtime.py` | `8401c851e78fe9c2f0777a074035a4a2d07b47c8a02f10c1d9e9819411b03782` | same |
| `src/hive/work_orders.py` | `c9d7abe02277db21c266b2de4cc8ad4cfe2dc4edbb7196fc9dfd5c3f3168fe61` | same |
| `src/hive/pantheon_verification.py` | `1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` | same |
| `configs/pantheon-verifiers.yaml` | `63ba68d83bd59ca7ea85f2c92cdf3a3c202228a74675da869d449f98c4c270cb` | same |
| `src/hive/pantheon_operators.py` | `ade80c5f04ef597633ce105c6a8bb1adab3b283d20b880dcedceeff287c2c9d1` | same |

Other observations:

- `task_control.py`: before/after
  `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688`.
- `site_tools.py`: before/after
  `71a9b758540430787fd552b28edde3732bbe6e1499ad952c646cc85779e0df67`.
- Concurrent-owner `selection_pipeline.py` changed from initial
  `4ea5259cde5ec6791262766c8c3b2bf859f19dcd3d6e89a64e0a5487115a2887`
  to `13404a6cc85abdf728946ca3c93fdbd21ba3c1d08ec0177ab1a9d53c66f9705f`.
  It was not reviewer-edited. The exact `open_readonly` function text
  (AST lineno through end_lineno, decoded UTF-8 with normalized newlines)
  hashed `65b3b4fc029c5b3889a09307895c5bf5922c1f6a14a23ba2e35a8e910a3b2cb3`
  at both function samples. The first function sample followed the whole-file
  drift; no claim is made about unsampled earlier function bytes.
- Final new test SHA-256:
  `206ebe6adc082517bd057ab952e6109fedc6ea75c6b42e1370729f9fd39d76b6`.

## Findings

### IR-01 — P3: invalid policy projection can leave preparation directories

Reproducer:
`tests/test_pantheon_integration_recheck.py:234`, parameter `[True]`, final
assertion at line 265. It invokes the canonical legacy `work_orders.run_job`
against a synthetic Store, wraps the real `pantheon_policy.issue`, and corrupts
only the newly issued policy KV row's scope before returning from issuance.
The immutable receipt artifact/event is preserved. No producer is substituted.

`work_orders.py:122` returns `PP.issue(...)` on its issuance branch without
requiring that returned receipt to resolve through current authority.
`work_orders.py:855` calls that branch and line 858 creates the step/attempt
directories. The transaction at line 901 subsequently calls the verifying
branch and correctly rejects the corrupted receipt.

Observed final repro: job `BLOCKED`, cursor 0, `_invoke` calls `[]`, no OBS/VER,
`acceptance.met: false`, policy gate not ready. Nevertheless the Store contains
`output/workorders/<job>/step-1/attempt-1/`.
The failed assertion lists only directories, **not** a producer envelope or
request file. An earlier progress update overstated the request-file extent;
this final observation is authoritative.

This is a bounded in-process post-issuance corruption/fault-injection seam,
not evidence that an untrusted caller can write the Store or bypass host
ownership. It does not establish an operator-execution or false-acceptance
bypass. It does contradict the strong documented claim that no directory or
packet preparation starts without an applicable current policy receipt.
Parent should either close that preparation boundary and rerun this exact case,
or explicitly narrow/dispose of the claimed invariant. Reviewer made no repair.
The failure remains an ordinary failing assertion; no skip/xfail was added.

### Review execution exception — disk tests used prohibited fixture operations

The literal requested `tests/test_disk.py` is absent. I substituted all three
retained disk files before sufficiently auditing their dependencies. Their
passing source-workflow cases use `test_source_workflow.make`, which performs
real `git init/config/add/commit` in disposable fixture repositories, and some
use `Stub`, which starts a temporary loopback HTTP server and exchanges
synthetic model-shaped responses. Examples: `test_disk_admission.py:196,217,231,275`
and `test_disk_consumers.py:51`; helper definitions are in
`test_source_workflow.py:12,42` (class/make definitions).
Other recovery/contract tests also create fixture repositories.

Those are local synthetic stubs, not real model inference, paid calls, canonical
Store operations, remote APIs, or deployed services. Nevertheless they exceed
the explicit no-network/no-service/no-commit constraint. This was a reviewer
selection error. The 185-pass result below is actual but cannot be labeled a
fully constraint-compliant Batch B execution. The tests were not repeated,
suppressed, skipped, weakened or edited to conceal the exception. Fixture Stub
callers close their servers in `finally`; all pytest processes terminated.

## Commands and actual counted results

All test commands used these environment settings and this executable:

```powershell
$env:HIVE_RESOURCE_FIXTURE='1'
$env:HIVE_RUNTIME_PROFILE='development'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTHONDONTWRITEBYTECODE='1'
```

Formal Batch B command (one completed run):

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -q -p no:cacheprovider --tb=short tests/test_pantheon_runtime.py tests/test_task_control.py tests/test_work_orders.py tests/test_work_order_claim_history.py tests/test_disk_admission.py tests/test_disk_consumers.py tests/test_disk_recovery.py tests/test_pantheon_catalog_cli_review.py tests/test_pantheon_projection.py tests/test_pantheon_packaging.py tests/test_pantheon_fixture_defaults.py
```

**185 passed in 112.85s; 0 failed, 0 skipped, 0 xfailed, 0 xpassed.**
The execution exception above applies to this run.

| Actual file | Passed cases |
|---|---:|
| `test_pantheon_runtime.py` | 27 |
| `test_task_control.py` | 15 |
| `test_work_orders.py` | 13 |
| `test_work_order_claim_history.py` | 6 |
| `test_disk_admission.py` | 17 |
| `test_disk_consumers.py` | 7 |
| `test_disk_recovery.py` | 10 |
| `test_pantheon_catalog_cli_review.py` | 36 |
| `test_pantheon_projection.py` | 50 |
| `test_pantheon_packaging.py` | 3 |
| `test_pantheon_fixture_defaults.py` | 1 |

**Missing literal filenames:** `tests/test_claim_history.py`,
`tests/test_disk.py`, `tests/test_fixture_defaults.py`.
Their actual substitutions are shown above; no missing test was represented
as an executed file. Per-file parameterized case counts were confirmed by
`-B -m pytest --collect-only -q -p no:cacheprovider` on the same file lists;
collection is not counted as another passing run.

Retained focused command (one completed run):

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -q -p no:cacheprovider --tb=short tests/test_pantheon_operator_runtime.py tests/test_pantheon_execution_review.py tests/test_pantheon_execution_fixes.py tests/test_pantheon_verification.py
```

**132 passed in 138.47s; 0 failed, 0 skipped, 0 xfailed, 0 xpassed.**
Breakdown: operator runtime 57, retained execution review 35, execution fixes 18,
verification 22. The author's supplied 287-pass Batch A is not counted as an
independent run here.

New independent command:

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -q -p no:cacheprovider --tb=short tests/test_pantheon_integration_recheck.py
```

- Initial development run: **8 failed, 8 passed in 60.68s**, no skips/xfails.
  Six failures were my incorrect raw SQL `event_type` column query; one used
  the wrong legacy CLI argument form. Those seven harness errors were corrected
  to the existing typed event API and `work run --job <id>`, respectively.
  The remaining failure was IR-01. No production behavior was changed.
- Final run: **1 failed, 15 passed in 93.64s; 0 skipped, 0 xfailed, 0 xpassed**.
  Only IR-01 fails. Its original no-directory assertion is retained.

Across the final distinct suites: **332 passed, 1 failed, 333 cases**.
This aggregate includes the explicitly noncompliant disk fixture operations;
it is not a clean acceptance count and does not erase the failed run history.

## Verified behavior and authority boundaries

The six newly hand-written inputs traverse fresh CLI submit/run processes,
the canonical registered-subprocess executor, real envelope files, authenticated
observer receipts, requested S05 reference checks, and a fresh CLI inspect.
References are hand-derived literals in the new test; the producer is never
used to compute expected answers. S05 reference equality/subset matching proves
only those declared properties, not semantic correctness of an arbitrary task.

Passing independent cases additionally establish:

- S08 owner event precedes dispatch; receipt issuer/current authority are
  checked, including from the legacy canonical executor path. Corruption
  prevents tool invocation and acceptance, subject to IR-01 preparation residue.
- A wrong reference produces valid REF while the executor job is `VERIFIED`;
  task acceptance stays false across restart. Exit-zero arithmetic refusal is
  observer-rejected, leaves S05 pending and issues no acceptance markers.
- Post-run input/output/reference/verdict corruption invalidates stored checks,
  removes VER and returns UNKNOWN with acceptance false, without reader writes.
- A six-step mixed-operator job resumes after a two-step checkpoint, survives
  held pause and independent STOP across fresh processes including legacy entry,
  requires explicit releases, preserves completed output mtimes and finishes
  without duplicate ledger rows/receipts/events on replay.
- Existing Pantheon inspect/status/list and S05 status, plus the shared
  `open_readonly` reader, preserve all sampled source Store file names, bytes,
  sizes and mtimes, explicitly including an open writer's committed WAL and SHM.
  The snapshot sees committed WAL and rejects SQL writes. Retained execution
  fixes additionally exercise frozen views and concurrent-writer consistency.
- Retained cases cover descriptor/source/interpreter/registry pins, stale
  revisions and immutable binding/receipt/observation authentication. No core
  listed source changed during these runs.

Qualification remains `UNKNOWN`, with no capability evidence/promotion.
Active wall time and attempts are executor measurements. Zero model calls and
spend on bound deterministic operator paths are declarations justified by their
pinned local implementation; registered-subprocess executor model accounting
and token fields remain null/unmeasured. Synthetic source-workflow HTTP stubs
in the disk-suite exception do not become measured real inference.

## Scope and disposition

This is a local synthetic deterministic mechanism review, not public/live,
device, empirical qualification, real-model, candidate-selection or deployment
acceptance. Concurrent selection bridge/trials and the parent's catalog P3
closure were not owned or accepted here. No production fixes were authorized
for this reviewer. No further green suites were repeated after final evidence.

**Withheld sign-off:** parent must dispose of IR-01's preparation-effect
invariant and the review execution exception before calling this an accepted,
fully constraint-compliant independent integration recheck.
