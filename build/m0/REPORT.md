# M0 DEMONSTRATED MECHANISM - not discovery, not benefit

Offline, deterministic, 0 model calls, 0 network calls. Docker runs: 4. Wall: 6.5s.

| step | result |
|---|---|
| P0 root | 862f34e940f1 (identity, lineage root) |
| valid ['scrub_delete', 'scrub_lowercase'] | 5e9a68911d72 ACCEPTED, T1 PASS on container |
| fails oracle ['scrub_lowercase'] | a4d572a70af1 REJECTED, retained |
| refused before execution | unknown primitive, 4 steps, duplicate digest (3 artifacts) |
| FR-9 | data_rule label on generated source -> backend `container` |
| tampered / stale receipt | rejected (2 / 2 problems) |
| restart (new pid 60992) | lineage verified, pins intact, selection resolved to 5e9a68911d72 |
| T2 (unseen input) after restart | PASS through container |
| rollback | selection -> P0; P0 output == T2 input (identity), history = select, rollback |

Selection lives only under `experiment/m0/`; no production/P0/P2 key was written. M0 is mechanism only; M1 (one verified new effect) is not claimed.
