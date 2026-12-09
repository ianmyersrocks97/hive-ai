# Research → claims → action → procedure (Prompt 06)

Extends the existing work-order composition path (`src/hive/compositions.py`), the Store-backed memory (`src/hive/memory_store.py`) and the reader helpers (`src/hive/research_tools.py`). No new table, queue, daemon, database or research engine. Work orders run through the ordinary queue/registered supervisor as before.

## Order fields (additive)

```json
{"goal": "...", "input": "D:/.../gala-v1",
 "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}],
 "research_sources": ["gala.css", ".research/gala-mirror.css", ".research/site_tools.py", "https://www.w3.org/TR/CSS2/syndata.html"],
 "composition": {"mode": "local",
                 "required_sources": [{"source": "gala.css", "question": "Which font files does the CSS reference?"},
                                      ".research/gala-mirror.css", ".research/site_tools.py"]}}
```

- `research_sources` (existing): authorized relative paths under `input` or credential-free public HTTPS, at most six.
- `composition.required_sources` (new, optional): each entry is an authorized source string or `{source, question<=600}` (question defaults to the goal). HIVE fetches each one itself before any action of every step, or re-validates an earlier fetch of this job. A required source that cannot be read blocks the work order (`required research source unavailable before action: ...`); the failed read is kept in `composition.failed_reads`. Works in `local` and `replay` mode.
- `require_research` (existing) keeps its meaning: in local mode no action until at least one evidence item exists.
- Required/refresh reads are bounded by the authorized source list. They are counted in `composition.usage.source_reads` but are not charged against the `source_reads`/`tool_actions` recipe ceilings. Model-requested reads keep the old ceiling, which an authorized campaign lifts, the same way it lifts model calls/tokens, unless the order sets `limits.source_reads` explicitly.

## Freshness

- **Logical source identity** = the source string (relative path or URL) plus its raw sha256. A local source is re-hashed under the current job's input root, so the same bytes in a different root count as the same revision. An HTTPS source counts as live only for evidence this job fetched under its current execution generation and requirement revision. A new job, or a restart that starts a new generation, fetches it again.
- Fetching the same source with the same question is not proof of freshness: a reused read must still match the live hash.
- Before every decision, HIVE refreshes required sources and every authorized source that a retrieved claim or procedure depends on and whose revision is not live. An unchanged local dependency is re-validated by its hash, with no refetch. A claim whose support moved gets a successor version (see below).
- **Dispatch boundary:** the selected action and its exact basis (fresh evidence refs, source revisions, claim versions, procedure, reuse kind) are committed under the execution fence before any effect (`composition.decisions[i].research_basis_ref`, `composition.dispatch_basis["step:attempt"]`). Committing re-hashes every basis source. The work-order tool packet carries `research_basis {ref, claims[id@version], sources, procedure, reuse_kind}` and re-hashes the sources again. A moved source refuses the effect: `research source X changed after selection`.
- A replay of a research-dependent procedure whose basis is stale is **refused** after the refresh (`research-dependent replay refused after refresh: ...`, recorded in `declined_reuse`). It never falls through to a default action.

## Claims (`memory/claims`, artifacts `hive-claim-v1`)

- The local proposer's action reply may carry `claims: [{claim_id|null, assertion, basis: extract|interpretation, supports: [{evidence_ref, passage_id}]}]`. When evidence is listed, the schema requires the key; the list may be empty. Supports are validated by `research_tools.validate_support` against this job's live fetched evidence. Bad, forged or unknown support is refused and recorded in `composition.refused_claims`, and the claim is not written.
- Status: `source_supported` only for an `extract` whose assertion appears verbatim (whitespace-normalized) in a cited passage. An interpretation, or uncited text, is `working`. A valid citation does not certify arbitrary text.
- Confidence records `support_groups` from `support_groups()`. Mirrors or copies (same origin or the same raw/rendered bytes) count once. `independence` is always `not_established`.
- A correction reuses a `claim_id` the task was shown and is compare-and-set against the version the model saw (`StaleVersion` otherwise). Each correction is an immutable successor version (`parent`/`supersedes`); the head points at the current one, and all versions remain in `versions`. An exact duplicate is a no-op.
- On refresh, a claim whose source revision changed is re-read: an extract still present verbatim is re-supported; otherwise the successor is `unsupported_at_revision`, naming the refreshed evidence (absence from the re-read passages is not proof the source contradicts it). An interpretation stays `working` and gains an open question.
- An observer-VERIFIED job that used a claim appends an `outcome_reviews` entry. This never changes the claim's status or text.
- `MemoryStore.store_verified(..., provenance={"kind": "claim"|"skill", ...}, verified=True)` now requires `provenance.version_ref` to point to a `source_supported` claim version or a `checked` procedure version. A caller's boolean alone is refused.

