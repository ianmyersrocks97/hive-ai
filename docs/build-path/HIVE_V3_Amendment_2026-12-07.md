# HIVE / Pantheon — Task-completion engine, evidence markers and starter Trials

**Amendment:** v3 / 2026-12-07  
**Parent:** `HIVE_Pantheon_Orchestrator_Handoff_v2_2026-12-07.md`  
**Parent SHA-256:** `e29307a555ba37107e346b6e61e454fb924b4f9df627306dd2b78bd48f5b9f01`  
**Status:** Proposed implementation diff, ready for checkout reconciliation and dispatch. Not an implementation or benchmark receipt.  
**Direction:** A persistent, local, measurable, progressively improving task-completion system, with optional models rather than mandatory LLM agents.  
**Authority:** This adds to v2; it preserves Card K, Card B, established permissions, accepted receipts and the twelve objectives / 48-topic / fifteen-addition dispositions. For the topics amended here, use the explicit changes below. No parallel orchestrator, registry, ledger, policy engine or memory service.

## 0. Root directive — implement, do not produce another planning round

The first deliverable is a functioning thin task-completion loop that can select and execute a qualified recipe, attach trustworthy provenance, check its output, retain the outcome, recover after interruption, and compare a later unseen task to the original baseline. Broaden the test panel in parallel with that anchor. Do not hold the entire framework until every capability is implemented. Do not mistake a registered capability, a downloaded model, a passed smoke test or a promising hypothetical recipe for a demonstrated capability gain.

The architecture is designed for the user's local workstation, existing LM Studio and other installed software where qualified, small interchangeable components, optional future devices, and protected MOM Inc and OBS workloads. The previously discussed 24 GiB-class catalog ceiling is discovery scope only; actual available device memory, loaded models, CPU/RAM, storage, I/O and thermal margins are measured by Atlas. No assumed additional GPU, cloud capacity, model entitlement, spend envelope or installed software is a fact until W00/W01 records it. Use existing subscriptions/free endpoints only within the v2 policy; no paid overage, private egress, broad permissions, destructive changes or production deployment are authorized by this amendment.

**Interpretation of the requested 1–10 combinations:** build ten reusable recipe templates and instantiate between one and ten feasible concrete recipes per task family over time. Start with the smallest valid combination; not every family needs all ten. These are candidate architectures, not winners. Run matched trials, qualify scoped winners, and retain alternate recipes for different hardware, latency or quality regimes. Do not exhaustively enumerate the Cartesian product or download every candidate.

## 1. Alignment audit and binding corrections

Source evidence: v2 §§0–3 (packet routing, shared contracts), §4 (roles), §5 (dispatch), §6 (lanes), §7 (acquisition), §9.4 (tests), §10 (unassigned gaps). Screenshot inputs: `8239.png` (epistemic markers), `8236.png` (26 capability entries), `8260.png` (open gaps). These are design inputs, not checkout evidence. The live source, installed runtime controls, actual receipts, external benchmark results and referenced underlying dossiers have not been independently inspected for this amendment.

| Vision | v2 alignment | Required v3 change |
|---|---|---|
| Task completion, not chatbot design | Partial: recipes and rules exist, but model vocabulary dominates | All typed operators may run independently; zero-model recipes are first-class; measure outputs and costs, not model count. |
| Observer / Mind / Body | Strong interface in §3.4 | Observer consumes typed outcome evidence and uncertainty; Mind is optional planning/reasoning; Body executes typed operators. No separate supervisor. |
| Progressive compounding | Strong first-cycle plan, later research loop | Reuse outcome-indexed skills, prompts, tools and routing before weight updates; define transfer, retention and negative-transfer tests for all component types. |
| Epistemic self-monitoring / dreaming | Partial six-field output status and isolation | Add the ten-marker key, immutable source lineage, span-level propagation, independent verification and conflict rules. Dreaming proposes, never self-certifies. |
| Interchangeable expertise | Partial component graph | Add non-LLM heads, deterministic operators, sensor/preprocessing components, typed DAG edges, compatibility and cost metadata. A role is not a model. |
| Mathematical selection | Strong constrained selector | Require a non-LLM baseline and best single-model arm when applicable; cold/warm cost, missing data, end-to-end recipes and multiple regimes. |
| Broad experimental coverage | Weak: code, media and retrieval examples | Add 26 explicit capability tests and cross-cutting system tests early; report unavailable and unqualified capabilities honestly. |
| Personalized Pantheon | Strong profile, seat and UI split | UI exposes task/recipe/evidence/budget state without altering authority. Profile-driven curriculum prioritizes capability demand, not personality-conditioned facts. |
| Accessible local system | Strong admission, portability later | Keep lightweight CPU-first routes, use shared bases and bounded context, measure protected-workload impact; verify Windows operations. |
| Continuous autonomous work | Strong but missing global controls | Add global halt, safe start, watchdog, explicit resume and tripwires. Continue other ready authorized work without unnecessary approval gates. |

### New findings beyond v2's N01–N13

| ID | Gap | Resolution / ownership |
|---|---|---|
| Y01 | Model absence is not an explicit supported configuration | L1/L8/L9: `model_ref` nullable, `operator_kind` independent of provider; no-model execution receipts, tool-only costs and no fictitious token counts. |
| Y02 | Epistemic status does not implement the requested key or span tracking | L1/L6/L7: §3 below, immutable marker events and canonical marker projection. |
| Y03 | Capability, task family and execution mode conflated | L1/L8: §2 taxonomy, multi-label tasks, versioned mapping, one registry; no seat-name champion keys. |
| Y04 | Verifier result, truth, confidence and permission can still be conflated | L7/L2: exact check scope, reference quality, adjudication, calibrated uncertainty and effect authorization remain independent; no majority-based privilege. |
| Y05 | No recipe portfolio, compatibility-bounded search or cold-start campaign | L8/L10: ten seeds, controlled factor swaps, frozen comparison protocol, §5–6. |
| Y06 | No explicit breadth/depth view of the 26 capabilities or non-language tasks | L7/L8/L9: §4, coverage ledger, fixture provenance and direct metrics; no claim that a catalog entry implies functionality. |
| Y07 | `run_id` and `attempt_id` are described together as per invocation (§3.1); multi-stage non-model recipes need coherent attribution | L1/L3: task → run → stage → attempt; model calls and tool calls have separate invocation receipts, one cost attribution per invocation; parent totals derive from children, no duplication. Map existing identifiers rather than breaking old records. |
| Y08 | Full `run_fingerprint` changes with each input/seed, so N11's blanket fingerprint invalidation would requalify every task | L8/L3/L7: separate `qualification_fingerprint` from per-run reproducibility fingerprint; ordinary input changes do not expire qualifications. Material configuration or regime drift does. |
| Y09 | Provenance invalidation across immutable backups and weight changes is underspecified | L6/L1/L11: append revocation/tombstones, invalidate active projections, replay on restore before retrieval; preserve immutable audit records subject to retention/access rules; no claim of exact deletion from trained weights. |
| Y10 | Recovery, cost and operational failure semantics are missing for individual DAG nodes | L1/L3/L9: per-stage timeout, typed failure, bounded resource lease, checkpoint, no unbounded internal retries, effect reconciliation; if telemetry fails, preserve healthy work but mark results incomplete and prevent new unsafe/unaccounted dispatch. |
| Y11 | Benchmark leakage and apparent improvements from selecting the best of many recipes | L7/L10: development versus selection versus final confirmation splits, logged trial count, matched cohorts, frozen evaluation, predeclared objective and retained negative trials. |
| Y12 | Context compaction can erase negation, provenance and uncertainty | L6/L7: claim-span references and qualifiers survive summarization, translation, retrieval and cross-agent handoffs; inject tests that deliberately strip markers. |
| Y13 | Several apparently independent stages may use the same checkpoint, data, teacher or error source | L7/L8: lineage groups, shared-data uncertainty, explicit independence class, joint failure fixtures; deterministic tests do not require a model vendor but do require independent check design. |
| Y14 | No defined end-to-end measurement of real user usefulness, modality drift or accessibility | L5/L7/L9/L10: task completion, human corrections, missed deadlines, audio/image slices, privacy, new devices and local workload constraints; measure on profile-relevant tasks, not only public benchmarks. |
| Y15 | No lifecycle for failed trials, recipe pruning and duplicate storage | L8/L10/L3: distinguish rejected/inconclusive/unavailable/revoked, cache by content hash, retain evidence, retire with dependency and lease checks, never delete protected MOM assets. |

