# P06 reader/evidence result

Worker: Claude Sonnet 5.5 (`claude-sonnet-5-5`) via Claude Code in T3; no nested agents; token/cache usage unknown. First command proved root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (unchanged at the end; no reset/rebind/worktree).

## Files and hashes (sha256)

| file | state | sha256 |
|---|---|---|
| `src/hive/research_tools.py` | modified (was `d9b13051…43b2d9`, clean vs HEAD) | `a20c89fe45b2840e9f6db4507bf3426593e910949aa8e40e4e78ffd45b3ce2b1` |
| `tests/test_research_evidence.py` | new | `d3c6b8984dd06886d30c7e328d5ca64859ce23121599fb3b6bd857ba8c3ab42f` |

Only these two plus this report were written. Standard library only. No Store, task, control, resource or engine change. Opus-owned files untouched. Wrapper also left `p06-reader-evidence{1..4}-*.xml` junit files in `cohesive/` (its own admitted output).

## API

`read_source(source, input_root, question, timeout=15)` — signature and every old field unchanged (`schema:1, sha256, bytes, resolved_url, supporting_passages[{text_line,passage}], provenance, status, …`). Confinement, link refusal, 256 KiB cap, HTTPS/public-host/redirect-host checks untouched. Additive fields:

- `evidence_schema: 2`, `transport: "https"|"local_file"`
- `resolved_source` (final URL, or resolved local path), `canonical_origin`
- `raw_sha256` (== `sha256`), `raw_bytes` (== `bytes`), `rendered_sha256`, `rendered_chars`
- `rendered_locator` (semantics, below), `limitations` (`["source_date_unavailable"]` when no date)
- each passage adds `passage_id`, `passage_sha256`, `locator`

Behavior change (bug fix): overlapping identical windows on tiny documents are no longer returned twice (duplicates would collide on id).

Rendered-text locator `rendered_lines_v1`: rendered text = non-empty stripped lines (HTML: script/style dropped; `<title>` text is included, as before) joined by `\n`. `rendered_sha256` hashes that UTF-8 string. `line_start/line_end` are 1-based inclusive line indexes; `char_start/char_end` are 0-based code-point offsets into it; `passage == rendered[char_start:char_end]`; `truncated` says the window was cut. `text_line` (old field) is the centre line.

Passage id: `"ps-" + sha256(rendered_sha256 \n line_start \n line_end \n passage_sha256)[:16]` — content-addressed, stable across re-reads and independent of the question. Legacy: `"pl-" + sha256("legacy" \n raw_sha256 \n text_line \n passage_sha256)[:16]`.

`canonical_origin`: https URL with lowercase host, default port/fragment dropped (query kept); local path becomes `file:///<normcase path>`.

### normalize_evidence(record) -> dict
Deep copy with original fields preserved plus the envelope. Refuses (`ValueError("evidence refused: …")`) on: non-mapping; `provenance != "retrieved_source"` or `status != "source_supported"` (snippets/recollection); missing source/question; missing/malformed sha256 or bytes; missing/unparseable `retrieved_at`; non-string `source_date`; empty/malformed passages; unknown `evidence_schema`. Schema‑2 records are fully re-verified (origin recomputed, passage sha/id/locator recomputed, rendered hash well-formed, duplicate ids). Legacy schema‑1 genuine records are accepted with `normalized_from:"legacy_schema_1"`, `rendered_sha256:null`, `limitations` ⊇ `legacy_no_rendered_hash, legacy_locator_unverified` (+ `legacy_local_path_not_resolved` for local sources, + `source_date_unavailable`), and passage `locator:{kind:"legacy_text_line", …limitation}`. Idempotent. Limit: structural only — a hand-built record with self-consistent hashes cannot be told from a real fetch; Store immutability is what guards that.

### validate_support(evidence_by_ref, supports) -> list
Each support must be exactly `{evidence_ref, passage_id}` (extra keys such as a caller-supplied digest are refused). Unknown ref, passage not in that record, un-normalizable evidence, or non-list/non-mapping shapes refuse. Duplicates collapse (first order kept); `[]` → `[]`. Output item:

```json
{"evidence_ref":"art-1","passage_id":"ps-3f…","passage_sha256":"…","canonical_origin":"https://docs.example.com/guide",
 "resolved_source":"https://docs.example.com/guide","source_sha256":"<raw>","rendered_sha256":"<rendered|null>",
 "locator":{"kind":"rendered_lines_v1","line_start":2,"line_end":4,"char_start":12,"char_end":88,"truncated":false},
 "retrieved_at":"2026-12-05T01:02:03+00:00","limitations":[],"check":"passage_membership_only"}
```
Membership only — not semantic verification.

### support_groups(evidence_by_ref) -> list
Union-find over refs sharing `canonical_origin` OR identical `raw_sha256` OR identical non-null `rendered_sha256`; legacy and v2 mix. Sorted, deterministic, refuses on any bad record. Item:

```json
{"group_id":"sg-…","evidence_refs":["r1","r1b","r2"],"origins":["file:///…/a.txt","file:///…/mirror.txt"],
 "content_sha256":"<raw hash, or hash of sorted raw hashes if one origin changed over time>",
 "raw_sha256s":["…"],"rendered_sha256s":["…"],"independence":"not_established"}
```
(`raw_sha256s`, `rendered_sha256s`, `independence` are extras beyond the agreed four keys.) Same origin with changed content stays one group; distinct groups are not proven independent.

## Verification (wrapper `p06-check.py`, cwd `C:/hive-work/cmp`, 64 MiB scratch each, all RELEASED)
Final run `reader-evidence4`: `tests/test_research_evidence.py tests/test_compositions.py tests/test_work_orders.py tests/test_task_context.py` → **90 passed** (incl. existing confinement/size/content-bound and composition research tests; reader tests ≈ 50 cases: envelope+locator char reproduction for text and HTML, id stability, faked-transport HTTPS redirect origin, legacy limitations/idempotence, 16 malformed-legacy and 10 tampered-v2 refusals, forged/inexact supports, snippet refusal, mirror/alias/changed-origin/legacy-mix grouping, determinism). Earlier runs 1–3 caught: Windows CRLF in my test fixtures, duplicate-window ids (fixed in `read_source`), a locator tamper gap (char range vs text length now checked), and a wrong HTML expectation. Not run: full 212-test baseline, no live network, no canonical/inference/control work.

## For the integrator
- Existing stored legacy artifacts remain usable via `normalize_evidence`/`validate_support`; new `read_source` artifacts are schema 2 (store those).
- `compositions._evidence_packet` still works (reads old fields) but should expose `passage_id` so models can cite supports.
- Retrieved text is data only; nothing here executes or follows it.

Release: I hold no locks, scratch, processes or reservations. No interface mismatch requiring divergence.
