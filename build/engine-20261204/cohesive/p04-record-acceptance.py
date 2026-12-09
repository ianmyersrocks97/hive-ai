"""Record the completed P04 evidence, without changing runtime source or executing work."""
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
ENGINE = OUT.parent
AGG = "f76604adc4c77456296812aec25e6544887893871ef213a2cba16923477a2175"
HEAD = "561aa33f0887cd6b1d135939e04327a4ba83fd87"
SNAP = "../autonomous/operational-snapshots/cohesive-p04-audit-1796491849412041500/snapshot.json"
SNAP_SHA = "db32c97e9446aa64328c461af68aa7e8757522cdffe17a7f960b05afee2fda79"
ZIP_SHA = "97ad628503bc0d86806ddc4dd8189bea70df788748b918abf42c295abf842f89"

def read(name): return json.loads((OUT / name).read_bytes())
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
def read_md(path): return path.read_bytes().decode("utf-8").replace("\r\n", "\n")
def write_md(path, text):
    old = path.read_bytes() if path.exists() else b""
    ending = "\r\n" if old.count(b"\r\n") > old.count(b"\n") / 2 else "\n"
    path.write_bytes(text.replace("\r\n", "\n").replace("\n", ending).encode("utf-8"))

from hive.storage import Store, _start_token
from hive import disk_admission as D
s = Store("C:/hive-work/demo/c5d")
try:
    admission = read("p04-report-admission.json")
    lease = s.get(D.REC + admission["rid"])
    assert lease["state"] == "RESERVED" and _start_token(lease["pid"]) == lease["token"]
    assert s.get("supervisor/control")["pause"]
finally:
    s.close()

manifest = read("p04-candidate-manifest-v4.json")
files = {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / "src/hive").rglob("*.py"))}
assert files == manifest["source_files"]
assert hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == AGG
assert sha(ROOT / "src/hive/console.html") == manifest["console_html_sha256"]
assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() == HEAD
assert subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip() == "build/prototype"
v3 = read("p04-candidate-manifest-v3.json")
source_delta = [p for p in files if files[p] != v3["source_files"].get(p)]
assert source_delta == ["src/hive/compositions.py"], source_delta
assert sha(OUT / SNAP) == SNAP_SHA
runtime = read("p04-runtime-verification.json")
surface = read("p04-surface-runtime.json")
review = read("p04-independent-runtime-review.json")
assert review["verdict"] == "PASS_SCOPED_RUNTIME" and review["addendum"]["verdict"] == "GAP_CLOSED_SCOPED"
assert surface["byte_equal_to_bound_input"] and surface["export"]["sha256"] == ZIP_SHA
assert runtime["totals"] == dict(requests=9, reported_input=8585, reported_output=1911)
assert runtime["attempts_per_tool"] == [1, 1]

runs = []
cases = {}
for name in ("p04-stable-60748f7a", "p04-resources-7e46f8ce", "p04-final-composition-077909b4"):
    r = read(name + ".json")
    assert r["exit"] == 0 and r["same_source"]
    counts = dict(passed=0, skipped=0, failed=0)
    for case in ET.parse(OUT / (name + ".xml")).getroot().iter("testcase"):
        status = "failed" if case.find("failure") is not None or case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
        counts[status] += 1
        cases[(case.get("classname"), case.get("name"))] = status
    runs.append(dict(receipt=name + ".json", xml=name + ".xml", counts=counts,
                     source="v4" if "final-composition" in name else "v3",
                     admitted_bytes=r["declared_bytes"], observed_logical_bytes=r["measured_bytes"],
                     reservation=r["disk_rid"], unchanged_during_run=True))
union = {k: list(cases.values()).count(k) for k in ("passed", "skipped", "failed")}
assert union == dict(passed=266, skipped=2, failed=0), union
e2e = read("p04-e2e-9bea028b.json")
assert e2e["exit"] == 0 and e2e["same_source"]
checks = dict(schema="hive-p04-final-checks-v1", source_aggregate_sha256=AGG, runs=runs,
              distinct_latest_test_cases=union,
              final_delta=dict(from_source=v3["source_aggregate_sha256"], changed_source=source_delta,
                               verification="Entire changed composition and context/deadline modules rerun: 19 passes at v4. Other tested source bytes identical to v3."),
              e2e=dict(receipt="p04-e2e-9bea028b.json", report="p04-e2e-9bea028b/report.json",
                       cases=2, passed=2, model_calls=0, source="v4", scope="Existing separate-process CLI journeys; tools-only trace unsupported by installed Tester Army0.21.1"),
              skips="Two Windows link-permission skips; never claimed exercised",
              prior_failures_preserved=["p04-integrated-a8bee9eb.json", "p04-fixes-9b4e4e54.json", "p04-revisions-intents-f8c339c1.json", "p04-e2e-3df211ba.json"],
              no_final_broad_suite_claim=True)
save("p04-final-checks.json", checks)

