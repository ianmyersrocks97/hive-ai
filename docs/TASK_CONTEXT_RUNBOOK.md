# Portable task context (Prompt 05)

The context path extends the canonical task record (source job or work order). It adds no task table, queue, daemon or supervisor and runs no model or tool. Code: `src/hive/task_context.py`, portable schema/renderer in `src/hive/task_packet.py`, live sources in `src/hive/context_sources.py`.

## Revisions

- **Requirement revision**: operator amendments (`hive task steer`, promotions). Every amendment is rendered whole in each packet. None is kept only in a summary.
- **Context revision** (`record.context.revision`): set by `configure` and `route`. It is separate from the requirement revision and is checked against `--expected-context-revision`.
- The **pinned edit/check baseline** (contract `repository.revision` and job `work/`) stays pinned. Current worktree evidence is identified separately and never replaces the baseline.

## Configure and inspect

```powershell
$env:PYTHONPATH = "$PWD\src"
# cfg.json: {"project_root": "...", "worktree_root": "...", "touched_paths": ["tools/x.py"], "evidence_refs": ["context/e.json"],
#            "query": "", "indexed_candidates": [], "allowed_paths": [], "user_refs": [], "skill_refs": [],
#            "authorized_routes": ["t3-codex", {"route": "t3-claude", "model": "claude-opus-5-5"}]}
python -m hive --store STORE task context configure TASK --file cfg.json --expected-context-revision 0 --intent-id cfg-1
python -m hive --store STORE task context show TASK            # record, live basis, portable dict + text
python -m hive --store STORE task context events TASK --after N        # each event once, with its digest-bound evidence/before/after refs
python -m hive --store STORE task context payload TASK --seq N [REF]   # verified content of a ref that event names (default: evidence, else after)
python -m hive --store STORE task context route TASK t3-claude --expected-context-revision 1 --intent-id route-1
python -m hive --store STORE task provenance TASK [--artifact artifacts/<sha>.json]
python -m hive --store STORE task projects
python -m hive --store STORE task project PROJECT_ID --detach   # hides the UI reference; never deletes source or cancels work
```

HTTP (canonical console mode, same token rules): `GET /api/canonical/context?task=`, `GET /api/canonical/context/payload?task=&seq=&ref=`, `GET /api/canonical/provenance?task=&artifact=`, `GET /api/canonical/projects`, `POST /api/canonical/project {project_id, detached, label?}`. The surface truncates long strings to 4000 characters, so use `text_sha256`/`portable_ref` or the Python facade to get the full text.

## Dispatch behaviour

- At every source `packet#n`, and in composition decisions, the instructions and evidence are re-read live. The portable packet is rendered and stored as `portable_context`, and its basis is recorded in the packet: requirement/context revision, project, worktree, instruction fingerprint and evidence fingerprint.
- **Required source:** an exact evidence ref that is missing, unreadable or refused blocks dispatch with `BLOCKED(context)`. An unreadable required instruction does the same. A stale optional index hint can stay `missing` when lexical search supplies current evidence.
- **Rename after edit:** `context_sources` detects exact-hash renames only. After a rename plus an edit, reconfigure with the current ref, or a query, to acknowledge it.
- **Instruction scope and order:** instructions keep their precedence and `applies_to`. The packet states the order: user, nested (deepest first), root, project, skill. Text is copied verbatim; whitespace and CRLF are kept.
- **Rebuild before dispatch:** if anything in the live basis changed after `packet#n` was built but before it was proposed, the packet is superseded and rebuilt. Installing a compaction summary also rebuilds an unproposed packet (the packet records the summary identity it was rendered with); event growth and audit-only events do not. Context revisions are part of `dispatch_basis`. Records without a context keep the original two-field basis.
- **Saved proposals before their effects:** before apply, check, behavior and deliver reuse attempt n, its packet basis (requirement revision, promoted evidence, context revision) and the live instructions/evidence are compared with the current ones. A stale proposal that was not applied yet moves `packet#n` and `propose#n` to `superseded_steps` (original operation/invocation ids kept; the host result stays recorded, never replayed) and the run yields; the attempt is rebuilt under a new operation (`/rN/` after a steer, `/rN.K/` for a same-revision rebuild) and a new op key. An attempt already applied keeps its effect, is marked `stale` (a stale `behavior` receipt is superseded) and is never checked or delivered; the next attempt starts from current inputs with a `STALE_BASIS` diagnostic. Stale attempts use up repair attempts.
- **No artificial cap:** harness routes with a context use the actual endpoint window: `context_length` for opencode-local, the provider's own window for T3 routes. The legacy 4096 local-gateway cap does not apply to them, and neither does the 6000-token `TaskPacketCompiler` default. The direct local route keeps its gateway limit.
- **Route selection:** a route amendment picks an already-authorized route and its bound model. The immutable contract is not modified. The bridge checks the effective selection, and the packet records the route it was built for.

