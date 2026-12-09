# P03 exposed source-repair packet

Requirement `hive-cohesive-20261204-r1`. This is development material and a
runtime repair objective, not a prewritten implementation or fresh evaluation.

The source job must pin `ce512f7b753b9b71bde61d92e40cc2f56b198d8b` and use the
retained contract/checker in [P01_BINDINGS.md](P01_BINDINGS.md). The current
checkout already has an independently authored fix; neither that implementation
nor the private evaluator is input to the runtime repair. Do not change current
source to reproduce the bug.

## Reproduced failure and causal change

[Baseline reproduction](p03-baseline-reproduction.json) ran the unchanged checker
against a source/config archive of the defective base. The source-boundary check
passed; repeated yields lost the earlier exact YIELDED record, and replacing an
interrupted run lost the exact earlier MAINTENANCE record. It ran real isolated
Store transactions with model/service seams and made no model calls.

The historical GPT proposals first made no change, then called nonexistent
`Store.append`, then replaced one history value with another. Ornith first
saved one old object at a history key but overwrote it on later reuse, then
changed completion/cadence handling, and finally returned a truncated reply.
These are failures of API knowledge, history retention and behavioral repair;
syntactically valid JSON/Python is insufficient. Original logs, request IDs and
gateway model identities are hashed in the reproduction receipt and remain intact.

The new method is actual harness read/edit/check: read the pinned `_maintenance`
region plus the pinned `Store.get`/`Store.set` and existing transaction helper;
understand those APIs before editing. Use the unchanged executable checker as
feedback in the owned candidate. Preserve every previous stored object before
the slot replacement under the same owner fence and transaction. Do not repair
the history by saving a different newly constructed object at completion. Do
not change the checker, unrelated source, cadence, model/service behavior or
allowed-file scope. Any further failed attempt must add new evidence or change
the implementation/hypothesis rather than resend unchanged instructions.

## Delivery and evaluation boundary

The ordinary HIVE source job owns preparation, allowlisted apply, checks,
`change.patch`, `rollback.patch`, exact output registration and outcome. Native
harness sessions have one owner. A host callback bridge, if required for a
T3-owned route, must be labeled explicitly and retain the native task/session/
turn/cursor references; it is not an automatic direct API connection.

Freeze the resulting candidate and patch hashes before the independent held
source evaluator runs. The separate TV-shell reservation is unrelated and must
remain unread. Once any held source case is disclosed for repair, mark that
case exposed; never keep calling it fresh. Record native tool-use and actual
provider/model/usage evidence, including failures, separately from manually
authored developer changes. A small successful cohort is not a general coding
success-rate estimate.
