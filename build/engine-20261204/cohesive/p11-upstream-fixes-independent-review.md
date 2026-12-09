# P11 U1/U2 fixes: independent re-review

**PASS_SCOPED_READY_FOR_ROOT_INTEGRATION. U1 and U2 are closed on the pinned module and exact proposed two-hunk parent hook. No remaining U1/U2 code blocker was found.** This is a source/evidence reconciliation, not an independently executed test pass or a live-supervisor qualification. No integration, registration, test, model, torch, network, native probe, scratch write or other worker operation was performed.

Target: C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87, proved by the first shell command. AGENTS.md was read. Ownership is only this new Markdown and sibling JSON. The prior independent review remains byte-unchanged.

## U1 ? CLOSED

In upstream_learning.py:245, _blocked opens the existing Store, freshly reads pause/stop/STOP-file/maintenance_hold and foreground queue state, and closes it. run_watch constructs that gate once as a callable, not a captured result. All four _fail call sites receive it, including registration, retrieval, unexpected and recording failures. _fail's sole state/ordinal persistence at line 295 and _record's observation/action/claim/state persistence at line 402 both use _reserved(..., gate).

_reserved:254 checks the gate immediately before disk reservation and again after reservation before invoking the write. _Yield is handled as did_work=False/yielded=True; suppressed failures do not mark the ordinal. A refusal/error in failure retention remains visible without aborting the parent. No substituted always-false gate was found in the fixed write paths. The lambda: False at line 311 is the existing no-context operator fallback; the supervisor path supplies its queue callable. The always-false failure gate appears only in the retained deliberate mutant.

The meaningful retained cases cover four failure classes against four arriving controls (16), four no-hold controls, success/failure cancellation after reservation (2), and a fixture Supervisor yielding without advancing its ordinal. Removing the failure gate, pre-reservation gate or post-reservation gate produces respectively 18, 16 and 2 failures in the author logs.

Accounting qualification: an already-present gate makes no new reservation. A gate arriving after reservation leaves the reservation record RELEASED/cancelled while suppressing watch/state/ordinal/claim/action/artifact writes. The author's blanket ?no accounting write? prose and _Yield docstring are too broad for that second case. The implementation and test explicitly preserve cancellation accounting; that wording does not reopen U1.

## U2 ? CLOSED on the exact proposed hook

The fixes JSON's hook.patch equals the test PATCH after static resolution of the named literal anchors. Each anchor occurs exactly once in the current, unchanged maintenance.py. Applying those strings in memory parses successfully; no hook was applied to disk and no patched module was executed by this reviewer.

Hunk 1 places find_spec, import and units enumeration inside one try. Any exception creates a visible upstream_inspect unit. Hunk 2 handles that sentinel locally without importing the failed module again, and guards import/dispatch for ordinary upstream units. Both error paths retain base did_work=False and continue to later ordinary units. did_work=True still returns the successful unit; yielded still returns None. No hold/foreground override is introduced.

The retained tests make the optional module findable but fail every import, verify later consolidate_episode work and surfaced learning_status, verify the no-later-work error result, and show the old dispatch raises and prevents later work. A good import followed by RuntimeError in run_unit also permits later work. Thus these are discriminating counterexamples to U2, not an unconditional all-pass assertion. Source inspection covers the guarded find_spec and enumeration exceptions; the retained dedicated negative case injects import failure.

## Retained evidence and its exact binding

These are author results, inspected without rerunning:

| Log | Retained result | Reservation |
|---|---|---|
| 40-final-focused.log | 42 passed, 8.74s, exit 0 | dk-679bd6acb61d |
| 30-neighbors.log | 234 passed, 54.73s, exit 0 | dk-4fdfbd712869 |
| 41-neighbors-da-rl.log | 39 passed, 16.31s, exit 0 | dk-5cf36407c123 |
| 20-mut-baseline.log | 42 passed | dk-a3ae2c2ef1f9 |
| 21-prefix-module-red.log | 19 failed / 23 passed, exit 1 | dk-f21871d3d754 |

All eight named mutants fail as intended: U1 failure/post-reserve/pre-reserve gates 18/2/16; dedup 6; origin discriminator 1; isolation 6; interface 1; due ordinal 1. The old-dispatch negative case is in the 42-case suite. The scratch runner selects the scratch module through pytest pythonpath while using the repository test file. Pre-fix copies match their original pins. No reviewer execution or probe was needed.

