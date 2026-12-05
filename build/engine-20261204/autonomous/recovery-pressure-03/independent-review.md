# Independent recovery pressure review

PASS for the three staging fixture jobs. A read-only canonical SQLite snapshot exactly matched the saved records. Worker PID 29052 and its creation token match the first canonical claim; recovery worker 3036 and its token match the second. The killed-worker job ended BLOCKED with one retained attempt and its partial candidate still present (SHA-256 `573f62ad0ce4fcf17c3594c6a31abb72bc96683d8768ee00036af30197da6d03`). No duplicate attempt was recorded.

The hung worker PID 2448 had one attempt, ended BLOCKED and retained its partial candidate (SHA-256 `1c65e0710b5a06cc3e06cc7237f0396a0e0f260be69da3f276ea46395e4845e4`). Follow-up PID 9660 completed its single fixture audit VERIFIED; accepted output manifest hashes match. All three terminal job leases are cleared. Each saved worker PID and start token matches its respective canonical claim.

All four original process identities were absent when independently checked; an independent point-in-time Windows process query found no matching recovery adapter. The event span is 3.499 seconds from wall-clock event timestamps. Point-in-time checks do not establish continuous historical descendant tracing. These are injected staging fixtures, not real-site deliveries, model inference or a HIVE service restart.