## 2. The task-completion contract (amends v2 §3.1–3.3 and L8/L9)

**Canonical separation:** task (desired result), capability (what an operator can do), operator (implementation), recipe (typed composition), seat (responsibility/permission), runtime (where it executes), mode (duty/practice/experiment/dream/stress/training), risk/effect (what it is permitted to do), evidence (what is known). A task can use several capabilities and a seat can use several recipes. A model is just one operator type. Preserve all original seat identities.

Freeze `family@v1` after W01 maps the three earlier taxonomies (N03). Starter broad families: language; structured data and classification; retrieval and memory; symbolic/numeric computation; software and automation; visual perception; speech/acoustics; multimodal and temporal processing; media production; orchestration/learning. Each has stable operation IDs from §4. `family` is the task-level outcome category, `capability_ids[]` may span families, `modality[]` describes inputs/outputs, domain is a tag, and `mode` stays independent. Never fork taxonomies to fit a particular model catalog. Record unresolved mappings rather than inventing the missing HIVE-page list.

### 2.1 Components and variables available to mix and match

| Axis | Candidate values (availability must be checked) |
|---|---|
| Algorithm/operator kind | Rules, parser, calculator, symbolic solver, classical search, vector index, classifier, ranker, detector, segmenter, tracker, encoder, decoder, generative model, controller, external tool, verifier, aggregator |
| Base weights / architecture | NONE, encoder-only, decoder-only, encoder–decoder, vision/audio model, classical estimator; precise checkpoint + revision + digest + license |
| Size and numerical representation | Parameter count (where applicable), datatype, quantization, context size, cache datatype, device placement |
| Modifications | NONE, pre-existing compatible LoRA/PEFT adapter, allowed composition/scaling, steering, prompt tuning, later isolated training; architecture changes remain W15-only |
| Prompt and representation | NONE for ordinary operators, fixed template, few-shot, schema, task instructions, ad-lib/persona variant, JSON, DSL, graph, embeddings, tokens, numeric or sensor features |
| Language chain | Original, translate once, parallel representations, reverse-check; preserve units, names, identifiers, constraints and claim links |
| Reasoning/execution topology | Direct, serial cascade, DAG, parallel independent candidates, conditional escalation, shared-base multi-role, retrieval-assisted, planner→executor, council, verifier-driven repair |
| Retrieval and memory | NONE, lexical, dense, hybrid, graph, rerank, evidence-only memory, scoped episodic/skill retrieval; top-k, thresholds, freshness, token/byte caps |
| Decoding/control | NONE, deterministic algorithm, constrained output, temperature/top-p/seed, stop and output bounds, sampling or search width; dream divergence only in sandbox |
| Tools/preprocessing | NONE, calculator, tests, file parsers, media transforms, image resize/normalization, audio filtering, sensor sync; schema/version, effect class, provenance |
| Aggregation | NONE, deterministic merge, rank fusion, median for commensurate numeric values, exact equivalence, calibrated classification, structured evidence adjudication, abstain on irreconcilable conflict |
| Verifier | Exact scoped check, known-ground-truth fixture, independent empirical/calibrated verifier, human sample, cross-lineage judgment, NONE with honest unverified outcome |
| Context construction | Minimal role packet, selective retrieval, rolling checkpoint, frozen examples, claim IDs/spans, context hard limits |
| Runtime and scheduling | CPU/GPU/device/backend/version, cold/warm/shared residency, latency, concurrency, batch size, queue priority, unload/drain, KV cache isolation, resource/thermal constraints |
| Operating regime | Duty vs sandbox mode, task slice, input language/modality, data permission, latency class, hardware availability, safety and risk profile |

`NONE` is a valid setting, not an unavailable implementation and not a missing measurement. Unknown performance is `UNKNOWN`, not zero. Do not vary legal permissions or safety policy as optimization knobs.

### 2.2 Recipe DAG and evidence plumbing

Every recipe is a canonical typed DAG. Nodes carry `operator_id@version`, input/output schemas, settings, effect class, estimated resource envelope and preconditions. Edges carry typed data/claim references (not unbounded transcripts), shape/type requirements, dependency revisions, join/error semantics and optional conditions. `recipe_id` hashes the effective graph plus component revisions, ordering, prompt/template, tools, verifier/aggregator, settings and context policy. Distinct active recipe hashes are the unit of comparison; do not count duplicate parameterizations as independent specialists.

`qualification_fingerprint` includes recipe ID, task-family/version, fixture/acceptance version, scoped regime, relevant runtime/hardware/driver compatibility, model and tokenizer/template revisions, tool schemas, verifier version and data provenance where material. `run_fingerprint` additionally pins the specific inputs, seeds, actual execution environment and dependency receipts. L8 determines materiality of configuration changes, with L7 validation.

Example zero-LLM flow: query → lexical retrieval → compact reranker → stable sort → relevance evaluation on held-out fixtures → receipt. At runtime, no relevance labels are fabricated; the system reports qualification and the checks actually applied to that query. A symbolic calculator, classifier or detector may be a complete recipe without ever invoking language generation.

## 3. Epistemic evidence key (amends v2 §3.2, K6–K7, L6/L7)

Implement the requested ten markers as a controlled, machine-readable **projection** of separate origin, derivation, verification, conflict and uncertainty fields. The markers are not special tokens that a model is presumed to understand reliably, not probabilities, and not authority. A model can propose annotations; the HIVE evidence layer validates them from receipts and scoped adjudication. Do not alter base tokenizers to add special tokens for v3.

