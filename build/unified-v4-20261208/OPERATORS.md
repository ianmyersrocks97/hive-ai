# HIVE v4 zero-model deterministic operators

Implementation: `src/hive/pantheon_operators.py` (pure stdlib, no other HIVE import). Tests: `tests/test_pantheon_operators.py`.
Fixtures: `configs/pantheon-fixtures/<tool_id>.json` (resolve with `hive.resources.config_path("pantheon-fixtures", "<tool_id>.json")`).
Base: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f`. Nothing here is wired into `work_orders`, `pantheon_runtime` or the CLI; the integrator owns that.

**Status: runnable operators and synthetic smoke fixtures. Nothing is qualified.** No claim, `VER` marker, grant or readiness change is minted. Capability readiness in `configs/pantheon-capabilities.yaml` stays `UNKNOWN`/`verifiers: NONE`. The manifest fingerprints identify the code; they say nothing about accuracy beyond the stated fixture scopes.

## Dispatch API

```python
from hive.pantheon_operators import run_operator, list_tools, tool_metadata
env = run_operator("pantheon.arith", {"expression": "10/4"})   # or "hive:tool:pantheon.arith@1"
```

`run_operator` never raises on bad input: unknown tool, schema errors, limits and parse problems come back as `status: "refused"` with a stable code. Output is canonical JSON-safe, deterministic, and has no clock, randomness, network, file or process effects.

CLI (for the existing registered-subprocess runner; the integrator confines paths):

```
python -m hive.pantheon_operators <tool_id> <input.json|-> [output.json]   # no output path = stdout
python -m hive.pantheon_operators --list
```

Exit 0 for `ok` and `refused` (malformed input JSON, floats, duplicate keys and NaN become refusal envelopes). Exit 2 only for bad argv or unreadable/unwritable files.

## Envelope (`hive-pantheon-operator-result-v1`)

```
schema, status ("ok"|"refused"), tool_id, result (object|null), refusal ({code,message}|null),
manifest: { operator, capability, capability_name, tool_version,
            fingerprint: {module_sha256, spec_sha256, python},
            input: {canonical_sha256, bytes, raw: [{name, sha256, bytes}]},
            result_sha256, limits }
```

- `module_sha256`: SHA-256 of the operator source file. `spec_sha256`: hash of that tool's public metadata (id, version, schemas, scope text, limits). `python` is the major.minor, because `pyast` follows the running grammar.
- `input.canonical_sha256`/`bytes`: canonical (sorted keys, compact, UTF-8) input mapping. `raw[]`: SHA-256 and size of every decoded raw payload (text, base64 bytes, each candidate). Raw content stays with the executor.
- `result_sha256`: hash of the canonical `result`, or of `refusal` when refused.
- Limits: canonical input at most 64 KiB, response at most 60 000 bytes (under the 64 KiB `work_orders` adapter cap), depth 12, 20 000 nodes. Refusal codes: `invalid_input`, `input_too_large`, `limit_exceeded`, `output_too_large`, `parse_error`, `unsupported_format`, `unsupported_input`, `division_by_zero`, `unknown_tool`.

## Tools, capability mapping and scope

| Tool ID | Capability | Kind | Supported | Explicitly unsupported |
|---|---|---|---|---|
| `pantheon.arith` | C02 Mathematical reasoning | calculator | `+ - * / // % **`, parentheses, ASCII decimal literals, integer exponents ±256; exact rationals, no `eval` | word problems, algebra, units, floats/scientific notation, reasoning quality |
| `pantheon.pyast` | C03 Programming | parser | parse-only syntax validity, function/class/import inventory, flagged dynamic calls (`eval exec compile __import__ os.system os.popen subprocess.*`), required-function presence | execution, tests, correctness, repair or generation, other languages |
| `pantheon.lexrank` | C07 Search re-ranking | classical_search | rerank a frozen pool with `naive_substring` (baseline) or `tokenized_bm25` (challenger); NFKC+casefold tokens; char-span provenance; stable ties | retrieval, semantics, stemming, relevance claims |
| `pantheon.fields` | C08 Information extraction | parser | JSON by explicit path list, CSV by header name; UTF-8/BOM; exact decimals as text; pointer/row/line provenance; optional strict type check | free text, date/unit normalization, fuzzy keys, duplicate JSON keys, ragged CSV |
| `pantheon.contradict` | C09 Contradiction detection | rules | two structured claims; labels `contradiction`, `agreement`, `consistent`, `not_comparable` (the explicit unknown); negation, time interval, scope and unit kept | natural-language sentences, truth, entity resolution, unit conversion |
| `pantheon.docparse` | C20 Document recognition | parser | native UTF-8 text, Markdown (ATX headings, lists, pipe tables, fences), HTML (h1-6, p, li, pre, table); source reading order; line provenance | **PDF/images/scans are refused: no OCR and no PDF parser**; geometry/layout, setext headings, nested tables |

