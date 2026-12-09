# Recovery review — 2026-12-04

Target: `C:/hive-work/cmp`, `build/prototype`, base `e6c19f1`; isolated pytest stores only. No canonical campaign store modified.

- Claim race: initial job inspection was outside the claim transaction; an intervening worker could finish and clear its lease before a second worker reset VERIFIED to RUNNING. Claim now checks eligible state and live ownership under the transaction and returns the winning record on a lost race.
- Provenance race: route and workflow evidence was committed before VERIFIED. A crash or failure before the terminal transition could leave successful evidence attached to a RUNNING or BLOCKED origin. Evidence, terminal record, and composition update now share the terminal SQLite transaction.
- Regression: `PYTHONPATH=C:/hive-work/cmp/src python -m pytest tests/test_campaign_recovery.py tests/test_work_orders.py tests/test_compositions.py -q` — 31 passed. Isolated tests simulate a competing completed claim and a failure inside the terminal transaction after evidence writes.

Running processes need a controlled restart to load the modified source. Existing historical evidence was not audited or repaired; the changes prevent new occurrences.
