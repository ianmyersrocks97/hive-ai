# V-07 report: site.ref-resolve 1.1.0 (honour `<base href>`)

Campaign c5d-20261128. Role: independent evaluator / fixture author. No model calls, no commits, nothing under `capabilities/` or `evaluator/` changed; only new files.

## Files (all new)
- `capabilities/site.ref-resolve/contract-1.1.0.json` (proposed; `contract.json` untouched). `capcontract.validate` accepts it; pin 56d7e215...01a4.
- `capabilities/site.ref-resolve/suite-1.1/{spec.md,oracle.py,gen_public.py,gen_private.py,baseline.py}`
- `build/campaign-5d/ANSWERS_1_1.json` (sha256 only: old 1.0.0 answer sha beside the 1.1.0 sha, per release), this report.
- Private answers: `C:/hive-work/eval-private/c5d-1.1/<id>/{reference-table-1.1-<commit>.json,expected-broken-refs-1.1-<commit>.json}` for A-2633d9b, A-0b3854a, A-e3fcce6, A-fd6d09b, AF1-AF4, P1-P4.

## Contract
Same schema (v2), evaluator `evaluator/g2/evaluate.py`, harness, image and imports (json, base64, re) as 1.0.0. `version` 1.1.0, `inputs.types` [raw_reference_table, site_pages], arity [2,2], `limits` max_files 2, max_file_bytes 2097152, **max_total_bytes 2097152** (the schema maximum, so it cannot be raised; real inputs peak at 476 KB), `pin_files` and suite_ref -> suite-1.1, `compatibility.contract_min` 1.1.0.

## Rules chosen (full text in spec.md)
- Inputs: exactly 2 files, told apart by `schema` (raw-ref-table-v1 + site-pages-v1), any order or name. ERROR: not one of each, commits differ, bad JSON, invalid table (as 1.0.0), pages not a list of {path,text} strings, duplicate page path.
- A page has a base only if it is HTML (.html/.htm any case) and present in the pages doc. CSS pages, other pages and rows of absent pages: exactly 1.0.0.
- Finding it: extract rules (strip comments, then script bodies; style bodies skipped), start tag named exactly `base` (so `<basefont>`, `<base-x>` are not), first one with a readable quoted `href` decides (even if empty); later tags ignored. Trim; empty = no base.
- Interpreting B (classified like any reference): anchor-like (`#x`, `?x`) = no base; `//` or scheme = base class external/scheme; escapes the root from the page dir = base class escapes-root; local = base directory (a path not ending in `/` drops its last segment, as a browser does).
- Effect: only RELATIVE site paths change. Base directory: resolve from it instead of the page dir. Base class (external/scheme/escapes-root): the row gets that class, target null. Root-absolute, anchor, external, scheme refs unchanged.
- Chosen edge rules and why: escaping or external base turns relative refs into that class rather than ignoring the base, because ignoring it would silently produce wrong "local" targets for a page whose real requests go elsewhere; this keeps the checker honest (it no longer reports them missing, since non-local classes are not checked, and escapes-root is still reported as before for the escaping case).
- **The base tag's own row (found by real data, see below):** the extract oracle lists the `<base>` tag's own `href` as a row. It is relative to the page address, not to the base. Rule: the FIRST row of the page (table order) with kind `href` and raw exactly B is resolved with no base; every other row follows the rules.

