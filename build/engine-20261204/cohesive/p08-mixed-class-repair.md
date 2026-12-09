# P08 mixed-class coverage repair (Sonnet lane)

Root proof (first command, cwd C:/hive-work/cmp): toplevel `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Reservation `dk-62d21e5abd16` read-only before writes: RESERVED, pid 38048 alive, `_start_token` == `134409963067554557`.
Worker: Claude Sonnet 5.5 (`claude-sonnet-5-5`), T3/Claude Code harness; native token/cache/subscription usage **unknown**. Edited only `src/hive/outcome_learning.py`, `tests/test_outcome_learning.py` and this report. No delegates, models, native, canonical mutation, evaluator/TV reads.

## Bug and fix
`coverage.task_evidence_classes` was keyed by each record's `task_evidence_class.value`, which is `None` for unknown tasks and a string for restricted ones. A collection mixing controlled/synthetic/unknown records therefore had mixed `None`/`str` dict keys and `document_sha256` (`json.dumps(sort_keys=True)`) raised `TypeError: '<' not supported between 'str' and 'NoneType'`.
Fix: the coverage count is now built with string keys only (`value or "unknown"`, constant `UNKNOWN_COVERAGE_KEY`). Per-record `task_evidence_class` is untouched (`value: null` + `unknown_reason`), as are `evidence_class`, restriction rules (hash-backed, restrict-only, label-neutral) and every earlier fix incl. the effort repair. The one existing assertion that expected `{None: 2}` now expects `{"unknown": 2}`.

## Checks
- Wrapper `mixed-class-repair`: receipt `p08-mixed-class-repair-c192309b.json`, exit **0**, **30 passed** (29 prior + 1 new), `same_source: true`, 64 MiB declared / 1151487 B measured, lease `dk-9402835c8162` RELEASED. No failed run this turn.
- New regression `test_mixed_controlled_synthetic_and_unknown_records_serialise_with_a_stable_digest`: controlled + synthetic (both hash-backed via canonical declaration artifacts) + unknown source and work-order records; asserts coverage `{"controlled":1,"synthetic":1,"unknown":2}` with only string keys, `json.dumps(..., sort_keys=True)` succeeds, digest stable across two collects and equal to the recomputed `_sha`, per-record unknown stays null + reason, `evidence_class` values, and outcomes identical to the unannotated collect (label-neutral, no rejections).
- Actual read-only verification (no export written): `collect` over the 36 requested ids of `p08-grounded-outcomes-initial.json` with the proposed `p08-outcome-annotations.json`: no exception, 36 collected, `task_evidence_classes` `{controlled: 11, synthetic: 1, unknown: 24}`, 0 annotation rejections, digest `c24d9c26…` identical across two runs, 16 composition gateway calls measured, effort 17 complete / 19 incomplete.
- Owned-file sha256: `src/hive/outcome_learning.py` `82dda0abe0824c03ed0e1ff3af0d691cec042b40ab35d925542c5d435b310426`; `tests/test_outcome_learning.py` `2dbf8673d8fb9cee3e34503365164c142c0350a05c0702246e1d98be7ca31abd` (before: `ac2fddd0…`, `c7d84d64…`). `executable_skills.py`/`skill_specialist.py` untouched.

## Limits
Coverage key `"unknown"` could collide only with a restriction literally named `unknown`, which the restriction set does not allow. Root integration rerun belongs to the root; ownership of the two files is released on completion.
