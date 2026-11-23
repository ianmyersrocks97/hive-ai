# Superseded

This E_run (commit 2832fbb) is superseded by `build/v04x/E_run2/` (commit 89a1118).
Its receipt reports `network_requests: 4`, but the compare step made 9 (5 uncounted lazy fetches outside the
hermetic git environment; FINAL_REVIEW #1). The decision (C1 REJECT_NO_GAIN, 5/7 vs 5/7) is unchanged in E_run2,
which makes 4 requests = 4 packs. Kept as evidence of the defect; do not cite its cost line.