limits = [
    "Native T3 /side pre-generation HIVE interception and full A01/R1/R2 native-surface qualification remain open; CLI/HTTP substitute establishes only its own exercised scope.",
    "The original broad question was submitted during actual parent inference but its answer was rejected. The selected third, narrower answer was generated while the parent was held and is accepted only with its explicit correction.",
    "No simultaneous GPU execution, token-streaming timing, zero slowdown or broad resident-model answer-quality claim.",
    "OpenCode -s resume, generic two-harness semantic continuation and actual model-weight training remain open.",
    "Unknown side sends stay held without invocation-bound terminal completion proof. An idle server snapshot cannot release them; general operator recovery for that case remains unqualified.",
    "Artifact serving is manifest-only, 32MiB maximum, allowed-root and reparse checks; no browser visual or native T3 UI inspection was performed in P04.",
    "Side cache counters and subscription worker/reviewer usage are unknown. Completion token figures already include reasoning.",
    "Current context dispatch is bounded to the latest three amendments and four attached evidence entries; portable older context and compaction belong to P05.",
    "Held source evaluator inputs and reserved TV evaluation were not opened for implementation or repair."
]
matrix = dict(schema="hive-p04-route-coverage-v1", source_aggregate_sha256=AGG, scope="Local staging only",
    routes=[
        dict(route="canonical CLI and loopback HTTP", state="QUALIFIED_SCOPED",
             exercised=["actual work/source projections", "same canonical task reconnect", "manifest artifact read/export and hash/path refusal", "typed ask/status/pause/resume/cancel/steer/promote", "once-only promotion/retry and stale refusal"],
             controls="Projection reports native/emulated/unsupported; inflight local HTTP cancel is boundary-emulated discard",
             evidence=["p04-existing-surface-readback.json", "p04-surface-runtime.json", "p04-runtime-events.json", "p04-stale-promotion-check.json"],
             limits=["enqueue/new_task validation and idempotency covered by focused checks; not another runtime delivery", "No browser visual claim"]),
        dict(route="resident local side role", state="QUALIFIED_SCOPED", provider="local LM Studio", requested_model="openai/gpt-oss-20b", response_model="openai/gpt-oss-20b",
             calls=4, route_before_generation=True, laya="Unconfigured/unavailable; qualified resident fallback actually used after capability/scope filter",
             resource_policy="Same resident base, gpu_concurrency1; preserve parent lease, queue and interleave at safe boundaries; no load or swap",
             evidence=["p04-runtime-verification.json", "p04-runtime-events.json"], quality="Two interpretive answers rejected; third useful qualification distinction promoted with correction"),
        dict(route="T3 native surface A01", state="OPEN", observed="Actual parent thread host binding is provenance only",
             native_side_interception=False, hive_callable_delegate_endpoint=False, evidence=["p04-t3-host-observation.json"],
             next="Supported native hook/bridge required; use host callback and T3-owned sessions, never another execution owner"),
        dict(route="T3 coding and OpenCode", state="P03_SCOPES_PRESERVED", evidence=["p03-route-coverage.json"], limits=["OpenCode session resume unqualified", "Generic cross-harness semantic continuation belongs to P05"]),
        dict(route="ACP A05", state="UNEXERCISED_DEPENDENCY_OR_PROFILE_DISPOSITION", next="P05 must establish actual negotiation/stream/control/reconnect or precise justified conditional scope")
    ], limitations=limits)
save("p04-route-coverage.json", matrix)