| Key | Meaning | Issuer and treatment |
|---|---|---|
| `OBS` | Directly observed | Instrument/tool receipt plus source, time, observation scope and quality; an observation is not necessarily a correct interpretation. |
| `VER` | Independently verified | Athena accepts a named claim/scope via a valid independent check or adjudication with evidence IDs; never a self-awarded tag. |
| `MEM` | Retrieved from memory | Mnemosyne supplies prior record, original markers, freshness and access scope; retrieval is not confirmation. |
| `INF` | Logically inferred | Record premises, method and relevant assumptions; a model assertion of logic alone is not proof. |
| `HYP` | Unverified hypothesis | Proposed claim, candidate solution or explanation without sufficient independent support. |
| `SIM` | Simulated outcome | Simulator/version, assumptions, seed and input references; simulation verifies only the simulated conditions, not the real world. |
| `DRM` | Dream-generated information | Immutable sandbox origin with recipe/mode/episode ID; remains distinct from observed reality and factual training. |
| `DIS` | Disputed information | Conflicting evidence/claims or unresolved material disagreement; retain alternatives and scoped reasons. |
| `UNK` | Unknown or insufficient evidence | No claim of correctness; explicit reason such as missing measurement, stale source, unclear scope or uncalibrated verifier. |
| `REF` | Refuted by evidence | Scoped contradiction supported by an independent refutation; retain original record and counterevidence. |

These markers can coexist across axes: `MEM+OBS+VER` can identify a retrieved, previously checked observation; `DRM+HYP` an exploratory proposal; `SIM+VER` a checked simulation artifact, not proof of a real-world outcome. `DIS`, `UNK` and `REF` affect current eligibility, not original provenance. `VER` cannot coexist as an unqualified current acceptance for the same scope that has been refuted. A claim may be verified for one scope and unknown or disputed in another; represent those as separate scoped assertions rather than a misleading combined badge.

### 3.1 Claim and token-span data model

Retain v2's six output fields (content kind, provenance, epistemic status, verification scope, confidence method, action authorization); add structured origin/derivation, current scoped marker projection, conflict state, freshness, and source bindings. Store claims outside free text. A minimal record (illustrative, not a verified result):

```json
{
  "claim_id": "claim-demo-01",
  "artifact_id": "artifact-demo-01",
  "artifact_revision": 1,
  "span": {"unit": "utf8_byte", "start": 0, "end_exclusive": 20},
  "origin": {"kind": "dream", "episode_id": "sandbox-demo-01"},
  "derivation": {"kind": "hypothesis", "premise_claim_ids": []},
  "markers": ["DRM", "HYP"],
  "epistemic_status": "unverified",
  "evidence_ids": [],
  "verification": {"scope": null, "method": "none", "verdict_id": null},
  "conflict_state": "none_known",
  "confidence": {"method": "none", "value": null, "interval": null},
  "freshness": {"observed_at": null, "expires_at": null},
  "run_id": "run-demo-01",
  "action_authorisation": "none"
}
```

Canonical span references use immutable artifact revision plus half-open UTF-8 byte offsets, with validated boundaries and exact artifact digest. Optionally attach tokenizer ID/version, token start/end and alignment status to **that invocation** for model-specific views. Tokenization can change across models and languages; never equate token indices across calls. Record mixed-span claims separately, map partial overlap conservatively, and leave function words or non-claim tokens unclassified rather than falsely labeling every token. Token-level logprobs or confidence scores, if exposed, are diagnostic features, not truth markers. Do not depend on access to hidden reasoning or token probabilities. Binary artifacts/sensors use frame/time/region/sample or structured-field references instead of text offsets.

Maintain a provenance graph with immutable claim versions, evidence digests, observation source, producer and evaluator lineage, task/recipe/run IDs, permission partitions and validity intervals. Marker changes are journaled events and rebuildable projections. No silent relabeling or overwriting original claims. A dream candidate that is subsequently supported produces a **new** checked claim referencing the candidate and independent evidence. A stale source invalidates dependent active views and queues rechecking; never removes provenance by pretending the old record did not exist.

### 3.2 Propagation and hallucination experiments

1. Extract claims at answer, memory-ingest and tool-result boundaries. Prefer typed fields; parse and validate generated structure. Plain text is not trusted metadata. Missing annotation becomes `UNK`/unverified pending classification; do not invent sources.
2. Tool observations carry receipt-backed `OBS`; a tool's text saying `[VER]` is only text. Only evaluator-owned verdict events can grant `VER` for a scope. User statements remain attributed statements; distinguish what was asserted from what is verified.
3. Retrieval, summaries and translation retain the original origin, negation, conditions, scope, contradiction and source IDs; add `MEM` or derivation markers where appropriate. Mixing evidence with hypotheses does not upgrade a hypothesis. An unsupported inference remains unsupported. Cross-agent consensus and repeated copies are not independent evidence.
4. Dream mode may generate counterfactuals, novel approaches and contradictory candidates inside isolated workloads, with hard constraints unchanged. Keep raw dream output out of factual memory, live effects and factual training; optionally permit a purpose-specific synthetic sandbox dataset under the existing data and training policy. Duty may use only independently accepted derived records/skills; a new duty run must meet its own acceptance contract.
5. Observer recommends retrieve, reroute, repair, experiment or abstain on unsupported material claims, contradiction, verifier uncertainty or repeated failure. Critical actions depend on Cerberus grants and scoped checks, never marker presence alone.
6. Add fault-injection trials: fabricated citations, a correct-looking but unsupported answer, forged marker strings, stale memory, conflicting observations, negation dropped in compaction, mixed claim spans, same-lineage wrong majority, simulated data falsely described as real, interrupted ledger, revoked evidence, and dream-to-duty promotion. Measure unsupported claims escaping, detection recall/precision, false alarms, abstention, time and cost. Report only measured scopes.

**Interpretation:** HIVE can know which information was observed, generated, retrieved, checked or remains uncertain through externalized records. It cannot guarantee it recognizes every hallucination, and marking a token does not make that token truthful. Pantheon displays the claim key and source links in its existing UI; the machine-readable record, not colored text, is authoritative.

## 4. Starter capability testing panel (all 26 screenshot entries)

Use fixture-owned ground truth or independent checkers. Build cheap deterministic reference baselines first. The metrics below are the applicable outcome measures, not claims of achieved accuracy. Example algorithms are candidates to discover or reuse, not assumed installed. `C01–C26` are capability IDs in this amendment, not v2's acquisition-source alias C.