## T3 host callbacks

- `harness_bridge.pending_requests(store)[i].host_request.brief` carries the exact packet text between `--- HIVE TASK PACKET sha256 X ---` markers. Its sha equals `packet_sha256` and the native request's `packet_digest`.
- `supply_host_result` re-captures the live basis. A callback whose context, source or instructions moved is refused. Its receipts payload is kept as an immutable artifact (`receipts_ref`), and the invocation stays `HOST_PENDING`.
- On adoption (`recover`/`_adopt`), the same live readback runs before the result enters apply/check.
- T3 owns execution. HIVE has no callable authenticated T3 endpoint.

## Compaction

```python
from hive import task_context as TC
c = TC.prepare_compaction(store, task_id, summary_text="...")   # through_seq = actual event head, evidence-only events included
TC.install_compaction(store, task_id, c["candidate_ref"], intent_id="cmp-1")
```

Installing re-validates the task/branch, the immutable prefix digest (paginated), the source identities, the instruction fingerprint and the requirement/context revisions, and is refused while a request is in flight (a STARTED step, a harness invocation DISPATCHED/HOST_PENDING/UNKNOWN, or a RUNNING work-order attempt): install again at the next request boundary. A stale or refused candidate is recorded as `context.compaction_refused` evidence. Later events are compatible suffix growth. They are rendered after the summary, each once by event id, with their digest-bound refs (`task context payload` returns the content). History is never pruned. Installing does not bump the context revision; an unproposed packet is rebuilt because its recorded summary identity differs, not because of the install event.

## Branch merges

`TC.merge_branch(store, task, branch_id=, result={ref, sha256, basis?}, expected_requirement_revision=, expected_context_revision=, intent_id=, kind=working|episode|claim|skill|evidence|partial, supersedes=None)`

- The producing basis is derived from the immutable artifact. For a harness result, reply or receipts, it comes from the canonical invocation record plus the dispatched packet's context basis. For a generic envelope, it comes from the `basis {task_id, branch_id, requirement_revision, context_revision}` inside the artifact.
- A supplied basis that differs from the derived one is a relabel. It is refused as stale and kept as evidence.
- A stale result is recorded as `context.branch_result_stale` evidence only.
- An exact replay (same intent, or same branch, digest and metadata) returns the receipt and changes nothing. A changed result under the same branch id is refused. To supersede, merge a new branch with `supersedes=<earlier result ref>`.
- Merges execute no tool and reapply no effect. P08 learning is not claimed.

## Usage

The single harness booking point (`source_workflow._harness_receipt`) appends `usage_ledger.normalize_usage` observations to the store's existing `usage-ledger.jsonl`:

- the gateway proxy summary (gateway authority);
- native OpenCode tokens beside it (`added_to_gateway: false`);
- T3-reported thread usage (`added_to_gateway: false`).