## Self-check
- gen_public: 10 cases (4 hand-written: worked real `play/x/index.html` shape, base forms, edge classes, decoys/first-wins; 3 random; 3 ERROR). Oracle equals the hand-written truth on all 10 on the first run. Public cases cover: relative, root-absolute, no trailing slash, `.`/`..` last segment, percent-encoded base, query/fragment on base, empty/whitespace/anchor base, external/scheme/escaping base, multiple base tags, base in comment/script/style, unterminated comment/script, `<basefont>`, `<base-x>`, unquoted href, uppercase tag/attr/extension, CSS page, .txt page, absent page, duplicate raw (first exempt, second not).
- gen_private: `generate`, `set_sha`, `--out/--seed` as 1.0.0; 24 cases (about 5 ERROR kinds of 9, rest valid, most pages with a base). Deterministic per seed (same sha twice). 1440 cases over seeds 0-59: by-construction truth equals oracle every time. Seed 20261128: set sha ee5f5b45...8aca, n 24.
- evaluate.py ran the 1.1.0 baseline on that set (separate `python -I`, container): FAIL, 0/24, run_error none, container_runs 1.
- Determinism: oracle output identical for swapped file order and on repeat (asserted per release).

## Real-data truth check
Raw tables = 1.0.0 extract oracle over the saved site-pages (byte-identical to the stored raw tables). Old tables and broken-refs reproduce the stored 1.0.0 answers byte for byte (8 manifest shas match). 1.1.0 = new resolve oracle, then the 1.0.0 ref-check oracle.

| release | old broken | 1.1.0 broken | rows changed |
|---|---|---|---|
| A 2633d9b | 57 | 0 | 64 |
| A 0b3854a | 58 | 1 | 64 |
| A e3fcce6 | 57 | 0 | 64 |
| A fd6d09b | 58 | 1 | 64 |
| AF1 a227ea7 | 57 | 0 | 64 |
| AF2 249af79 | 57 | 0 | 64 |
| AF3 74af63b | 57 | 0 | 64 |
| AF4 4f66fcc | 58 | 1 | 64 |
| P1 c6264a5 | 58 | 1 | 64 |
| P2 bc5ebf5 | 58 | 1 | 64 |
| P3 35c9776 | 58 | 1 | 64 |
| P4 0a0c5a8 | 58 | 1 | 64 |

The 64 changed rows are the 6 `play/*/index.html` pages (corgi, djscratch, fuel, girlfriend, goon, war-room) with `<base href="../../tv/">`; they now resolve under `tv/` (excluded prefix, so out_of_scope, not broken). The only remaining broken ref, in 0b3854a, fd6d09b, AF4 and P1-P4: `apps/coach/index.html` `./signin.html?return_to=%2Fpose.html` -> `apps/coach/signin.html`, reason `missing`. It is the V-06 finding (hidden link, 404 live, no unique target), a real missing file, not a resolve error. The other five releases have 0.

First attempt (without the base-tag-own-row rule) left 6 extra "escapes-root" rows (`../../tv/` resolved against itself); the own-row rule fixed it.

## Ambiguities and notes
1. Own-row exemption is positional (first matching href row), because the table has no tag identity. An earlier `href` row with the same raw as B (e.g. a `<link>` before `<base>`) would take the exemption instead. Rare; stated in spec.
2. A base without a trailing slash (`../tv`) drops its last segment (browser behaviour); a proposer may expect it to be a directory. Stated explicitly with example 2.
3. `\b` for script/style versus "name up to whitespace, / or >" for base: `<script-x>` is read as a script start tag by the extract rule, as in 1.0.0, but `<base-x>` is not a base. Not exercised by generators (no `script-x`).
4. href attribute lookbehind uses regex `\s` (unicode whitespace) like the extract oracle; trimming uses ASCII whitespace. Not exercised.
5. The pages doc commit must equal the table commit (ERROR otherwise); the pages doc `pages` count is not compared with the table `pages`.
6. A base row in a page with an external base is the page's own row; for an escaping base it also resolves from the page dir, giving escapes-root, reported broken as before. That is a real defect signal, intended.
7. Max total input 2 MiB (schema ceiling) vs a 1.9 MB export limit per file: a very large site could exceed it; current releases are under 0.5 MB.
8. `ANSWERS_1_1.json` keys original A by `A-<commit>` (no manifest sha exists for them in 1.0.0; old sha is of the stored answer file).
