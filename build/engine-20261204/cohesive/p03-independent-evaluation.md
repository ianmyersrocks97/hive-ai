# P03 independent evaluation (cohesive-p03-r1.1)

**Aggregate verdict: PASS.** Frozen candidate held, nothing debugged or edited.

| Item | Result |
|---|---|
| Repo | C:/hive-work/cmp, branch build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87 (dirty P02/P03 as authorised) |
| Candidate | job sj-0ca26f96a515, invocation 75b7b4adf1b047efb19cf0c39113d072, repo root D:/hive-jobs/sj-0ca26f96a515/work, pinned base ce512f7b |
| supervisor.py (work) | ef107a40120e1dd218db325600025c7f928d9fb9e9c1cfe18e161790778a1805 |
| supervisor.py (deliver/final/src/hive/) | ef107a40120e1dd218db325600025c7f928d9fb9e9c1cfe18e161790778a1805 (identical; layout verified, manifest lists same hash) |
| Held checker `check_p03_history.py` | sha d8877a52...c0f15 verified before and after |
| `inputs.json` | sha 975de2a8...2208 verified before and after |
| Original checker | sha cce8a5c2...17e0 verified before and after |

## Fresh score (separate from historical baseline)
- Held evaluator, `--supervisor-file` deliver/final copy: exit 0, 4/4 cases, native_calls 0, canonical_store_writes 0.
- Held evaluator, work repo default: exit 0, 4/4.
- Original immutable checker (includes only-`_maintenance` source boundary): exit 0, 3/3.
- Coverage types (named, no private values):
  1. exact preservation of pre-existing persisted prior records, including unknown fields
  2. repeated slot reuse with cadence and later completion/failure
  3. injected write-failure sweep over the replacement transaction (whole-store rollback)
  4. owner fencing before and during the unit, plus rerun after the lease is restored
- Historical (not re-scored): pinned defective base failed 3 of 4 held cases, exit 1.

## Disk admission
Canonical `hive.disk_admission` (C:/hive-work/cmp/src), Store C:/hive-work/demo/c5d, reservation `dk-d5771a97b653`, admitted before any temp or output: 16 MiB private tmp + 4 MiB public report + 4 MiB canonical metadata = 25,165,824 B on C:. Free at admission 974,684,160 B, other held 50,331,648 B, reserve 536,870,912 B, available 387,481,600 B. Held until every child exited; release outcome `ok`, state `RELEASED`. Private tmp wrote 2,018 B; free C: afterwards 974,393,344 B. PYTHONDONTWRITEBYTECODE=1, no `-I`, zero `__pycache__` created in the candidate tree.

## Attribution
Claude Code / T3 Code, claude-sonnet-5-5, observable effort low, usage unknown, $0 extra. Route hooks showed keyword-default confidence 0.3 and heuristic Opus 0.893; Sonnet chosen by the parent for a bounded deterministic check, not learned-routing evidence.

Privacy: aggregate counts, type names, exit codes, hashes and disk receipts only. Private output stays in C:/hive-work/evaluators/cohesive-p03-r1/tmp. No TV evaluator read. No canonical job/control/model writes beyond the disk admission record.