There are 18 retained logs; the fixes JSON lists 14 hashes. Thirteen of those 14 match the entire current file. The exception is 01-hold-proofs.log: JSON pins 3e89cd7cd5c423165a29b35512671282fc41178fea8cce6252b73c0b836f7c1e, exactly the SHA256 of its first 807 bytes. The current 1,143-byte file is 5f0b1cc20c0d635d9eec7e779543bf30ff0e7eee5da61c6ed9feabb1060f7727; the 336-byte suffix contains appended hold proofs and batches 6/7. This is a verified prefix binding, not a whole-file match. Logs 40/41/42/43 are outside that original JSON hash map; this review hashes all 18 explicitly. The author's ?18 logs, hashed in 43/the JSON? wording overstates that map. These provenance qualifications do not invalidate the fixed-code closure.

42-final-hashes.log records the exact final module, test, hook-JSON and unchanged input pins. The final focused source includes hook-equals-report checking, and current hook/test equality was independently derived here. Logs and receipts support the author's run history; they are not independent process attestation.

Fresh canonical read-only reconciliation finds all 15 listed author reservations RELEASED/ok, including two baseline reservations (only the later baseline log is retained at that filename). Outcome ok is disk settlement, not a claim that intentional-red tests passed. Several final receipts have observed_growth=null; no measured scratch-growth bound is inferred. Every canonical read used executable_skills.ReadOnlyStore with explicit finally-close.

## Preserved basis and launch conditions

The fix diff changes only gating/plumbing around the existing writes. Seven-field identity basis, action dedup, raw-byte retention, origin discrimination and numbered-cycle logic are unchanged. Re-deriving the legacy basis from its first retained observation gives 10c2493a74ad49b822e542fe84c9ba9b9fe7f10ddf1d4c0dd576cc9b35070908, matching the canonical head. That head still has action 4e26533a925d51d368f69a76a18910391026560f97a48feddcf4cae5e9bf6939, claim version 1 and two observations. upstream/watches and the watch state are absent: this review does not claim registration or recurrence.

Root may integrate the exact corrected hook after checking the pinned maintenance base and unique anchors. Before a real supervisor cycle:

1. Record the integrated maintenance bytes and use the real existing supervisor queue/control context. Honor foreground work, pause/stop/STOP and maintenance_hold; do not override gates to force the watch.
2. Explicitly register the intended immutable watch under root admission covering its canonical spec artifact/index/database writes. register() does not obtain its own disk reservation.
3. Use the existing admitted canonical root. status()/units() instantiate writable Store, so they are not read-only monitoring APIs and may initialize a missing root. Readback by a reviewer must continue through ReadOnlyStore.
4. Let the existing supervisor cadence and normal admission select work; retain actual source/release raw-byte digests, installed identity, action/claim dedup, write reservation settlement and supervisor owner/token/maintenance-number provenance. An unchanged seven-field basis must reuse the incumbent action/claim.
5. Distinguish an operator call, idle command, one supervised step and observed continuing recurrence. No live cycle, external retrieval or installed identity subprocess was run in this review. Capture the first real cycle before claiming live integration, and separate evidence is needed for continuing recurrence.

These are remaining integration/launch conditions, not new architecture requests. Real strict-loader missing/unexpected/incompatible-key qualification stays OPEN even if source bytes or a signature expose strict_adapter_check. No upgrade, schedule activation, general efficiency, model benefit or broader P10/P11 completion is established.

## Hashes and custody

| Input | SHA256 before = after |
|---|---|
| upstream_learning.py | db9649e46e3ec9128faafb2f4abad548767b83875d0a37960223f7a493916759 |
| test_upstream_learning.py | 64abf01d4105a785d4cf14f4e9950a22583dfff6f05c49c64c72d66cd48b5ed0 |
| maintenance.py | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| fixes JSON | 3fd802efd2444e566bba8c2c616011644016e2d19e0f99a707596a3714ad8987 |
| frozen adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| frozen adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |

The sibling JSON records exact before/after digests for all inspected pinned inputs, prior reports, backups and 18 logs, plus fresh canonical readback and separate pre-write hold proofs. Both new report writes require dk-bb2e4055a3ec RESERVED, pid 21792, token 134410452943140077 equal to a fresh storage._start_token(21792). No shared source or canonical record was changed.

Routing: user supplied tester .95 / Sonnet .698 / complexity .521 as advisory heuristics. Existing Codex review session reused, authorized route gpt-6.1-sol high; provider-side routing identity was not independently introspected. No delegate, separate model call or additional spend; subscription $0 extra. Native token/cache usage is unavailable.