Result bodies (stable keys, for exact-JSON-reference and required-field checks):

- `arith`: `canonical, numerator, denominator, is_integer, decimal` (big ints as strings; `decimal` null when non-terminating).
- `pyast`: `syntax_valid, error{message,lineno,offset}|null, node_count, line_count, functions[{qualname,lineno,async,args,decorators}], classes[], imports[], flagged_calls[{name,lineno}], missing_required[]`.
- `lexrank`: `method, total_candidates, ranking[{id, rank, score("x.xxxxxxxxx"), matched_terms, spans, text_sha256, source_index}]`.
- `fields`: `format, bom_stripped, complete, missing_required[], records[{row, fields[{name, found, type, value, error, provenance}]}]`. Non-integer JSON/CSV numbers are `{"decimal": "1.50"}`.
- `contradict`: `label, reasons[], context{comparable, time_overlap}, claims[2 normalized]`.
- `docparse`: `format, bom_stripped, text_sha256, char_count, block_count, blocks[{index,type,level,text,line,line_end,rows,ordered}], skipped_script_style, ocr:"not_supported", reading_order`.

## Smoke fixtures

Six lanes, 7 to 9 cases each: 3 ordinary, 2 edge, invalid/adversarial refusals and exactly one `heldout_reuse` case marked `public_synthetic` (this is a public unseen-shape reuse example, not the private evaluator holdout, which was not read). Each file declares `scope`, `acceptance_version: "v4-smoke-1"`, `not_qualification`, and per-case `input` plus `expected` (exact or `compare: subset`). No pass booleans exist, and a test rejects such keys. Expected values were derived by hand, not by running the operators. `pyast` SyntaxError text and offset are interpreter-specific and are not compared.

Baseline vs challenger (`pantheon.lexrank`, same inputs, six scored synthetic cases with gold top-1): `naive_substring` 3/6, `tokenized_bm25` 6/6. The traps (case, hyphen, compound word, ß/SS) were written to hurt the baseline, so the gain exists by construction and does not predict real corpora. On the three cases without traps the arms tie. BM25 scores are checked against an independent reference implementation in the test.

## For the independent verifier

An independent check should not call these functions. Useful facts: every output is a pure function of the input mapping; fixture `expected` blocks are hand-written references; `lexrank`/`arith` have simple external oracles (a separate BM25, `fractions.Fraction`); `fields` can be checked with stdlib `json`/`csv`; `pyast` with `ast.parse`; `result_sha256` plus `raw[].sha256` let a verifier bind a result to its exact input bytes.

## Tests

```
cd C:/hive-work/cmp
python -m pytest tests/test_pantheon_operators.py -q            # 96 tests
python -m pytest tests/test_pantheon_contracts.py tests/test_pantheon_runtime.py tests/test_pantheon_projection.py tests/test_work_orders.py tests/test_site_tools.py tests/test_pantheon_packaging.py -q
```

Coverage: all fixture cases through real dispatch, both lexrank arms, a 400-expression generated arithmetic oracle, no-execution proof for `pyast`, static import/call scan (no process, network, `eval`), adversarial bound/time probes, envelope and hash recomputation, base64 versus text hashing parity, and the CLI through real subprocesses (module entry, stdin, files, refusals, exit 2, `--list`, 64 KiB output).

## Known limits

Python's `str.casefold` and NFKC define "same word" in `lexrank`/`contradict`; locale-specific rules are not applied. `contradict` treats multi-valued properties as compatible unless `single_valued` is true. `docparse` Markdown is a deliberate subset, not CommonMark. A 64 KiB input cap means large documents need an executor-side split. The module fingerprint is of the whole file, so any edit changes every tool's fingerprint.