## Procedures (`memory/procedures`, artifacts `hive-procedure-v2`)

A procedure is captured only inside the canonical VERIFIED terminal transaction. Its contract records:

- `procedure_id` and `family`
- actions and capabilities
- preconditions
- typed `input_parameters`
- `tool_identity`: registry pins, built-in `site_tools.py` sha, reader `research_tools.py` sha, evidence/reply schema
- dependencies: claim id → version ref, and evidence sources
- failure conditions (rejected observations plus stale conditions)
- `fallback`

`check_refs` are the deterministic observers' accepted observation refs; model checker refs are kept separately and are not grounding. A new version (with `parent`) is written only when the contract changes, for example after a claim correction. Every grounded use is appended to `applications`, with `reuse_kind`, input manifest digest, source revisions and claim versions. The legacy family procedure record (`composition/family/<f>.procedures`) keeps its old fields and adds `procedure_id`, `procedure_version`, `procedure_ref`, `depends_on_claims` and `tool_identity`. Old incumbents (`skill/rec/*`, older composition records) are untouched; records without the new fields keep their old evidence-hash rule.

A procedure is applicable only when all of these hold:

- its tool identity is equal;
- every dependency claim is current, freshly supported and not `unsupported_at_revision`;
- each evidence source either matches its live revision or is covered by a fresh dependency claim.

Reuse labels (`composition.reuse_kind`; the legacy `reuse` field is kept):

| Label | Meaning |
|---|---|
| `exact_replay` | Replay mode; same input manifest and the same source revisions |
| `parameterized_reuse` | Replay mode; different typed inputs, preconditions revalidated |
| `model_directed_adaptation` | A local model decision citing an applicable procedure |

A model citation of a stale procedure is recorded as `declined_reuse`. The action proceeds without a reuse label. Automatic improvement comparison still excludes research-dependent orders.

## Retrieval for a later worker (after restart)

```powershell
python -m hive --store STORE task knowledge                      # all current claims + procedures (compact)
python -m hive --store STORE task knowledge --source gala.css    # claims supported by one logical source
python -m hive --store STORE task knowledge --family FAMILY --text "vt323"
python -m hive --store STORE task knowledge --ref artifacts/<sha>.json   # expand one exact version/evidence/basis
```

Python: `hive.memory_store.retrieve(store, family=None, source=None, text=None)`; expand any ref with `Store.read_artifact`. The output contains, without passages or report text:

- current versions: status, basis, assertion (300 characters at most), sources with revision, confidence level and support-group count, open questions/disagreements, number of outcome reviews;
- `ref` and `history` refs for expansion;
- procedure versions, actions and application reuse kinds.

## Not covered

- No live web search; discovery stays "unavailable; direct authorized source retrieval".
- An HTTPS document whose top-ranked passages move can make an extract `unsupported_at_revision` even if the text still appears elsewhere in the document.
- Claims belong to a tool family and knowledge scope (default input root; explicit scope for related roots). Running an old-revision input inside that scope refreshes the claim against that revision; history keeps both.
- No model-weight learning; a single transfer case is not a general accuracy/efficiency claim.
## Explicit scope and dispatch freshness

Research claims default to the immutable order's input-root scope. To authorize transfer across related roots, set the same nonempty `composition.knowledge_scope` on both orders. Tool family, scope, source authorization and live bytes must match; same relative filenames alone do not authorize transfer. Old nonresearch procedure formats remain readable.

Verified claim/skill memory values must equal their registered supported assertion or full checked record and match its provenance kind/origin. Dispatch revalidates claim head, source bytes, tool/reader/schema identity and procedure applicability at selection and under the final work-order dispatch transaction. A moved basis refuses the effect; changed research context cannot reuse a cached old decision.