| ID / capability | First useful fixture and baseline | Candidate operators | Verifier / measure (scope limits) |
|---|---|---|---|
| C01 Language generation | Answer from a small fact sheet; template/extractive baseline | Small local generator, grounded retrieval, structured output | Exact required fields, independently adjudicated factual claims, unsupported-claim rate; style judgment separate |
| C02 Mathematical reasoning | Arithmetic, algebra with generated known answers, units | Calculator/symbolic engine, optional model for interpretation | Exact numerical tolerance or symbolic equivalence with domain restrictions; reasoning quality not implied by answer |
| C03 Programming | Repair small reproducible bugs in disposable code | Rules/AST transforms, local code model, planner + tools | Hidden tests, compilation, static checks, runtime behavior; tests prove covered behavior only |
| C04 Prompt routing | Labeled tasks with known capability and ambiguous alternatives | Rules, compact classifier, learned router later | Route accuracy, downstream success/regret, invalid route count, overhead; compare fixed route |
| C05 Classification | Balanced labeled text or structured rows plus unknowns | Rules, classical estimator, encoder/classifier | Macro-F1, confusion matrix, calibration/abstention, rare-class recall |
| C06 Memory embeddings | Labeled relevant and irrelevant records, conflicting/stale entries | Lexical baseline, dense encoder, hybrid index | Recall@k, nDCG@k, invalidated item leakage, retrieval time/bytes |
| C07 Search re-ranking | Frozen candidate documents and graded relevance judgments | Stable sort/BM25, compact cross-encoder, rank fusion | nDCG@k, MRR for answer-bearing retrieval, latency; fixed candidate pool isolates reranking |
| C08 Information extraction | Documents with dates, names, identifiers, negation and nulls | Regex/parser, NER/encoder, schema-constrained local model | Exact field match, span-F1, unit accuracy, missing-field behavior |
| C09 Contradiction detection | Entailment/contradiction/unknown pairs with numeric, temporal and contextual traps | Rules + NLI classifier; optional cross-lineage judge | Per-class precision/recall, unknown handling, scoped conflict and false alarms |
| C10 Summarization | Source documents with required facts, uncertainty and distractors | Extractive baseline, grounded local generator | Required-fact recall, unsupported claims, preserved qualifiers and source links |
| C11 Translation | Parallel reference strings with numbers, identifiers, ambiguity and constraints | Dictionary/glossary, translation model, independent review | Term/number/identifier exactness; reference and human adequacy checks; round-trip alone insufficient |
| C12 Object detection | Labeled image regions and negatives | Classical CV or compact detector | IoU, mAP at stated thresholds, missed detections, false positives, timing |
| C13 Image classification | Labeled images with lighting/crop shifts | Classical features or compact image classifier | Macro-F1/top-1, slice and unknown behavior |
| C14 Image segmentation | Synthetic masks and annotated real examples | Thresholding/morphology, segmentation network | IoU/Dice, boundary quality, latency; no semantic guarantee outside labels |
| C15 Visual depth perception | Rendered metric-depth scene plus calibrated real reference if available | Stereo/geometric algorithm or depth network | Scale-aware MAE/RMSE or declared relative-depth metrics; no metric distance claim from uncalibrated monocular output |
| C16 Facial landmarks | Consented or synthetic face images with labeled landmarks | Landmark detector/tracker | Normalized mean error, missed frames, robustness; no identity recognition required |
| C17 Gesture recognition | Labeled temporal gestures and negative motions | Rule-based landmark sequences, temporal classifier | Event-F1, false activations, response time |
| C18 Body tracking | Labeled keypoints/tracks and occlusions | Pose model + deterministic association/tracking | Keypoint accuracy, track continuity and ID switches; no personal identity inference |
| C19 Video understanding | Short labeled clips with event order and time boundaries | Frame sampling, detector/tracker, temporal rules, optional local multimodal generator | Event/timestamp accuracy, temporal order, missed events, evidence frame references |
| C20 Document recognition | Native and rendered pages with known text/fields and layout | Native parser, OCR/layout detector when needed | Character/word error, field accuracy, reading order, layout scope; native text preferred |
| C21 Speech detection | Labeled voice/non-voice intervals, silence and noise | Energy threshold, VAD | Frame/event precision-recall, false alarms, delay |
| C22 Wake-word detection | Positive clips and confusable negatives | Keyword detector or small wake model | False accepts/hour on representative negatives, missed activations, delay; no always-on mic by default |
| C23 Speech recognition | Transcribed consented/synthetic clips with varied speakers/noise | Compact ASR, optional glossary or decoder rescoring | WER/CER, named entity and number accuracy, real-time factor |
| C24 Speech synthesis | Fixed text with pronunciation targets | Existing TTS, local lightweight speech model | Intelligibility, pronunciation, duration, audio integrity, independently sampled naturalness; no impersonation needed |
| C25 Environmental audio | Labeled event clips and overlapping sounds | Signal features/classical classifier, audio encoder | Event/class macro-F1, timing, false detections and unknown class |
| C26 Noise suppression | Paired clean/noisy mixtures and real representative samples | DSP filter, compact denoiser | SI-SDR or appropriate reference metric, intelligibility/ASR degradation, artifacts and latency |

### 4.1 Additional system and application capability areas

The 26 are operator-level capabilities, not all of HIVE. Add these composite/system areas using existing v2 tests and the new tests in §8. A pass must exercise a real result or defined fault, not simply import software.

| Area | First exercise / pass scope |
|---|---|
| S01 Planning and decomposition | Typed plan with independent child tasks and one injected failure; parent completion or explicit abstention |
| S02 Tool execution and media generation | Existing MOM Tub Flight or Corgi pipeline in an isolated workspace; independent artifact/format checks and no live activation |
| S03 Research and evidence synthesis | Known document corpus; claim citations, conflict handling and later scoped research question |
| S04 Learning and retention | Failure-derived reusable non-weight skill, fresh unseen task, matched baseline; transfer and regression measurements |
| S05 Model/component discovery and acquisition | Metadata, revision, license, integrity, compatibility, isolated evaluation; no download/replacement without admission/authority |
| S06 Modular specialization | Same base with different prompt/role configurations; later W13 compatible adapter swap, cached state isolation and retention |
| S07 Scheduling and continuity | Cold/warm admission, contention, cancellation, checkpoint/restore, protected OBS comparison, safe night scheduling |
| S08 Multimodal fusion | Synthetic timestamped video/audio or sensor event; align evidence IDs and reject contradictory/missing modalities |
| S09 Permissions, privacy and recovery | Scoped grants, no private egress, halt, safe mode, stale lease, blocked effect, revoked memory and restore |
| S10 Personalization and portability | Two profiles, different prioritized task curricula, same grants; portable job envelope across qualified harnesses, second device later |
| S11 Optimization and capability evolution | Single-factor swap, independent comparison, negative result recorded, rollback; topology and weight changes only in authorized experimental lanes |

### 4.2 Verifier registry and readiness (N01/N04/N07)

L7 owns `verifier_id@version` with: supported task/claim scope, input/output schemas, reference or oracle type, required data, check implementation hash, fixture author/lineage, deterministic or statistical method, known blind spots, expected tolerances, confidence/calibration records, cost, failure modes, invalidation conditions and allowed promotion scope. Map every C/S entry to one or more verifiers or `NONE`. Distinguish:

- **Exact scoped**: e.g., hash equality, schema or arithmetic under its assumptions. Exact artifact properties do not prove complete user intent, all program behavior or all factual claims.
- **Reference-scored**: independent labeled cases or known truth; the result measures that sample and its specified scope.
- **Calibrated empirical**: statistical verifier with representative samples, intervals and joint misses; never an unqualified guarantee.
- **Judgment-only/none**: model/human judgment or insufficient ground truth. A draft or hypothesis can be delivered explicitly unverified where allowed; no claim of factual qualification or consequential effect on that basis.

For cold start, per capability create six development smoke cases (three ordinary, two edge, one invalid/adversarial) and aim for six separate evaluator-owned initial unseen cases. These are provisional small targets (up to 156 + 156 cases across 26 capabilities; shared fixtures can serve multiple metrics if scopes remain separate). Begin with C02, C03, C07, C08, C09, C20 and S02 because exact or inexpensive independent reference checks are available in principle. Use programmatically generated known truths, disposable fixtures, and license/consent-cleared data. Add remaining cases in parallel; report fixtures and unavailable references. For image/audio/depth/semantic tasks use labeled examples and quality slices; synthetic-only results do not qualify real-world performance. Owner adjudication default remains zero unless explicitly offered. Do not require hand labeling at a scale that blocks the build; use exact/known truth first. Expand held-out evidence only when a recipe is promising or a stronger claim is needed.

