# Independent source delivery and harness review

## GPT source delivery: PASS

`sj-5832959092e3` is DELIVERED. Its original `src/hive/local_profile.py` exactly matches Git revision `e6c19f1` (SHA-256 `f6bdaa08c3d5fd98a32f64d5d82b52e19b26d7eea7f7172a642ab230d13d0aac`); delivery file SHA-256 is `cd76b6298b3c03ef023214cb9b6ad12f18f760f2e08484e815a15dc85335dea2`. All delivery manifest hashes matched. In a temporary copy, `git -c core.autocrlf=false apply` applied `change.patch` and `rollback.patch`, reproducing the exact final and original bytes respectively. The independent `check_gpu_profile_source.py` passed all three synthetic free-memory samples against the delivered file.

The first proposal failed the independent check (incorrect unpacking); a second model proposal repaired it and the independent and compile checks passed. Canonical job history records the interrupted prepare and dead-owner recovery, generation 2, with prepare tries 2, two proposals and two calls total. Queue/end-to-end wall time includes interruption and scheduling, and is not a fair model-speed comparison.

## Pressure harness and report

The Windows liveness helper calls `storage._alive` and `_lease_alive`; Windows uses read-only OpenProcess/GetExitCodeProcess/GetProcessTimes, with process start token and conservative fallback. The `os.kill(pid, 0)` path is POSIX-only. Source lease heartbeat is read from the source job and work-order lease time from its lease, matching each implementation; unknown PIDs are reported as unknown. Four targeted safety/report tests passed, including a real owned child protected by a Windows `os.kill` trap and a reaped child. The report distinguishes DELIVERED and VERIFIED, deduplicates job summaries, labels gateway token totals supplemental, and keeps background maintenance separate. Timing uses recorded queue and history/receipt observations; do not equate interrupted queue wall with model time. The liveness and report review is bounded, not proof against every external process or every receipt schema.

## P16 incoming work: PASS; normal maintenance resumption unconfirmed

`wo-9714a446f526b018` reached VERIFIED in the normal supervisor path, with replay and zero model calls. Both output manifests match; ZIP CRC succeeds and its sole `index.html` exactly matches the frozen input snapshot. The audit reported missing references relative to that narrow snapshot; VERIFIED means the audit correctly reported them, not that the wider site has no missing links. The saved yield receipt records maintenance 13 yielded to the arriving job during an explicitly invoked idle cycle while the previous supervisor was dead. At review, the canonical maintenance 13 record remains YIELDED and 14/15 were absent. This does not prove normal-service maintenance subsequently resumed.