evidence_names = [
 "p04-candidate-manifest-v4.json", "p04-ready.json", "p04-final-checks.json",
 "p04-independent-review-1.json", "p04-independent-review-2.json", "p04-independent-review-3.json", "p04-independent-review-4.json",
 "p04-independent-runtime-review.json", "p04-runtime-review-routing.json",
 "p04-handoff-input.json", "p04-handoff.order.json", "p04-runtime-submitted.json", "p04-runtime-restart.json",
 "p04-runtime-events.json", "p04-runtime-final-record.json", "p04-runtime-verification.json",
 "p04-side-answer-rejected.json", "p04-side-answer-rejected-v2.json", "p04-side-answer-review.json",
 "p04-stale-promotion-check.json", "p04-surface-runtime.json", "p04-existing-surface-readback.json",
 "p04-blocked-control-checks.json", "p04-route-coverage.json", "p04-t3-host-observation.json"
]
summary = dict(schema="hive-p04-acceptance-v1", requirement="hive-cohesive-20261204-r1", prompt="04", state="ACCEPTED_SCOPED",
    at=time.time(), source=dict(root=str(ROOT), branch="build/prototype", head=HEAD, aggregate_sha256=AGG,
        manifest="p04-candidate-manifest-v4.json", python_files=len(files), console_html_sha256=manifest["console_html_sha256"],
        changes_uncommitted=True, publication=False),
    acceptance="First usable composed R1/R2 behavior through canonical CLI/HTTP bridge. Full native T3 surface scope remains open.",
    main=dict(task_id="wo-530e2eece0b4e727", state="VERIFIED", requirement_revision=2,
        tools=["site.audit", "site.preview"], attempts_per_step=[1,1], export=surface["export"],
        zip_members=surface["zip_members"], exact_bound_input=True, accepted_upstream_effects_replayed=False,
        upstream=["P02 wo-0ab27e440c0e0a7d same-Body Blender recovery and accepted preview", "P03 sj-0ca26f96a515 ordinary runtime repair with forward/rollback patches"]),
    protocol=dict(held_pause_across_registered_restart=True, wrong_and_stale_resumes_refused=True,
        route_before_first_generation=True, deterministic_status_zero_calls=True,
        side_cancel=dict(task_id="sq-9b2f119563b11ac3", scope="inflight boundary-emulated discard", native_abort=False,
                        positive_late_completion=True, late_evidence_retained=True, adopted_result=None, lease="rl-f0999a341429"),
        selected_side=dict(task_id="sq-9bb1fc6db2897147", answer_sha256="c6d4c5b097b4986ea7bd8d755a367c6dfd4eb7ebfcd93e33eff1d6098a9df83e",
            context="Parent held during selected generation; narrower third question after two retained rejected answers",
            review="p04-side-answer-review.json", correction_required=True),
        promotion=dict(intent_id="p04-once-promotion", parent_cursor=262, child_cursor=263, committed_once=True,
                       replay_same_receipt=True, changed_payload_refused=True,
                       stale_destination=dict(receipt="p04-stale-promotion-check.json", event_cursor=286, scope="After main completion; stale gate before terminal gate; unchanged parent/child")),
        late_correction_in_dispatch=True, selected_context_in_later_request_artifacts=4, earlier_without_side_context=3,
        rejected_and_cancelled_evidence_excluded=True, surface="Canonical CLI and loopback HTTP; no native T3 /side claim"),
    quality=dict(rejected=["sq-f2138fae5b4ef49d", "sq-fd2254884160a897"],
                 rejected_reasons="False coupling/authorship of Blender and repair evidence, recovery overclaims; retained and never promoted",
                 coordinator_packet_correction="Earlier v2 context said human image inspection imprecisely; final evidence identifies coordinator inspection.",
                 selected_corrections=["3/3 is three public cases in one independent rerun, not three reruns", "Locally unqualified resume does not establish that product resume support is absent"]),
    checks=checks, reviews=dict(static="PASS_SCOPED_STATIC", runtime="PASS_SCOPED_RUNTIME", actual_model="gpt-6.1-sol", evidence="p04-independent-runtime-review.json"),
    usage=dict(main=dict(calls=5,input=3601,output=293,active_s=61.672), side=dict(calls=4,input=4984,output=1618,active_s=29.954),
               total=dict(calls=9,input=8585,output=1911,active_s=91.626), cache="Side cache fields unknown/null", subscription_usage=None,
               semantics="Reported completion includes reasoning; no duplicate addition; active_s is gateway accounting, not GPU-only time"),
    timing=dict(selected_response_s=11.966, selected_queue_s=2.418,
                first_rejected_response_s=16.769, first_rejected_queue_s=13.592,
                scope="Non-streaming completion times; main elapsed includes disk wait and coordinator review holds; no no-slowdown claim"),
    preservation=dict(snapshot=SNAP, sha256=SNAP_SHA, full_original_loaded_model_config_equal=True,
        all_seven_plans_and_bindings_equal=True, original_and_p02_artifacts_unchanged=True,
        p03_delivery_unchanged=True, android="Both AWAITING_CHECK", historical_source_cohort=dict(delivered=3,failed=9),
        supervisor=dict(pid=34108,token="134409643628698887",state="alive and paused at snapshot; re-observe before controls"),
        unsettled_model_leases=[], other_disk_holds=[],
        report_reservation=dict(rid=admission["rid"], at_snapshot="RESERVED for final reports", canonical_release_record=D.REC+admission["rid"]),
        disk_free_at_snapshot=dict(C=17519382528,D=14163738624)),
    disk=dict(initial_runtime_refusal="20,899,192 required; 557,338,624 free; 2,162,688 held; 536,870,912 floor; shortfall2,594,168",
              wake="Same canonical job woke after observed headroom increased externally; no deletion/floor change or attribution to this work",
              all_check_input_export_demands_admitted=True),
    limitations=limits,
    retained_history="Earlier failed source proposals, preliminary test failures, refused admissions and two poor side answers remain intact",
    next="Prompt05 after fresh coordinator entry; no new permission gate; no P05 implementation started",
    evidence={n:sha(OUT/n) for n in evidence_names})
save("p04-acceptance-summary.json", summary)