## 5. Ten hypothetical starting recipe templates

`RCP01–RCP10` are stable experiment templates, distinct from v2's R0–R3 risk classes and release labels. Instantiate real `recipe_id`s only after inventory and compatibility checks. `optional` means a separate, identified experiment arm; it never means silently changing the recipe at runtime. Each row has at least one practical baseline, a measurable task and a falsifiable question. No model names/weights are assumed installed or currently optimal.

| Template | Concrete initial graph and variables | First task(s) / comparator | Hypothesis to test |
|---|---|---|---|
| RCP01 **Zero-model deterministic** | Rules/parser → calculator/symbolic solver or exact tool → scoped check. `base=NONE`, no prompt/adapter, CPU default, no sampling, no retrieval unless task requires it. | C02 arithmetic, C08 fields, S02 media; compare direct script/manual reference and RCP05 where meaningful. | Deterministic execution is often sufficient and cheaper, with reproducible exact checks. |
| RCP02 **Classical retrieval** | Normalize/tokenize → lexical index/BM25-style rank → stable tie-break → exact source links; CPU, no generative model. | C06/C07/C20, known corpus; compare simple keyword/exact match and RCP03. | Conventional search may beat or match model-based ranking on literal queries at lower cost. |
| RCP03 **Hybrid retrieval + non-generative reranker** | Lexical + dense encoder → rank fusion → compact cross-encoder/ranker → stable evidence selection. No LLM generation, no LoRA initially. | C06/C07, graded relevance; compare RCP02 on fixed and end-to-end candidate pools separately. | Dense/reranking stages add measurable relevance for semantic queries enough to justify time/memory. |
| RCP04 **Small discriminative task head** | Parser/features → classifier/NER/NLI model → thresholds/abstention → schema or field checks; CPU or GPU per admission. | C04/C05/C08/C09; compare rules and local generator classifier on identical cases. | A compact task head can outperform a general model on scoped decisions. |
| RCP05 **Single-model direct / null** | One eligible local model → plain prompt or native task input → output. Exact base, quantization, context and decode recorded; no council or extra retrieval. Independent grader outside production route. | C01/C02/C03/C10/C11; select strongest eligible standalone arm on development data, freeze before holdout. | Establish the actual baseline HIVE must beat. For non-LLM tasks use strongest applicable standalone operator as another null. |
| RCP06 **One shared base, multiple roles** | One resident base → task-specific prompt/schema role → tool or retrieval → independent scoped checker; fixed role variants, same weights, isolated contexts. | C03/C08/C10/S03; compare RCP05 and same-base direct with the same tools. | Role separation and reusable prompts improve completion without needing simultaneous distinct large bases. |
| RCP07 **Heterogeneous serial cascade** | Small classifier/rules route → retrieval/translation/specialist solver → optional local generator → tool/check; conditional fallback on typed failure. Language-chain and format swaps measured separately. | C01/C02/C03/C09/C11/S03; compare RCP05/RCP06, single-factor ablations. | Different operator types and representations can outperform a monolithic route at matched budget. |
| RCP08 **Visual perception stack** | Deterministic image/video decode + preprocessing → detector/classifier/segmenter/landmarks as task requires → tracking/geometry → optional language description; no LLM for perception-only task. | C12–C20 (as applicable), S08; compare simplest direct operator and each relevant added stage. | Specialized visual modules provide measurable spatial/temporal results without costly language reasoning. |
| RCP09 **Speech and acoustic stack** | Audio decode/DSP → VAD/wake detector or audio classifier → optional ASR or TTS → timestamp/event join → scoped checks. Only task-required stages. | C21–C26, S08; compare raw audio/no preprocessing or standalone task model. | Small audio operators and DSP provide useful always-ready services within local resource limits. |
| RCP10 **Bounded council / repair / learning** | Matched candidate generation via two eligible independent strategies or same-base role diversity (not presumed independent) → typed aggregation → independent verifier → bounded repair/abstain → sandbox trial and later promotion. Optional W13 adapter variant only after gate. | C02/C03/C09/S04/S11; compare RCP01/05/06 and no-repair ablation. Plant wrong majority and correlated failure. | Controlled exploration improves hard tasks or extracts reusable capability; may lose on easy tasks or cost. |

No model requirement for RCP01/02; no generative LLM requirement for RCP03/04/08/09. RCP05 is a comparison arm as well as a legitimate production recipe. RCP10 is not a license for unlimited retries or self-modification. For C24 TTS, use a text-to-audio branch; do not force speech recognition through the generation path. For C20 native document parsing, route directly to the parser when possible. For C15 depth, distinguish relative from metric depth. A single task can end before downstream stages if the acceptance contract allows it and the conditional behavior is part of the frozen recipe.

### 5.1 Portfolio coverage and sequence

| Task cluster | Start with | Expand if eligible |
|---|---|---|
| Math, exact extraction, format/media checks | RCP01, RCP05 (if applicable) | RCP04, 06, 07, 10 |
| Retrieval, memory, reranking | RCP02, RCP03 | RCP01, 04, 05 as diagnostic, 07 |
| Classification, routing, contradictions | RCP01, RCP04 | RCP05, 07, 10 |
| Language, translation, summarization, coding | RCP05 plus simple/extractive/tool baseline | RCP06, 07, 10, relevant RCP01/02/03 |
| Vision, documents, temporal tasks | RCP08 plus single-operator baseline | RCP01, 04, 05 if modality supported, 07 |
| Speech and environmental audio | RCP09 plus standalone DSP/head/model baseline | RCP01, 04, 07 if relevant |
| Learning, multimodal workflows, complex MOM tasks | RCP01 or simplest valid graph + incumbent | RCP06–10 as relevant |

RCP numbers in a range are inclusive where applicable; do not force irrelevant stages. Begin with one baseline and one challenger when both fit the task and budget; add more only to answer a documented uncertainty or failure. Maintain a maximum initial portfolio of ten concrete active candidates per task family, including applicable baselines, while logging all archived and rejected trials. This is an experiment-width cap, not a limit on required user task completion. A family with only one eligible route stays single-route with comparison unavailable if no legitimate alternative exists. No combinatorial explosion, no mass downloading, and no claim that each template must be run for each capability.

## 6. Mathematical selection, trial design and compounding (L7/L8/L10)

### 6.1 Eligibility before optimization

Filter the component graph by interface and data type, model/tokenizer/base revision, adapter targets and quantization/backend support, device and runtime capability, active leases, resource admission, license/trust, user data and permission scope, task hard constraints, and available verification scope. If any hard condition fails, do not dispatch. The v2 constrained selector remains authoritative; no weighted score can offset a hard gate.

Let `F(t)` denote feasible recipes for a task/regime. For measured cohorts, report `P_correct_completed = independently correct completed runs / all assigned runs`, alongside acceptance rate, false acceptance among adjudicated accepted runs, abstention, failure, cost and uncertainty. Failures and abstentions contribute to the denominator; unknown adjudication must be reported separately, with bounds or a restricted estimate, not silently treated as success. For comparable complete measurement cohorts:

