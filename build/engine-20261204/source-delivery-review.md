# Source delivery byte preservation

Reproduction: on temporary copies of `C:/hive-jobs/sj-4a87fbde3c5d` original/work `src/hive/local_profile.py`, `git -c core.autocrlf=true apply` succeeded but rewrote 45 LF lines as CRLF, breaking final SHA. `git -c core.autocrlf=false apply` reproduced final LF bytes; forward and rollback also preserved CRLF in a separate fixture.

The delivery verifier and stacked base-patch application now use the explicit byte-preserving Git setting; README records matching apply and rollback commands. Original job and canonical store were not modified. A fresh `_deliver` using only copied real job files passed forward and rollback checks and reproduced the exact final bytes. Regression: `PYTHONPATH=C:/hive-work/cmp/src python -m pytest tests/test_source_delivery_paths.py tests/test_source_workflow.py -q` — 11 passed.
