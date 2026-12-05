# Prompt 01 storage policy and coverage

The accounting authority remains the existing canonical resource Store. Disk
records are additive `resources/disk-*` keys, under the same SQLite transaction
as model-resource mutations. No competing queue, service or database is added.
Fixture accounting uses only its explicitly isolated Store.

Admission on each physical volume is `incremental demand <= current available
bytes - other unsettled reservations - 512 MiB reserve`. Volume identity is
`st_dev` on the resolved existing ancestor, rather than a drive-letter label.
Every required volume must fit. Refusals name the current demand, free space,
other holders, reserve and shortfall. Automatic queue wake rereads all current
holds; release alone can wake a job even when free space does not increase.

Growth is observed with bounded, complete directory measurements outside the
accounting write lock. A partial or inaccessible measurement is unknown. Full
unsettled demand stays reserved until the writer finishes. Logical growth does
not prove new allocated bytes: a rename, sparse file, newly readable folder or
unrelated writer can otherwise create fictitious capacity. This conservative
policy can double-charge in-flight growth. It is an admission estimate, not an
OS quota or protection against arbitrary unrelated processes consuming disk.

Two operations cannot claim overlapping observed paths. Shared Store metadata
and checkpoint destinations explicitly use `observe_growth:false`, retain their
full demand, and cannot borrow another operation's writes. Re-entry requires
identical demands. A dead owner is UNCERTAIN even when the same operation returns;
PID plus process start token is checked. Unknown native outcomes remain held.

After checking the actual writer/process tree has stopped, the operator can use
`hive --store <store> work disk-release <rid> --authority <operator> --evidence <proof>`.
This records the evidence and does not kill processes or delete files. Never use
only a dead parent PID or a cancellation request as that proof. The normal owner
settles known completed work without an operator action.

Current integrated consumers:

| Consumer | Reserved destination and estimate |
|---|---|
| Source jobs | Job-local build/temp/output: minimum 64 MiB plus pinned archive, extracted/original/delivery copies, file overhead and declared asset sizes. `limits.disk_bytes` raises this floor. Canonical Store additionally reserves 8 MiB on its own volume. Explicit absolute temp overrides receive separate demands. |
| Ordered tools/compositions, including Blender | All remaining attempts reserve input-copy allowance plus 4 MiB per built-in attempt or 64 MiB per native attempt, with 8 MiB shared evidence overhead. `disk_bytes` raises the estimate. Child temp paths are job-local. Admission precedes model selection and execution. |
| Existing skill ranker | Serialized dataset estimate plus 256 KiB checkpoint/receipt margin before training. Existing local-training lease is preserved and settled if disk refuses. |
| Adapter plan | Dataset/export estimate before dataset or plan persistence. No actual adapter trainer is enabled by this gate. |

All estimates are documented allowances, not measured Android/Blender peak
working sets. Large native builds and external caches require qualified larger
demands. Docker/image-store acquisition, other historical direct writers and
future model-weight training are not certified covered by this change; add
their actual storage locations before those paths are exercised in later prompts.

Placement uses `HIVE_DISK_ALT_ROOTS` only for eligible new source output. A fixed
contract workdir, `HIVE_SOURCE_ROOT`, existing job data, canonical Store and
evidence paths stay put. Alternate placement is off by default. The alternate
volume and original Store volume must both pass. No files are reclaimed.

Review lineage: the first Opus review correctly rejected the initial candidate.
Its F1–F10 findings remain in `p01-disk-review.md`; that receipt is not acceptance
of the corrected bytes. The fresh final review and focused/e2e receipts provide
the candidate-specific evidence. Pre-existing resident-trial `TimedOut.pol`
failure and unresolved historical G2 cause are carried forward separately.