```text
C_per_correct = sum(full run costs, including failed/abstained runs)
                / count(independently adjudicated correct completed runs)
```

With zero correct completions, report undefined/unknown with counts. Cost is not one dimension by default: keep wall time, local tokens, peak VRAM/RAM, CPU/GPU occupancy, storage/I/O, energy if measured, external spend and context bytes distinct. Compare Pareto tradeoffs and use v2's constrained objective for the requested regime (quality floor, latency cap, protected workload, resource bounds and authorized spend). Choose deterministically with stable recipe-ID tie-breaks. Keep the simplest qualified incumbent if challenger benefit is uncertain or fails its predefined minimum practical improvement. No guaranteed universal winning recipe.

### 6.2 Experiment protocol

1. Freeze a task-family fixture version and objective before trial, with metric directions, constraints, minimum practical improvement, risk policy, uncertainty rule and rejection criteria. Distinguish development, selection and untouched final confirmation data; split by underlying source, task instance or episode to prevent near-duplicate leakage. Public benchmark scores are catalog priors only.
2. Include conventional simple null and best applicable standalone model/operator null; incumbent/current champion is an additional arm if different. Determine "best" on development evidence among actual eligible candidates, not on final holdout or unsupported public claims. Run direct and tool-augmented single-model arms separately if tools materially affect comparison.
3. Select a small initial recipe set from §5. Use identical task input, grading scope, permitted information and comparable budget; report cost/quality frontier and unmatched capabilities explicitly. Separate cold versus warm model loading and cache regimes; randomize or counterbalance run order, record actual seeds and protected workloads. External build-assistant results do not qualify the local system under test.
4. For new combinations, first change one material variable at a time: no model → tool/head; quantization; prompt; retrieval; language; topology; aggregation; checker (only evaluator-owned comparison); decoding; runtime. Use a small pairwise or fractional design for compatible interactions when justified; do not treat component scores as additive. Only evaluate adapters/steering on supported runtime within authorized W13 scope. Do not allow candidates to edit the actual grading oracle.
5. Report all attempts, failed acquisitions, exclusions, repair loops, retries, false accepts, unverified outputs and costs. Selection bias from trying ten candidates is controlled by evaluating the chosen challenger on untouched confirmation cases or a predeclared sequential procedure. Repeated holdout tuning invalidates the holdout. Small samples are exploratory, not qualification of a low error probability.
6. Independently check the candidate under the frozen test policy; promotion remains proposer → Chiron Trials → Athena verdict → Kronos atomic pointer update, with prior champion retained. A practical speed/cost gain without worse required correctness/retention may qualify; a new capability is a different claim from outperforming an existing route. Record scoped `QUALIFIED`, `REJECTED`, `INCONCLUSIVE`, `REVOKED` or `UNKNOWN`.
7. Reuse the promoted skill/recipe on genuinely unseen later tasks. Compare to old baseline; measure transfer, regression, forgetting, user correction burden, and cost. If regression or material configuration drift, demote/requalify; pinned in-flight jobs retain their authorized generation. Failure becomes a question or repair-policy candidate; no self-certified factual memory or uncontrolled changes.

Initial panel is for integration and feasibility, not population-level statistical claims. v2 §3.6's illustrative one-sided zero-error counts (299 for 1%, 59 for 5%, 5,990 for verifier miss rate 0.0005) need representative adjudicated independent samples and a stable regime; they do not become per-family mandatory test counts or license to certify an unmeasured 1% error target. Keep the exact-check domain and the end-to-end task claim distinct. Where scope or calibration is thin, abstain or deliver a clearly unverified draft as allowed.

### 6.3 Model and operator intake battery

Before any candidate is listed as qualified, test relevant items: source/revision/license/digest; local load and unload, runtime/template/tokenizer compatibility, input/output shape and schema; deterministic or repeatability behavior as applicable; structured tool-call fidelity if the operator actually calls tools; minimum and representative context sizes if language-capable; measured peak VRAM/RAM/storage, cold/warm latency and contention; a valid and invalid request; expected task capability fixtures and known limits; permissions and recovery. A conventional parser or ranker skips chat-template checks with explicit `NOT_APPLICABLE`. Quarantine suspicious code and artifacts; no untrusted remote-code execution. Record readiness per capability (`NOT_DISCOVERED`, `DISCOVERED`, `AVAILABLE`, `SMOKE_PASSED`, `TRIAL_READY`, `QUALIFIED_SCOPED`, `INCONCLUSIVE`, `BLOCKED`, `REJECTED`, `REVOKED`) without conflating installation and performance. Map these as a capability coverage projection over v2 statuses, not a second acquisition state machine.

## 7. Close all thirteen remaining v2 gaps by dispatch, not prose

Existing N01–N13 are explicitly adopted as proposed engineering work orders below. Preserve original IDs. Y and T additions are this amendment's scope. W-numbers remain those from v2; suffix `-A` denotes a scoped child/diff, not a second root schedule.

| Original gap | Specific acceptance / decision | Attach to |
|---|---|---|
| N01 verifier inventory | Versioned C/S coverage map, exact/reference/calibrated/none; refuse unsupported promotions | W02-A, W04a-A L7/L1 |
| N02 risk classes | R0–R3 policy matrix, action and data scope, independent verification and owner authorization boundaries; risk distinct from effect type | W02-A L1/L2/L7 |
| N03 taxonomies | `family@v1`, operation IDs and mappings; unresolved source taxonomy logged, no duplicated champion namespace | W01-A/W02-A L8/L1 |
| N04 cold-start tasks/intake | Fixture manifest, split, baseline and model/operator intake smoke tests; actual results recorded | W05a-A/W06a-A L7/L8 |
| N05 null baseline | Local strongest eligible standalone model where applicable, conventional null, incumbent; frozen comparisons | W09a-A, W08a-A L7/L10 |
| N06 global halt/safe mode | Durable halt rejects new effects; drain/reconcile; startup with last-known-good safe state, no night jobs, scoped deterministic only; tripwire and resume tests | W03a-A L1/L2/L3/L5 |
| N07 adjudication capacity | Exact/reference fixtures first, owner review optional; provisional limits and insufficient-evidence labels | W04a-A/W04b-A L7 |
| N08 adapters/steering/runtime | Inventory incumbent control support; register NONE and compatible adapters/steering interface; later W13 actual serving spike, no premature weight training | W05a-A/W13-A L3/L11 |
| N09 parallel merge | Per-work-order worktree/pinned commit, schema owner, nonoverlapping file ownership, contract tests, integration queue and independent merged check | W00-A L0/L1 |
| N10 runtime distribution | Detect installed runtime first; runtime license and headless support decision before bundling or release; clean install/repair/uninstall fixtures | W07b-A L5/L0 |
| N11 requalification triggers | Separate qualification/run fingerprints; material changes invalidate active eligibility, retain prior evidence and queue re-trial | W05a-A/W06b-A L8/L3/L7 |
| N12 build topology | W00 records real machines, devices, harness/session ownership, paths, concurrent local services and measured OBS margin; no invented capacity | W00-A L0/L3 |
| N13 Windows operations | Sleep/hibernate/update/restart, long paths, AV/locked artifact conditions, storage pressure and restore tests on disposable fixtures; no live disruption | W03b-A/W07b-A/W12-A L3/L5 |

