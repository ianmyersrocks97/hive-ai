# Retained selection evidence repair — 8 December 2026

Target: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`, existing dirty work preserved.
This is the coordinator's repair record, not independent acceptance. The
original findings and failing evidence remain in `SELECTION_RECHECK.md`.

## Change

The retained outcome index previously could be redirected to a new immutable
report without authenticating that report's admission. The same hole permitted
an invented cost total. Typed recipe reports now receive an owner admission
event in the existing Store journal. Admission revalidates current canonical
evidence under the SQLite writer transaction and atomically records the exact
report, canonical job snapshot and outcome index. No new authority or queue is
introduced.

Evaluation requires the index to match the ordered owner admission history.
It checks the frozen assignment/evaluator, job identity, sequential attempts and
each observation's canonical job projection. Cost deltas are recalculated from
historical cumulative execution totals. An old UNFINISHED observation is not
compared with the job's later completed state. Each check must also match its
enclosing report's comparison, candidate, case, output and evaluator.

Invalid history returns INCONCLUSIVE with unknown outcomes and null cost
totals. Inspection no longer sums untrusted report costs, activation cannot use
the invalid evidence, and run refuses it before new effects. Optional detail
costs must match canonical accounting on admission; nonfinite effort is refused.

The isolated installed-layout test now copies its existing `theme-packs`
dependency. The actual package already included that resource. The prior wheel
is historical. The 5843 wheel has separate historical as-of bounded installed acceptance in
[PACKAGE_ACCEPTED.md](PACKAGE_ACCEPTED.md). It now omits a later one-line
coverage F1 repair; a corrected current wheel is separately accepted in [PACKAGE_CURRENT.md](PACKAGE_CURRENT.md). Neither receipt broadens the
scope of these retained-selection source-review tests.

## Validation and subsequent correction

The unchanged independent reproducer suite now passes:

```powershell
$env:HIVE_RESOURCE_FIXTURE='1'
$env:HIVE_RUNTIME_PROFILE='development'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTHONDONTWRITEBYTECODE='1'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_selection_recheck.py
```

**10 passed in 113.46 seconds**, exit 0. This includes all seven original
retained-substitution failures plus STOP/restart, pending-report authority and
later-method override. No original assertion was weakened or marked xfail.

That 10-pass run used the original repair hashes below; it is not the final
source acceptance. Four initial parent regressions covered index deletion,
duplication, reordering and interrupted admission rollback.

The intermediate broader command over `tests/test_pantheon_selection_bridge.py`,
`tests/test_selection_pipeline.py`, `tests/test_pantheon_cli_surface.py` and
`tests/test_pantheon_selection_history.py` returned **52 passed, 1 failed in
418.09s**. Its retained log is `selection-repair-regression-pytest.txt`. The
failure exposed repeated observations of an already-completed job returning
null cost. The final repair permits those observations with an exact zero
incremental execution cost while preserving attempt order and cumulative cost
authentication. This failed run is retained, not relabelled as final success.

The fresh reviewer also reproduced a P2 race: a comparison could close between
ingest's unlocked reads and its writer transaction, allowing a late report to
commit. Final admission now re-reads `run_events.to_state` **inside the writer
lock**, requiring ADMITTED/RUNNING before appending report history/index.

The parent's targeted rerun of the prior failure plus five history tests
returned **6 passed in 74.64s**, logged in
`selection-repair-targeted-pytest.txt`. Fresh Claude Sonnet 5.5 review then
returned **21 passed in 282.64s**, no failures, skips or xfails, with final
source hashes identical before and after the run. See
`SELECTION_REPAIR_RECHECK.md` for the exact command, unchanged original
reproducer, four additional reviewer cases and scoped acceptance. These runs
overlap and must not be added into a total.

The P1/P2 retained-authentication, effort, race and isolated-layout fixture
findings are closed for this bounded synthetic source scope. Three P3 notes
remain: possible error after a legitimate commit; unproven non-monotonic active
time under concurrent runners; and dependence on the trusted owner journal for
historical status. No concurrent-process qualification was performed. This is
neither real-wheel acceptance nor natural-learning acceptance.

## Original repair snapshot (historical)

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_selection_bridge.py` | `ccb8bae1501c8f6447946025ded8d5938c785a6768746d7dc7eb0267a7fb39d1` |
| `src/hive/selection_pipeline.py` | `8d1310076a1335430269f5eedf3ab54e023fa2dafcea7ed10577d91349709772` |
| `tests/test_pantheon_selection_bridge.py` | `bff4f8d00bee72a9f346e325667acf7b51a862f509679aead04dbb3211ab5f1c` |
| `tests/test_pantheon_selection_history.py` | `de306c0d74fa73b51dd55370ea87f697847202e902813f1c5be2132301ede0b6` |

## Final independently rechecked snapshot

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_selection_bridge.py` | `18fa1c7182851b417cad5c225b8d25b5ae08c0871dba5ef362544e4fb5a0c258` |
| `src/hive/selection_pipeline.py` | `db33926faeb7661a27ae2a33c95c0be52d2753db8140f5617636302e9bb8e802` |
| `tests/test_pantheon_selection_bridge.py` | `bff4f8d00bee72a9f346e325667acf7b51a862f509679aead04dbb3211ab5f1c` |
| `tests/test_pantheon_selection_history.py` | `3325f00bcf554cf2bfdcafe7921faac1f312b5accecf9f0b18ab9e2df4d4dcfa` |
| `tests/test_pantheon_selection_recheck.py` (unchanged original reproducer) | `856ef489973c4e9482fc6ecf2dc90671bc1b22121cf68af8cb706a6d987b10e8` |

S05, policy, work-order executor and CLI bytes were not changed by this repair.
Source snapshots from before it remain historical, not migrated or relabelled.
Checks used disposable public synthetic Stores, no canonical Store, network,
inference, model/service changes, Git mutations or deployment. The existing
same-user Store owner trust boundary remains; this does not defend against
arbitrary replacement of the entire journal and filesystem. Qualification and
natural learning acceptance remain UNKNOWN/unverified.


## Subsequent installed-package evidence

[PACKAGE_CURRENT.md](PACKAGE_CURRENT.md) accepts current corrected wheel
`57a2eab03f77f337292a2d8d3204285ac997db450f52bf74b8febc745f0aa36c`
on 48 real installed subprocesses: 46 workflow checks plus two identity/F1
processes, all expected zero, eight passed blocks, first attempt pass. The
retained-selection fixture activation, disjoint reuse, replay and rollback pass
on that installed package. The 214-entry source manifest is identical before
and after; the source remains dirty and installed Git identity remains null.

Coverage's separate one-line deep-copy repair passes the coordinator's 218
cases. [COVERAGE_FINAL_RECHECK.md](COVERAGE_FINAL_RECHECK.md) passes the unchanged
original F1 source case (1 passed), confirms the installed true/true detachment
probe and preserves the old venv's false/false negative control. These counts
remain separate from selection's 21-pass independent acceptance.

Historical wheel5843 and its 46-process as-of acceptance lack F1 and remain
unchanged; wheel3687 and `PACKAGE_FINAL.md` remain HOLD. The three selection P3
concurrency/trust limits still apply. Bounded engineering build gates are
closed; capability qualification, natural learning, whole-v4 acceptance and
concurrent-process qualification remain unproven.