top = f"""## Accepted Prompt04 and next prompt

Prompt **04 is ACCEPTED_SCOPED** for the canonical CLI/HTTP operator bridge. [Acceptance](p04-acceptance-summary.json) binds source aggregate `{AGG}` at `{HEAD}`, `C:/hive-work/cmp`, branch `build/prototype`. Changes remain uncommitted; this is local staging, with no publication or live MOM changes.

Ordinary main **wo-530e2eece0b4e727** is **VERIFIED at revision2**. Its audit/preview steps each ran once. The [exported five-member ZIP](D:/hive-work/p04-checks/p04-verified-wo-530e2eece0b4e727.zip), SHA256 `{ZIP_SHA}`, exactly combines the accepted P02 preview and P03 forward/rollback repair patches with the bound public handoff pages. No accepted Blender or repair effect was replayed. Actual CLI/HTTP reconnect, artifact bytes and hash/path refusal are recorded.

A real side question and a separately cancelled child were submitted during actual main inference. Routes were committed before generation; the unavailable Laya adviser fell back to the filtered resident base. GPU dispatch queued/interleaved honestly. In-flight cancellation retained the returned late evidence and actual usage without adopting an answer; it proves boundary-emulated discard, not native abort. Two misleading interpretive answers were rejected and retained. The selected third, narrower answer was generated while the parent was held, reviewed with explicit wording corrections, promoted once, and followed by a current-revision amendment. All four later request artifacts contain that selected evidence/correction; rejected/cancelled evidence is absent. Promotion replay returns the same receipt; changed payload, obsolete resumes and an actual stale-destination promotion refuse without changing task records.

[Final checks](p04-final-checks.json) cover **266 distinct passing cases and two Windows permission skips**, plus **two existing separate-process CLI journeys**. The v3 focused runs passed 176+89; the sole subsequent source change was composition deadline handling, whose full affected 19-case modules passed on v4. No final broad-suite claim. Fresh Sol accepted the exact source statically and the actual outcome as [PASS_SCOPED_RUNTIME](p04-independent-runtime-review.json); the later stale-promotion addendum closes its first protocol gap.

P04 actual local usage is **9 requests,8,585 input/1,911 output tokens**; completion includes reasoning once. Side cache counters and subscription worker/reviewer usage are unknown. The selected answer completed 11.966s after creation; parent elapsed includes disk and review holds. No simultaneous GPU execution or zero-slowdown claim.

[Final preservation snapshot]({SNAP}), SHA256 `{SNAP_SHA}`, confirms complete original model-configuration equality, all seven plans/bindings, original/P02 artifacts and P03 delivery unchanged, Android jobs AWAITING_CHECK, and no unsettled model or other disk holds beyond the final-report reservation `dk-767305795b42`. That reservation's canonical release record is the closeout authority. The sole registered supervisor was alive and paused, PID34108/start token134409643628698887; re-observe before future controls. C/D free were 17,519,382,528/14,163,738,624 bytes. Earlier disk refusal and externally increased headroom are retained; no cleanup or floor change was performed.

**Native T3 /side and full A01/R1/R2 native-surface qualification remain open**, as do OpenCode session resume, generic two-harness semantic continuation and actual model-weight training. An unknown side send stays charged without invocation-bound completion proof; idle inventory cannot release it. All twelve objectives and 48/15 dispositions remain. No worker remains active. Prompt04 is the completed coordinator boundary; resume Prompt05 from [NEXT_PROMPT_PACKETS.md](NEXT_PROMPT_PACKETS.md) after fresh context, without a new permission gate.

"""
ledger = read_md(OUT / "PROMPT_LEDGER.md")
start = ledger.index("## P04 review and integration update")
end = ledger.index("## Accepted P02/P03 handoff", start)
ledger = ledger[:start] + top + ledger[end:]
ledger = re.sub(r"^\| 04 side tasks/control \|.*$", "| 04 side tasks/control | ACCEPTED_SCOPED | Actual composed main VERIFIED; canonical projection/routing/cancel/promotion/correction/reconnect checked. Native T3 /side stays open; [exact scope](p04-acceptance-summary.json). |", ledger, flags=re.M)
ledger = re.sub(r"^\| 05 portable current context \|.*$", "| 05 portable current context | READY_SCOPED_DEPENDENCIES_EXERCISED | P02/P03/P04 working contracts exercised. Current instructions, compaction, stale merges and actual two-harness continuation next; native T3/ACP gaps retain separate dispositions. |", ledger, flags=re.M)
write_md(OUT / "PROMPT_LEDGER.md", ledger)