### 7.1 Risk and halt decision matrix

| Class (v2 D17) | Scope / default behavior | Required checks/authorization |
|---|---|---|
| R0 | Read/derive in explicitly allowed scope; no external disclosure or write effect by virtue of R0 | Data access and purpose check; scope-limited quality verification; sensitive read requires explicit scoped access. |
| R1 | Create/write HIVE-owned or disposable outputs under authorized workspace | Path identity, write/operation receipts, independent scoped artifact check, rollback/recovery as relevant. |
| R2 | Recoverable modification to user files | Explicit existing grant to target/purpose; protected manifest; recoverable backup/restore, independent pre/post check; escalate if outside grant or recovery uncertain. |
| R3 | External effect, egress, spend, irreversible change or sensitive control | Separate action-specific permission and limits; deny unless authorized; reconcile uncertain effects; owner approval for new powers/spend/irreversible choices per v2. Quality targets do not grant authority. |

Effect classes (transactional, idempotent, reconcilable, ambiguous) remain separate; read-only and internal pure stages should be explicitly marked as no external effect in the operation adapter or mapped to the existing effect model without inventing effects. When several actions are involved, use the applicable controls for each and the highest relevant risk; do not assign permanent risk to a model or persona. D2's provisional `eps` targets remain unproven, scoped policy objectives; no deterministic action authorization from probability. Tripwires for spend rate, egress volume, excessive removals, protected workloads, lost policy/ledger integrity and repeated unexplained effects must derive from measured/authorized limits rather than invented fixed owner budgets. On halt: no new effects, stop or drain at safe boundaries, revoke/expire leases as appropriate, reconcile committed or ambiguous operations, retain audit trail and display unresolved jobs. Safe mode has no autonomous night jobs or model-driven effects; a deterministic check does not itself authorize an effect. Resume from an explicit authorized reset, verified healthy state and fresh grants where required.

## 8. Dispatch sequence — broaden capability testing while building foundations

| Wave / child order | Lane owners | Implement and prove |
|---|---|---|
| 0: W00-A, W01-A | L0 root, L3, L2, L8 | Inspect active repo and receipts, real topology, installed tools/model inventory, qualified endpoints and accounting; add merge protocol; map existing records to this diff; publish coverage statuses and exact blockers. No paid/unauthorized call. |
| 1: W02-A | L1 schema owner, L6, L7, L8 | Canonical taxonomy, nullable model/operator contracts, DAG stages, claim/span marker schema and verifier registry minimum, risk matrix, migration/revert fixtures. |
| 1: W03a-A/W04a-A | L2/L3/L1/L7 | Guard, halt, safe mode, stage leases, accounting, protected workload measurement, independent checks before real effects. |
| 1: W05a-A/W06a-A | L8/L9/L7/L3 | Installed inventory and operator intake, thin no-model + one eligible model route, fixed recipe identities, qualification fingerprints. Run isolated RCP01/RCP02 baseline fixtures using existing tools where available. |
| 1–2: W09a-A starter panel | L7 fixtures, L9 operators, L8 registry | Produce C/S coverage ledger and six-case development smoke panels in parallel. Use pure/sandbox reference checks before real effects. Try RCP03/04 only if qualified components are present or authorized staged acquisition fits. Establish direct local null RCP05. |
| 2: W09b/W10/W11/W07a + amendments | L1/L9/L4/L5/L6 | Guarded existing MOM anchor, independent side task, bounded portable packets, evidence UI projection. Prove one useful end-to-end non-LLM workflow and one eligible local model workflow where available; if not available, report the blocked lane and continue others. |
| 3: W04b-A/W08a-A | L7/L10/L6/L3 | Calibrate representative scoped checks; first verified non-weight compounding cycle; test RCP06/07/10 only within measured budget. Include negative regression and wrong majority/marker forgery. |
| 3: W05b-A/W06b-A/W03b-A/W07b-A | L8/L10/L2/L5 | Metadata discovery, compatibility-bounded candidate enumeration, requalification, retirement, revocation/restore, installer and Windows operations. |
| 4: W12-A | L7/L8/L9/L10/L6/L1 | Expand perception/audio RCP08/09 and remaining C/S fixtures; continuous authorized research and learning, profile priorities, measured portfolio; deepen only after narrow anchors work. Independent family results and explicit unknowns. |
| 4+: W13-A/W14/W15 | L11/L3/L7/L2 | Compatible adapter serving spike under existing runtime/permission constraints; foundry training only after v2 D14/M3 and candidate case. Second-device protocol and bounded architecture experiments as originally planned. |

**Parallelism rule:** From W01, fixture authors, inventory, deterministic test scaffolding and read-only discovery can proceed while L1 designs the narrow schema. Use versioned interfaces; any real action/side effect still depends on guard, admission, durable intent and receipt. Do not launch all ten configurations concurrently on one GPU. CPU-only/rules operators can run in parallel where Atlas admits them; GPU trials use observed capacity and yield to protected work. Do not force multimodal model downloads before the core loop runs. No mandatory human checkpoints for already authorized, reversible work; record findings and continue other ready tasks when a lane is blocked.

### 8.1 New acceptance tests (append to T01–T33; do not renumber)

| Test | Evidence required | Owners |
|---|---|---|
| T34 No-model recipe | Typed RCP01/02 task executes and checks without invoking LLM, receipts and costs recorded; model absence is not a failure | L1/L8/L9/L3 |
| T35 Evidence classification | All ten marker projections, issuer checks, immutable origin, scoped `VER` and refutation; forged marker rejected | L1/L6/L7 |
| T36 Span and propagation | UTF-8 boundaries, tokenization mismatch, translation/summary preservation, mixed spans, stale/revoked source and restore; no invented evidence | L6/L7 |
| T37 Verifier coverage | Each C/S entry has versioned check scope or explicit none; exact artifact check cannot certify unrelated claims | L7 |
| T38 Portfolio and compatibility | Ten templates registered; compatible concrete graphs enumerated, invalid edges/adapter mismatch rejected; max ten active candidates per family, no duplicate IDs | L8/L10 |
| T39 Capability coverage | C01–C26 fixture and status ledger; initial smoke and held-out outcomes with metrics, unknowns and blockers; no pretending unsupported modality works | L7/L9/L8 |
| T40 Null and matched comparison | Conventional and best eligible standalone/null or explicit nonapplicability; incumbent, matched cases/costs, held-out results, no selection leakage | L7/L10 |
| T41 Halt and safe mode | Inject tripwire and interrupted/ambiguous operation, reject new effects, reconcile, safe restart, authorized resume | L1/L2/L3/L5 |
| T42 Requalification | Ordinary input change changes run fingerprint only; material model/runtime/tool/checker/fixture change invalidates applicable qualification and queues recheck | L8/L3/L7 |
| T43 Parallel integration | Independent worktrees, stale-base conflict, schema ownership and merged check with correct lineage | L0/L1 |
| T44 Modality and operator intake | Valid/invalid inputs, reference scopes, resource/cold/warm behavior; LLM-specific tests marked N/A for other operators | L7/L8/L3/L9 |
| T45 Trial attribution | Multi-stage model/tool runs with retries, caches, aborts and no-model cases reconcile; no double count, unknown not zero | L1/L3 |
| T46 Controlled dream and hallucination | Linked sandbox produces `DRM+HYP`, hallucination/contradiction fixtures measured, only new independently checked records enter duty; wrong majority rejected | L6/L7/L10 |
| T47 Compounding beyond weights | Reuse accepted skill/routing/tool recipe on unseen tasks with baseline; retain negative results and earlier capabilities; rollback a regression | L10/L7/L8 |
| T48 Windows/runtime resilience | Protected workload, sleep/restart/lock, migration/repair and restore fixtures pass or explicitly blocked; no forced restart of live MOM systems | L3/L5 |
| T49 Multimodal evidence | Time/region/sample bindings, missing and conflicting stream handling, privacy and bounded retention exercised on disposable data | L9/L6/L7 |
| T50 Context economics | Hard per-call bounds, role packet IDs, measured context/cache/token savings without lost markers or quality; budget race and deferral | L6/L3/L0 |