Absent counters stay `None`, and an exact redelivery appends nothing. OpenCode native counters are summed per field only when every `step_finish` reported a valid non-negative int (explicit zero counts); a field absent in some steps is `None` (`partial`), absent everywhere `None` (`absent`), and an invalid value stays an `invalid:<raw>` marker that the observation records as invalid. `harness_native.coverage` keeps the per-field state and `native_steps` the raw step counters. Observation rows never change spend totals or reservations. `m2_model`'s conservative cost math is separate. `TC.context_work(store, task)` (also inside `provenance`) reports:

- packets built and portable bytes;
- repeated evidence dispatches;
- retrieval reads;
- the usage aggregate, including superseded proposals and retries, selected by invocation identity (unknown stays unknown);
- invocation IDs without an observation, so missing coverage is visible. Late-refused native completions remain evidence; an operator can append their verified reported or unknown usage through `append_usage` without adopting a result or replaying an effect. Such reconciliation requires invocation-bound terminal evidence and uses the same ledger.

## Provenance of an older artifact

`task provenance TASK --artifact REF` accepts a Store ref, a sha256 or a forward-slash path (CLI/HTTP) and works after a Store restart.

- **Source job:** a step receipt naming the artifact, or the delivery: its receipt refs/paths and every file of its manifest (by path or sha256). Delivery resolves the recorded producing `attempt` (older deliveries: the highest passing check). The producer lists the input packet, proposal reply/operation/invocations, portable ref, dispatch basis, route, dispatched instructions/evidence, apply and check receipts.
- **Work order:** the attempt whose artifact path, accepted output-manifest file (path or sha256) or request/body/observation ref matches. The producer lists operation/invocation, producing and current revision, definition/binding refs, the immutable request ref with the input digest re-derived, input root and manifest, supplied amendments/evidence, compiled dispatch, gate, route (action/Body), Body handle, verifier check and that step attempt's composition calls. `dispatches` lists every attempt.

## Lineage and Body

The packet lists each step's original operation and invocation ids, including superseded steps, along with unresolved effects. Native T3/OpenCode sessions are listed as `native_sessions` with health `unobserved`; they are not HIVE Bodies. `body_handles` come only from canonical Body records (work-order attempts) and copy their observed state; health is never inferred.

## Not covered here

- ACP negotiation, streaming, control and reconnect: the selected host-callback profile does not need ACP (conditional A05).
- Native resume, UI reconnect and native cache continuity are separate from portable transfer.
- The real two-harness scenario is run by the coordinator.

## Retained research knowledge (Prompt06)

`task knowledge --source gala.css` retrieves compact current claims and procedures from the existing Store. Optional `--family F` and `--text T` narrow the result. `task knowledge --ref artifacts/<sha>.json` expands an exact immutable record after restart. Working state, episodes, claim versions and checked procedures have separate records in the same Store; no separate research database exists.

Ordinary composition orders can list `required_sources` (strings or source/question objects), each also in `research_sources`. HIVE fetches/revalidates them before action; required failure blocks and is retained. A model cites exact evidence_ref/passage_id pairs. Source-supported means an exact normalized extract in fetched text; paraphrases/interpretations remain working. Copies share one support group, and source changes supersede old applicability without erasing history. Current claims, sources and tool identity are rechecked in the actual dispatch transaction. A checked tool result does not promote a working claim to truth.

Procedures are versioned only after VERIFIED outcome, with typed inputs/preconditions/dependencies/checks/failure/fallback. Reuse records distinguish exact replay, parameterized reuse and model-directed adaptation. A stale procedure citation is declined; local adaptation uses current research. The Prompt06 fresh variant exercised decline and adaptation, not successful exact/parameterized replay.

Actual authorized campaign composition captures the existing resident context and full logical configuration, then admits complete input plus reply under that capacity and remaining deadline. Canonical tickets can dispatch once. A length-terminated response remains charged; the ordinary default reply allowance can grow on retry, including retained refusal history. Explicit order allowances remain authoritative. Physical model-file/GPU attestation and unreported cache usage remain unknown.