resolution = f"""# P04 independent review resolution

Prompt04 is **ACCEPTED_SCOPED** for the canonical operator bridge and real composed result, bound to `{AGG}`. [Acceptance](p04-acceptance-summary.json) and [final checks](p04-final-checks.json) define the limits. Core/resource Claude assignments executed as Opus5.5; surface/intent assignments as Sonnet5.5. Fresh Sol `gpt-6.1-sol` performed independent reviews. All ownership is released; subscription usage remains unknown.

| Finding | Final resolution and evidence |
|---|---|
| R1 uncertain side inference releases occupancy | Opt-in until-completion leases retain occupancy across timeout, expiry and owner death. Idle inventory cannot release an unknown send. Positive owner completion releases; general invocation-bound recovery stays unqualified. Review2's RESERVED admission race is fixed by conservative physical-hold checks inside admission. |
| R2 repeated cancel clears an in-flight lease | Repeated cancel keeps invocation, state and lease. Focused tests and actual cancelled sq-9b2f119563b11ac3 retain positive late completion as evidence without answer adoption. |
| R3 dead invocation reports zero usage | Unknown call/token fields are null and retain operation, lease and original owner. Actual returned cancellation usage is retained. |
| R4 revision zero bypasses addressing | Positive integer validation in facade/surface; explicit None fallback in work/source controls. Focused tests cover every present revision field. |
| R5 concurrent PREPARED retry erases claim | Claim token/content hash/replay count, post-error canonical reconciliation, conditional DONE and atomic submission mapping. Reconciliation failure keeps the claim. Deterministic concurrency cases and the actual once-only promotion/retry pass. |
| R6 source/composition dispatch misses current promotion | Source packet rebuild plus transactional basis check; composition performs equivalent final check and rebuild. Stale packets do not book usage. Actual later dispatch carries revision2 selected evidence and latest amendment. |
| Review3 rebuild resets an operation deadline | Original monotonic deadline is preserved across context rebuilds, with remaining timeout clamped before/inside usage admission. Review4 PASS_SCOPED_STATIC; affected 19 tests pass at v4, including90s-to30s remainder and121s refusal. |
| Runtime review lacked stale-destination promotion | New canonical attempt expected1/current2 refused with evidence event286; parent/child records unchanged, zero calls. Independent addendum confirms the stale gate ran before terminal-state refusal after main completion. |

Reviews1/2/3 remain REQUEST_CHANGES at their original source. Review4 is PASS_SCOPED_STATIC for v4. The independent [runtime review](p04-independent-runtime-review.json) is PASS_SCOPED_RUNTIME, not whole R1/R2 native-surface acceptance.

The preliminary integrated run remains142 passes/30 failures/2 skips with changing source. Stale amendment/fake-facade expectations were corrected. Independent Sol proved all 16 supervisor failures were pre-execution disk refusal at generation0/checkpoint null. Only isolated Body/work/supervisor fixtures and their spawned test processes pin plentiful disk. Canonical admission and512MiB floor stayed unchanged; actual outer scratch reservations still applied. A later 42-pass/1-failure run exposed a nested transaction in no-lease reconciliation, now fixed by a read-only lookup. Earlier e2e output-path configuration failed before tests; the corrected two journeys pass. Failed/refused receipts are preserved.

Final focused runs pass 176+89 on v3. Only compositions.py subsequently changed; its whole affected composition/context modules pass 19 on v4. The latest case union is 266 passed/2 Windows link-permission skips. Two separate-process CLI journeys pass at v4 with zero model calls. No unrelated broad repeat or full-suite claim.

The core worker normalized mixed work_orders.py endings to LF; original accepted bytes were not recoverable from searched copies. Content and new bytes are checked as this candidate. Resource-lease edits preserve untouched original line bytes.

Actual main wo-530e2eece0b4e727 is VERIFIED rev2, audit/preview one attempt each; ZIP `{ZIP_SHA}` matches all five input members. Actual pause/restart/resume, side route fallback, independent in-flight cancel, late discard, once-only promotion, stale controls and current dispatch were exercised. Native effect outputs from P02/P03 were reused, not rerun.

Two broad side answers were inaccurate and rejected. The accepted narrower answer was generated while the parent was deliberately held and requires its recorded correction:3/3 means three public cases in one rerun; local resume qualification is unknown, not an absent-product-feature claim. No new quality/evaluator labels or general intelligence claim follows. Native T3 /side, full A01/R1/R2 surface scope, OpenCode resume, two-harness continuation and training remain open. No cleanup, publication, private evaluator read, model swap or added provider spend occurred.
"""
write_md(OUT / "P04_REVIEW_RESOLUTION.md", resolution)