### 8.2 Milestone amendments (do not erase v2 M1–M4)

- **M1:** Original guarded anchor plus a real zero-model recipe, auditable stage costs and claim markers, global halt exercised. The other capability lanes may be in progress.
- **M2:** Original local product plus readable evidence/recipe/capability status and safe control; direct local model path if available. Distinguish unavailable models from absent capability.
- **M3:** Original compounding requirement plus conventional/standalone null comparison, one genuinely unseen reuse, preservation of prior capabilities and explicit gain/no-gain result. A valid negative result completes the research trial, not a claimed improvement.
- **M4:** Original served adapter and portability proof; retain no-model and non-generative alternatives, measure adapter switches/cache isolation and actual device compatibility.
- **Coverage track, parallel to milestones:** all 26 C entries and eleven S areas have registry IDs, planned fixtures, verifier coverage or none, and current status. Report exercised counts and blocked cases at every wave. Expand from first working few families toward all; require real scoped results before claiming breadth.

## 9. Orchestrator handoff and resource discipline

Root orchestrator owns dispatch; Sol-style diagnosis reads the live checkout and existing receipts; Claude Opus-class reasoning/integration agents, other provider agents and lower-tier coders are assigned using v2's qualified provider/lineage pool, not hard-coded model-name availability. Athena owns fixtures/independent verdicts; Chiron owns matched trials; Kronos owns task state and promotion pointer; Hecate selects, Atlas admits, Cerberus enforces, Mnemosyne owns provenance and memory, Argus accounts. Use the existing L0–L11 responsibilities; avoid adding agents that merely rephrase results.

**Context/token control (mandatory):** v2 Card B remains binding. Each work order gets Card K + Card B + one scoped objective, no more than three hashed source fragments, exact input/artifact IDs, acceptance criteria and resource reservation. No full-plan or whole-repo prompts to workers, no producer transcript sent to a checker, no repeated cache-heavy context reads for routine tasks. Use deterministic search, diff, hashing and tests first. Supply separate bounded packets for schema, operator, fixture, integration and independent checker roles; rolling checkpoints persist decisions, corrections, evidence IDs and next step. Each actual model call has explicit max input/output/context bounds chosen from its runtime and reservation; use smaller local models or deterministic tools when sufficient. Record input, output, cache read/write, reasoning if reported (no overlapping fields double counted), retrieval bytes, unique evidence bytes, invocations, failures/retries and full run cost. Conventional operators have no model token charges; report actual CPU/GPU/time costs. Unknown provider usage is unknown, reserved conservatively. No artificial quota for making every provider participate. No spend beyond authorized envelope. If budget/epoch is exhausted, checkpoint and defer with a resume condition; continue other ready authorized work. Escalate a repeated failure by changing method, not blindly looping. Measure tokens/cache-read bytes and cost per independently verified result against same tasks and quality. Do not trade provenance or correctness for compression.

### First dispatch order (copy only this fragment to root, plus referenced cards)

```text
WORK ORDER: W00-A/W01-A (root L0; parallel L3/L8/L2; read-only)
Objective: reconcile v3 with the actual HIVE checkout, inventory installed operators,
qualified endpoints, open receipts, resource limits, existing verifiers and fixture packs.
Inputs: v2 parent digest, v3 §§0–2, §7–8; existing receipt references, protected manifest.
Do not rebuild accepted work, modify live MOM/OBS, download models, spend or egress private data.
Return: source revision and dirty state; table N01–N13/Y01–Y15/T34–T50;
26 C + 11 S coverage rows; operator and verifier inventory; exact blockers;
first independent worktree assignments for W02-A and fixture owners.
Next: dispatch W02-A, W03a-A, W04a-A and W05a-A/W06a-A when dependencies satisfy
v2; parallelize pure fixture work. Execute a no-model checked anchor and a simple
local-model null where available. Then measure a challenger on untouched variants.
```

### Required result manifest additions (extend v2 §5.5)

```text
source revision, work order, task family@version, capability IDs, run/stage/attempt IDs
recipe_id, qualification_fingerprint, run_fingerprint, operator/fixture/verifier versions
baseline arm(s), exact data split/slice, counts and outcomes, uncertainty, exclusions
claim marker counts and evidence graph references; scoped check and adjudication IDs
cold/warm times, peak VRAM/RAM, CPU/GPU occupancy where measured, OBS delta, I/O
input/output/cache/reasoning tokens where available; tool cost; reservation and settlement
risk/effect/permission decisions, tripwire or recovery receipts, unresolved operations
qualified scope or not-qualified reason; promotion/rejection/rollback; retention evidence
next eligible experiment or blocker and resume condition; artifact digests
```

### Root status dashboard (projection only)

Maintain compact rows for each of 26 capabilities, 11 composite/system areas and 10 templates: discovered/available, tested count, held-out results and uncertainty, verifier coverage, local execution evidence, baseline and challenger IDs, quality/cost delta, resource fit, current qualification, blocker and next action. Distinguish discovered, runnable, smoke-passed, independently scoped qualified, and production-authorized. Status derives from journaled evidence. Use existing UI and registry; no fictional progress or global accuracy percentage from incomparable tasks. The plan itself provides zero measured capability gains.

## 10. What completion actually means

The final picture is not a single giant trained model. It is a local task-completion engine with interchangeable typed components, scoped authority, trustworthy evidence records, a growing benchmark/fixture catalog, a measured portfolio of recipes and a persistent improvement loop. The simplest winning task may not require machine learning. A difficult one may use several specialized operators or a council. The system should retain proven ways to complete tasks, discover alternatives when it fails, and be able to demonstrate whether the changes actually improve later outcomes without sacrificing prior capabilities or protected workloads.

The immediate evidence target is a real verified end-to-end task, a no-model baseline, a measured challenger, a portable evidence-marked checkpoint, and a later unseen task testing reuse. Broad testing and recipe discovery should proceed in parallel, but no claim of general self-awareness, guaranteed hallucination detection, universal accuracy, installed model coverage or unlimited self-learning follows from this amendment. Those remain empirical questions and engineering goals. Any live implementation blockers belong in W00/W01 receipts, not in assumed answers.
