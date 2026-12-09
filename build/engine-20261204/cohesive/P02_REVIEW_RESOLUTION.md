# P02 independent review resolution ? coordinator candidate

Status: implementation and fixture regressions checked; canonical acceptance pending. No P02 acceptance is claimed here.

The full Sonnet review is preserved in `p02-independent-review.md`, with actual route in `p02-independent-review-identity.json`. Coordinator now owns all released P02 source files and P03 integration. Historical worker digests are retained; current source is bound by each later check receipt.

| Finding | Resolution and evidence |
|---|---|
| Late controls regress VERIFIED | Control transaction rejects terminal accepted orders; stale request retained as evidence. Exact-record regression passes. |
| Missing launch identity remains PREPARED | Registration CAS abandons a launch with no registered runner when submitter is dead or grace elapsed. Late runner refuses. Its disk hold remains charged: CAS proves no native effect, not all possible refusal writers stopped. Explicit writer evidence remains required to release an unknown hold. |
| EXITED before disk settlement | Body wait polls for release/held evidence before Mind re-admission. Regression covers the interleaving. |
| Stale control TOCTOU | Recompute revision, invocation and matching pause intent inside the transaction. Cancel targets the Body invocation in that same transaction. |
| Cancel/deadline outcome unknown | Deliberately conservative for unknown effects under DISK_POLICY. Request, acknowledgement and confirmed exit are separate fields; unconfirmed exit is UNKNOWN, not EXITED. Unknown effect retains disk. This is not described as a successful release. |
| Earlier requirement accepted after amendment | Preserve superseded result as evidence, interrupt attempt and block without advancing cursor. |
| Ordinary settle frees coding harness | Ordinary non-unknown settle refuses coding_harness; completion-aware settle_harness/reconcile_harness own release. |
| Finally owner-transfer race | Catch only the admission refusal after observing ownership moved; do not mask a refusal while still owned. |
| Alleged double physical-holder count | Not reproduced: status.live contains RESERVED leases and physical_holds contains distinct UNKNOWN leases. No change based on this inference. |
| Weak readback | Production Blender recovery requires completed marker, exactly one native start and exact hashes of scene.blend and preview.png. Generic adapter readback is not newly qualified by the Blender evidence. |
| Noncanonical Store topology | Canonical c5d handoff is the acceptance target; other Stores fall back conservatively to Mind ownership. No general topology qualification claimed. |
| Acceptance helper false positives | Case A requires original Mind dead and same healthy runner/native identities immediately after replacement. Verification counts all attempts and requires exactly one; held-pause check compares actual before/after supervisor identities. |

Coordinator also routed composition writes through the captured owner/generation/revision fence and typed events; added the source initial event; made safe no-intent harness recovery retryable; and made actual reported multi-call usage idempotent per invocation. Missing dimensions remain unknown. Adapter UNKNOWN results keep their disk reservation.

Verification: `p02-test-review-fixes1.json` records 146 passing tests, unchanged source, and released real hold dk-694866ac540c. After conservative hold/exit and actual-call refinements, `p02-test-review-fixes2.json` has 50 passes and one stale bridge expectation of one call where the receipt reported four. The corrected expectation passes in `p02-test-bridge-usage-count.json`; runtime source did not change for that correction. Previous broad affected run had the pre-existing uncertain-send failure reproduced at untouched HEAD. It remains separate from these passes.

Fresh final integration review task 10325cc3-95f0-4c65-b19e-a94bd2ad65d1 was requested as claudeAgent/claude-opus-5-5, effort high. Ruflo hooks_route used keyword fallback (semantic score .38); hooks_model_route heuristically advised Opus at .653 confidence. Neither is strong prior route evidence. Actual executed identity must be read on completion. This review cannot substitute for native acceptance.

## Final Opus findings resolved and native acceptance

The final review completed as actual claudeAgent/claude-opus-5-5. Its full text and byte hashes remain in p02-final-integration-review.md and identity JSON. The three further findings were fixed before native acceptance: unexpected Mind-side Body plumbing errors retain a RUNNING recoverable attempt and unknown disk outcome; Popen/dispatch failure calls the registration-fenced abandon CAS; cancel/retry preserves a held pause until its matching resume. Regressions exercise a completed Body followed by acknowledgement Store failure without a second effect, failed launch, and pause/cancel/retry. The alleged double count was not reproduced: a GPU-concurrency2 regression with one physical unknown hold leaves one slot eligible.

Final exact-candidate run p02-test-final-review-repro.json has 49 passes; e2e-p02-1796447219065899300/receipt.json has two CLI journey passes. Real cases A/B/C and image inspection then passed at the same source aggregate; p02-acceptance-summary.json is coordinator ACCEPTED_SCOPED. All earlier pending/active statements are historical. No generic-adapter topology or full-suite acceptance is implied.