packet = f"""# Fresh coordinator entry — Prompt05 after scoped Prompt04 acceptance

Prompt04 is **ACCEPTED_SCOPED** and this coordinator halted at the completed prompt boundary for fresh context. Resume Prompt05; no new permission gate. Read PROMPT_LEDGER.md, p04-acceptance-summary.json, P04_REVIEW_RESOLUTION.md, p04-route-coverage.json, P02/P03 acceptance/review summaries, P02_SHARED_CONTRACT.md, DISK_POLICY.md and P01_BINDINGS.md. Preserve all twelve objectives and 48/15 dispositions.

Target C:/hive-work/cmp, build/prototype, HEAD `{HEAD}`, uncommitted source aggregate `{AGG}`; console HTML f93c9ae3dc2e056548f49a3aba7695fd2aff4006c68c1b5d2fc13ae8a33380cd. Exact 111 Python files/14 test files are in p04-candidate-manifest-v4.json. Never reset to older source. No implementation/checker worker remains active; source ownership is released. T3 parent project metadata remains D:/; every child FIRST command must explicitly use cwd C:/hive-work/cmp and prove root/branch/HEAD. No rebind/worktree/provider switch is needed for that metadata mismatch.

Canonical Store C:/hive-work/demo/c5d, sole registered HIVE-supervisor-c5d. Latest [snapshot]({SNAP}), SHA256 `{SNAP_SHA}`, observed PID34108/token134409643628698887 alive/paused, full model configuration unchanged, no unsettled model or other disk holds apart from final-report reservation dk-767305795b42. Re-observe that reservation's canonical release, actual dirty state, owner/start token, disk and complete loaded configuration before controls or allocation. Historical PID is not signal authority. Last C/D free17,519,382,528/14,163,738,624 bytes; observed capacity increased externally and no cleanup was performed.

## Exact Prompt05 scope

Read the seven hashes/paths in source-plans.json, Remaining Build Prompts common directive and exact Prompt05, and master R3.1–R3.6; A05/A06/A08/B15/B16/C17–C21/C23/C24 before new assignments. The source plan, not this synopsis, is authoritative.

Use fresh Sol diagnosis then scoped authorized Claude workers. Agree shared interfaces and one integration owner before disjoint edits. Reuse Store/events/task packets/context policy/usage ledger, current side-task/facade and harness bridge; no second task table, queue, daemon or supervisor. Call studio-brain context and read only relevant named notes. Both Ruflo hooks precede every new delegate; weak/default advice is recorded with actual provider/model and unknown usage, not promoted to qualification.

Implement current path-scoped instruction resolution/fingerprints, exact-reference and lexical retrieval with dirty rename/source revalidation, one portable current task packet, immutable-prefix compaction with boundary freshness checks, authoritative amendments plus event suffix exactly once, and revision-checked stale/duplicate branch merges without effect replay. P04 dispatch only carries the last three amendments/four evidence entries; do not claim that is general portable context.

Exercise **one unfinished meaningful task across two actually supported harness paths**. The same scenario must include a late correction, changed source, applicable nested instruction change, compaction and a late stale branch result. Show current objective/instructions and original operation/effect identities at the second worker. T3 owns its native sessions; use the host callback. HIVE has no authenticated callable T3 delegate endpoint. OpenCode -s resume remains unqualified; portable new-session transfer, native resume, UI reconnect and cache continuity are distinct.

Keep A05 explicit: actual ACP negotiation/stream/control/reconnect when the selected profile needs it, or a justified conditional disposition/dependency. Prove two project roots isolate instructions/tasks/artifacts and removal of a UI reference preserves source. Resolve an older artifact to exact producing inputs and dispatched evidence. Verify missing/zero/retry/duplicate/cumulative/nested usage semantics, measure context/retrieval work per useful accepted task, and leave unreported cache unknown. No artificial context/token/campaign ceilings.

## Preserve accepted results and precise limits

P04 main wo-530e2eece0b4e727 is VERIFIED rev2; five-member exported ZIP `{ZIP_SHA}`. It reuses accepted P02 preview and P03 patches; do not replay accepted Blender/repair effects. Selected side sq-9bb1fc6db2897147 was promoted once with explicit correction, four subsequent request artifacts contain it, and rejected/cancelled answers never entered parent context. The two poor broad answers remain recorded; the selected narrow answer ran while the parent was held. Native T3 /side and full A01/R1/R2 native-surface qualification stay open. CLI/HTTP bridge success is not native T3 completion.

P04 actual 9 local calls used 8,585 input/1,911 output tokens, including all failed-quality/cancelled answers. Reasoning is already in completion; side cache and subscription usage unknown. Side in-flight cancel is boundary-emulated; returned completion settled occupancy. Unknown sends remain charged without invocation-bound terminal proof; idle inventory does not authorize release. New follow-up work must separately pass P01 admission, unchanged floor; no broad deletion or heavy-cache/weight allocation is implied.

Preserve original/P02 A/B manifests, Android sj-206f16fc3b21 and sj-ad0176f5abf1 AWAITING_CHECK, P03 sj-0ca26f96a515 DELIVERED and historical12-job cohort3 DELIVERED/9 FAILED. The held source evaluator and reserved TV inputs remain unopened by implementers/coordinator. Actual model-weight training remains open. Local staging/$0 extra spend; no push/publication/live MOM change/model swap/unrelated interruption. Use existing four campaign reports/ledger as evidence, not another task authority.

"""
old_packet = read_md(OUT / "NEXT_PROMPT_PACKETS.md")
old_packet = old_packet.replace("# Fresh coordinator entry — Prompt 04 after accepted 02/03", "# Historical coordinator entry — Prompt04 after accepted02/03", 1)
write_md(OUT / "NEXT_PROMPT_PACKETS.md", packet + old_packet)

