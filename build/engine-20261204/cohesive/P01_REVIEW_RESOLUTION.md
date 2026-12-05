# P01 independent review and coordinator resolution

Both Opus reviews remain unchanged. The first rejected the original source-only
candidate with F1–F10; the second accepted the corrected accounting core but
rejected three consumer regressions, A1–A3. Neither historical verdict is being
presented as an independent approval of the final changed bytes.

Coordinator fixes after the second review:

| Finding | Resolution and behavioral evidence |
|---|---|
| A1: ordinary adapter errors strand retries | A normal nonzero exit or malformed verifier result settles known disk use as error and follows the existing repair loop. Guard-attachment failure, failed guard close, unconfirmed process exit and explicit outcome-unknown remain AdapterInterrupted and held. `test_disk_consumers.py` exercises a real subprocess failing then succeeding, a malformed verifier then succeeding, and both uncertain-cleanup cases. |
| A2: source model-lease wait strands disk | Resource/model refusal releases the disk hold because no native disk writer is running. The actual source gateway refusal is injected before a real loopback-stub continuation; the same job then delivers without manual disk release. This is fixture mechanism evidence, not real inference. |
| A3: hidden input metadata blocks size estimation | Estimate uses the same bounded manifest as submission. A real input with 10,001 excluded `.git/objects` files completes its normal audit/preview path. |
| Coordinator follow-up: reused workflow drops a declared peak | Retained workflows keep the largest explicit disk requirement and pass it to reused jobs. A low-headroom repeat is refused at that declared amount. |
| Reporting correction | Multiple demand paths from one operation on the same volume count as one holder; their byte demands still sum. |

The original independent repros are preserved byte-for-byte in `review-repros/`.
They assert the old defects and are historical demonstrations, not tests that
should pass against the final candidate. Maintained inverted regressions live
under `tests/`. Root performs the narrow fixes and final acceptance instead of
creating another coding or review cycle for the same findings.

Remaining intentional boundaries are in [DISK_POLICY.md](DISK_POLICY.md):
conservative full holds until settlement, logical growth diagnostic only,
no OS quota, unmeasured native margins, Docker image storage and future model
weight training outside this gate's current consumers. The source job's generic
post-launch exception and external integrity failure retain uncertainty until
the writer is checked. The pre-existing `TimedOut.pol` resident-trial failure
and historical unresolved G2 cause remain separate work.

Final acceptance binds the later `p01-final-focused.xml`, ordinary CLI e2e report,
canonical restart/smoke and source-manifest receipt. The original 139-case run
and one corrected assertion are superseded where runtime source changed.
