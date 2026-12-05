# Independent maintenance resumption

PASS: the canonical `supervisor/maintenance/13/history` entry exactly equals the original P16 yielded maintenance object saved in `idle-yield-20261204/idle-yield.json`. The same ordinal subsequently finished COMPLETE, in 21.420 seconds, and `supervisor/maint` advanced to n=13. The recorded work includes an INTERRUPTED improvement and an AWAITING_CHECK visual unit; COMPLETE is cycle completion, not an improvement success.

The observed supervisor instance is PID 26460 with its start token; its live status reports 13 maintenance runs. The cycle record has no owner or PID field, so the instance record and temporal ordering corroborate normal-service attribution rather than cryptographically binding that particular cycle to the instance. The current source fences start and final writes by instance owner. The independent temporary-store behavioral oracle passed repeated yield, transaction rollback, restart durability, and interrupted owner fencing; these are fixture checks, separate from the actual saved cycle.

Source job `sj-721dc158e657` FAILED after three model calls. Its first independent check rejected loss of exact history, and its second and third candidates failed with syntax and indentation errors. Re-running the independent checker against the final candidate reproduced `IndentationError`. There is no delivery and no forward/rollback patch to verify. No real model or service action was performed during this review.

See `independent-maintenance-resume.json` for the captured records, original receipt hash, cadence and limitations.