cap = read_md(OUT / "CAPABILITY_DELTA.md")
ids_before = re.findall(r"^\| ([A-F]\d{2}|P\d{2}) \|", cap, flags=re.M)
first_section = cap.index("Inspected source:")
cap = """# Cohesive capability delta — Prompt04 scoped acceptance

Prompts01–04 are accepted only for their named evidence. [P04 acceptance](p04-acceptance-summary.json) and [route matrix](p04-route-coverage.json) establish first usable composed R1/R2 through canonical CLI/HTTP; native T3 /side and full native-surface R1/R2 remain open. P05 portable current context/two-harness continuation is next. All 48 capability and15 principle dispositions remain. The inspected baseline below is historical.

""" + cap[first_section:]
row_updates = {
 "A01": "| A01 | V canonical CLI/HTTP actual task/output/reconnect, hash-bound preview/patch/ZIP access and intent dedup; p04-surface-runtime.json | Native T3 /side interception and task/artifact surface qualification remain OPEN; host observation is provenance only. P05/P12 |",
 "A07": "| A07 | V canonical typed addressed controls, positive revisions, stale refusal, held resume, boundary-emulated side cancellation; P04 actual receipts | Native provider abort/control support remains per-route; enqueue/new_task focused-checked, not extra runtime delivery. P05/P07 |",
 "B09": "| B09 | V real main inference plus pre-reply routed side children, separate context, independent in-flight cancellation and Laya-unavailable qualified fallback | Two broad answers rejected; selected narrow answer generated while parent held. Native T3 /side and simultaneous/zero-slowdown claims remain open. P05/P10 |",
 "B10": "| B10 | V committed child parent cursor/revision, actual once-only promotion/retry, changed payload and stale destination refusal, latest amendment in later dispatch | General portable branch/result merging and compaction: P05 |",
 "B11": "| B11 | V separate side role packet on existing resident base, actual retained all-attempt accounting | Useful fresh/fork/native-resume comparison and generic continuation remain P05; no session-resume inference |",
 "B12": "| B12 | V held canonical task pause survives registered restart, wrong/obsolete resume refuses; actual steer and independent side cancellation | In-flight local HTTP cancel is boundary-emulated discard, native abort unsupported; broader native paths P07 |",
 "C21": "| C21 | V P02 isolated canonical projection rebuild; P04 side graph/provenance and current amendments/evidence in actual dispatch | General portable/rebuilt task graph across compaction remains P05 |",
 "D25": "| D25 | V actual deterministic status without inference and qualified resident fallback after unavailable Laya; scope/capability filter precedes generation | Learned routing and broader task-family quality remain P08; two inaccurate side answers retained |",
 "D29": "| D29 | V P01 canonical admission plus P04 actual disk refusal and same-job wake, admitted tests/input/export, retained unknown occupancy | Full holds conservative; Docker/weights/native peak/fairness/OBS margins P10; no floor reduction or deletion |",
 "E34": "| E34 | V P04 canonical audit/preview two-step composed handoff VERIFIED rev2, one attempt each, five ZIP members byte-exact | General reusable/resumable application graphs P07 |",
 "F41": "| F41 | V P02 Body continuity/reopen/images, P03 T3-owned coding controls, P04 composed canonical bridge result | Full native T3 R1/R2 surface and portable continuation remain P05/P12 |",
 "P01": "| P01 | V scoped real persistent Body, ordinary runtime repair and composed canonical CLI/HTTP handoff; full native T3/application journeys remain open. |",
 "P02": "| P02 | V canonical admission, actual P04 low-disk refusal/wake and conservative uncertain model occupancy; full fairness/OBS demand P10. |",
 "P03": "| P03 | V actual child isolation, once-only selected promotion and current correction; portable branching/compaction P05. |",
 "P05": "| P05 | V canonical all-attempt local usage including rejected/cancelled side responses, reasoning counted once; side cache/T3 unknowns explicit. |",
 "P06": "| P06 | V deterministic status/receipts and typed addressed canonical controls; unsupported native capabilities labelled explicitly. |",
 "P13": "| P13 | V actual sequential/interleaved independent roles on one unchanged resident base; trained specialist remains blocked P09, no zero-slowdown claim. |"
}
for key, row in row_updates.items():
    cap, count = re.subn(r"^\| " + key + r" \|.*$", lambda m: row, cap, flags=re.M)
    assert count == 1, (key, count)
assert re.findall(r"^\| ([A-F]\d{2}|P\d{2}) \|", cap, flags=re.M) == ids_before
assert len(ids_before) == 63
write_md(OUT / "CAPABILITY_DELTA.md", cap)

common = f"""## Current cohesive Prompt04 acceptance and prompt boundary

Prompt04 is **ACCEPTED_SCOPED** for the canonical CLI/HTTP bridge at source `{AGG}`, HEAD `{HEAD}`, root C:/hive-work/cmp, branch build/prototype. [Exact acceptance](cohesive/p04-acceptance-summary.json) and [review resolution](cohesive/P04_REVIEW_RESOLUTION.md) bind actual results and limits. Source remains uncommitted; local staging only.

Canonical main **wo-530e2eece0b4e727 is VERIFIED rev2**, with audit/preview one attempt each. Its five-member ZIP `{ZIP_SHA}` combines exact accepted P02 preview and P03 forward/rollback patches plus bound handoff pages. CLI/HTTP artifact readback verifies every byte; accepted upstream effects were not rerun. Held pause/restart, addressed resume/steer, routed side requests, independent in-flight cancel/late discard, once-only promotion, stale-destination refusal and current evidence in later dispatch are exercised.

[Focused checks](cohesive/p04-final-checks.json):266 distinct passing cases/2 Windows permission skips across v3 plus the complete19-case rerun of the sole changed composition boundary at v4; both existing separate-process CLI journeys pass at v4. Fresh Sol independently accepted exact source statically and [runtime scope](cohesive/p04-independent-runtime-review.json). Earlier failed/refused attempts are retained; no final broad-suite claim.

Native T3 /side/full A01/R1/R2 native-surface qualification, OpenCode session resume, generic two-harness semantic continuation and actual training remain open. The broad side question asked during main inference yielded a rejected answer; the selected narrow answer ran while the parent was held and required its recorded correction. Two rejected answers remain unpromoted. [Route coverage](cohesive/p04-route-coverage.json) prevents substitute-surface overclaims.

P04 actual 9 local calls report 8,585 input/1,911 output tokens, including rejected/cancelled responses; reasoning is counted once. Side cache and subscription usage remain unknown. The selected side answer completed 11.966s after creation. Resource waits/review holds are included in wall time; no simultaneous-GPU or zero-slowdown claim.

[Preservation snapshot](autonomous/operational-snapshots/cohesive-p04-audit-1796491849412041500/snapshot.json), SHA256 `{SNAP_SHA}`, preserves complete original model config, seven plans/bindings, accepted original/P02 artifacts, P03 delivery and Android AWAITING_CHECK. No unsettled model/other disk hold except named final-report reservation dk-767305795b42; its canonical release record completes closeout. Existing supervisor PID34108/token134409643628698887 was alive/paused; re-observe before controls. No cleanup, model swap, publication or live MOM change.

All twelve objectives/48 capability/15 principle dispositions remain. P04 boundary is complete; [fresh Prompt05 packet](cohesive/NEXT_PROMPT_PACKETS.md) is ready without a new permission gate. No worker remains active.

"""
extras = {
 "ENGINE_BUILD_RESULT.md": "Implementation adds canonical side task/control/CLI modules, isolates canonical console mode, preserves existing supervisor ownership, and checks latest evidence atomically at source/composition dispatch. Unknown local sends remain charged without invocation-bound terminal proof; idle inventory is insufficient. Work-orders line endings were normalized to LF by the core worker; exact new bytes are accepted and original byte recovery was unavailable.\n\n",
 "HIVE_PRESSURE_TEST_RESULTS.md": "Pressure evidence separates fixture failures from runtime results: low-disk fake-native checks were made deterministic only inside isolated tests; the live 512MiB floor did not change. Actual runtime initially refused 20,899,192 bytes with a 2,594,168-byte shortfall, then the same job woke after external headroom increased. Real cancel waited for positive returned completion, retained late evidence and usage, and did not adopt its output. The stale promotion ran after main completion, before the terminal-state gate, with unchanged records and zero inference.\n\n",
 "HIVE_LEARNING_AND_MODEL_LIFECYCLE.md": "P04 adds outcome evidence, not training or a learned-router success. Two broad interpretive outputs were inaccurate and retained as rejected; the narrower accepted distinction is supported only with the recorded correction. Laya was unavailable and the deterministic qualified resident fallback ran on unchanged GPT configuration. No new labels were fabricated and no held evaluator material was opened. Active gateway accounting totals 91.626 seconds across all 9 calls; cache/worker counters remain unknown.\n\n",
 "HIVE_RESUME_HANDOFF.md": "On the next coordinator entry, read the exact common directive/Prompt05 and master R3.1–R3.6 plus named architecture rows. Re-observe source, owner, holds and full model configuration; the historical PID is not control authority. Protect P04 selected/rejected answer lineage and exact preview/repair outputs. Use current amendments/operation identities for one genuine unfinished-task continuation across two supported harnesses; a UI reconnect or new chat is insufficient. T3 owns its native sessions and host callbacks remain required.\n\n"
}
for name, extra in extras.items():
    path = ENGINE / name
    old = read_md(path)
    old = old.replace("## Current cohesive P02/P03 acceptance and prompt boundary", "## Historical cohesive P02/P03 acceptance and prompt boundary", 1)
    first, tail = old.split("\n", 1)
    write_md(path, first + "\n\n" + common + extra + tail.lstrip("\n"))

protocol = read_md(OUT / "P04_ACCEPTANCE_PROTOCOL.md")
protocol = protocol.replace("Review round 1 requested changes", "Historical implementation checkpoint (superseded by p04-acceptance-summary.json): review round 1 requested changes", 1)
protocol += "\n## Final execution disposition\n\nCompleted at the scoped canonical CLI/HTTP boundary; see p04-acceptance-summary.json and p04-independent-runtime-review.json. The stale-promotion experiment was added after main completion and independently verified. The original broad interpretive answer failed quality review; the selected third/narrower answer ran while the parent was held and includes an explicit correction. Native T3 /side remains unavailable. These limits are preserved rather than silently substituting a full R1/R2 acceptance.\n"
write_md(OUT / "P04_ACCEPTANCE_PROTOCOL.md", protocol)

result = dict(source_aggregate_sha256=AGG, acceptance_sha256=sha(OUT/"p04-acceptance-summary.json"),
              test_cases=union, report_hold=admission["rid"],
              files=[str(OUT/n) for n in ("p04-acceptance-summary.json","p04-final-checks.json","p04-route-coverage.json","PROMPT_LEDGER.md","NEXT_PROMPT_PACKETS.md","P04_REVIEW_RESOLUTION.md","CAPABILITY_DELTA.md")] +
                    [str(ENGINE/n) for n in extras],
              generated_at=time.time(), source_changed=False)
save("p04-report-integration.json", result)
print(json.dumps(result, indent=2))

