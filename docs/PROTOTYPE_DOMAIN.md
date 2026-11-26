# Prototype domain: the public MOM Inc website (site.* capabilities)

Branch `build/p-b`, base `60a2474`. Fixture author: Sol-B (a conductor-side agent, not Ian). This adds a real-data domain for the three prototype demonstrations
(`docs/PROTOTYPE_PLAN_M3_M5.md` 3.1; preflight T02, T13, T20). It adds contracts, independent suites and type rows only. There is no adapter anywhere in the repo:
the local model writes each adapter later through the normal discovery path, and the hidden fixtures decide admission.

## 1. Real inputs and the export script

Source: two releases of the public site, read-only, in `D:/HIVE-operator-inputs/mom-site/` (`2633d9b` is older, `0b3854a` newer; scope, excluded sections and
over-5 MB files in `<commit>.SCOPE.json`). `scripts/export_site_inputs.py <snapshot_dir> <scope_json> <out_dir> [--committed-at ISO] [--derive]` writes, byte-for-byte
deterministically (sorted keys, LF, no timestamps of its own), nothing synthetic:

| File | Schema tag | Content |
|---|---|---|
| `site-manifest-<commit>.json` | `site-manifest-v1` | `commit`, `committed_at` (UTC, from `git log` of the site repo), `excluded_prefixes` (the scope's excluded top-level sections as `name/`, plus the two over-5 MB files by path), `files:[{path,bytes,sha256}]` for every file on disk |
| `site-pages-<commit>.json` | `site-pages-v1` | `commit`, `subset`, `pages:[{path,text}]` for every `.html`, `.htm`, `.css` file |
| `reference-table-<commit>.json` (`--derive`) | `ref-table-v1` | the `site.ref-extract` oracle run over the pages: a derived real input for the direct "check these references" goal |

Names carry the commit so two releases can be selected together (input names must be unique). Subset rule: all pages are kept; only if the serialised file would exceed
1,900,000 bytes are whole top-level sections dropped, largest first, and listed in `subset.dropped_sections` (undecodable files go to `subset.undecodable`). Neither real
snapshot needed it. Exports are in `D:/HIVE-operator-inputs/mom-site/exports/<commit>/` (outside git):

| Commit | manifest | pages | reference table | files / pages / refs |
|---|---|---|---|---|
| `2633d9b` (2026-11-25T21:42:32Z) | 53,569 B | 313,475 B | 81,983 B | 390 / 72 / 649 |
| `0b3854a` (2026-11-26T07:25:30Z) | 68,803 B | 370,479 B | 84,179 B | 501 / 77 / 664 |

All are far under the 2 MiB input limit. Real results (by the oracle, for later comparison with the adapters): `2633d9b` 57 broken, 250 ok, 232 out of scope, 110 not local;
`0b3854a` 58 broken, 262 ok, 232 out of scope, 112 not local; release diff older `2633d9b` to newer `0b3854a`: 111 added, 0 removed, 45 modified, 345 unchanged, +10,528,859 bytes.

## 2. The three capabilities (all genuine gaps: nothing admitted produces their output type)

| Capability | Inputs (types, arity) | Output type | Artifact |
|---|---|---|---|
| `site.ref-extract` | `site_pages`, 1 | `reference_table` | `ref-table.json` |
| `site.ref-check` | `reference_table` + `site_manifest`, 2 (typed slots, told apart by `schema`) | `broken_ref_report` | `broken-refs.json` |
| `site.release-diff` | `site_manifest`, 2 (older/newer decided by `committed_at`, never by order or name) | `release_change_report` | `release-changes.json` |
| `site.ref-check-alt` | identical interface to `site.ref-check`, own id and artifact name | `broken_ref_report` | `broken-refs-alt.json` |

Each has `contract.json` (v2, pinned image, stdlib `json`/`base64`/`re` only, no network, 60 s, 1 MiB output) and `suite/` with `spec.md` (the only thing the proposer sees; complete
grammar, no hidden data), `oracle.py` (independent, needs only the input env), `gen_public.py` (6 dev cases + the shared builder), `gen_private.py` (hidden set from a seed, hash-only
output, 24 cases, about 30% ERROR cases), `baseline.py` (hand-written weak baseline that fails acceptance). Truth is by construction: pages are written from known targets and spellings,
a site tree is built before its references, the newer manifest is derived by recorded edits. The oracle is checked against that truth over hundreds of seeds. Hard cases covered:
case-sensitive paths and case-only differences, `../` beyond the site root (`escapes-root`), `%2e%2e` and `%20`/UTF-8 decoding, srcset with descriptors, `url()` quoting and spacing,
duplicate references (one row each), empty pages, comments and `<script>` text that must not be read, unquoted/single-quoted/uppercase attributes, query and fragment stripping,
directory references resolving to `index.html` (with and without the trailing slash), out-of-scope prefixes, commit mismatch, duplicate manifest paths, equal timestamps.
`site.ref-check-alt` points at the same suite as `site.ref-check` (the validator accepted it, with its own `artifact_name` because `capcontract` rejects two contracts that share one).

## 3. Type rows (`configs/capability_types.json`, new rows only)

Input types `site_pages` (`site-pages-v1`) and `site_manifest` (`site-manifest-v1`) are typed by their `schema` tag. Deliverables: `reference_table` (`ref-table-v1`, keywords
`reference table|extract (every|all|the)? references?`), `broken_ref_report` (`broken-refs-v1`, `broken ref|broken link|dead link|missing link`), `release_change_report`
(`release-changes-v1`, `release change|release delta|what changed in the release`). The keywords share nothing with the existing ones (checked in `tests/test_p_site.py`); existing mapping is
unchanged. `tests/test_goal_runner.py` listed the seven deliverables literally; its expected set now has the ten.
A top-level `held_out_workflows` list declares H1 to H3 (metadata only; the planner ignores it).

## 4. Learning goals (direct single-step; each is a typed gap that names exactly its contract)

| Goal | Sentence | Input files |
|---|---|---|
| A, learn | "Extract every reference from these site pages into a reference table." | `exports/2633d9b/site-pages-2633d9b.json` |
| learn 2 | "Check these references against the site manifest and list the broken links." | `exports/2633d9b/reference-table-2633d9b.json`, `exports/2633d9b/site-manifest-2633d9b.json` |
| learn 3 | "Produce the release change report for these two site manifests." | `exports/2633d9b/site-manifest-2633d9b.json`, `exports/0b3854a/site-manifest-0b3854a.json` |

Goal B (reuse and extend) can reuse `site.ref-extract` on the other release: with it admitted, the H1 inputs below leave exactly one gap, `site.ref-check`
(`missing_step` returns the reference-table plus manifest signature; tested). The prototype's Goal C is H2.

## 5. Held-out workflows (T13): raw inputs, planned by chaining admitted capabilities, zero new code

Run after the capabilities are admitted, in a fresh process. The planner joins by type, so each workflow uses distinct input types (or repeats that feed one n-ary step); nothing
pairs two same-typed inputs across different steps (input order was tested both ways).

| Id | Sentence | Inputs | Expected chain | Why not a learning goal |
|---|---|---|---|---|
| H1 | "Check the references in these site pages against the site manifest and list the broken links." | `exports/0b3854a/site-pages-0b3854a.json`, `exports/0b3854a/site-manifest-0b3854a.json` | `site.ref-extract` then `site.ref-check` (2 steps) | gives raw pages, not the intermediate table; only solvable by composing two admitted capabilities |
| H2 | "Write a reconciliation report: which of these pictures are copies, and how much space can I reclaim?" | the 20 pictures in `exports/images/` | `asset.properties`, `image.asset-match` (open-source dhash, G2), `report.reconcile` (3 steps, fan-out then join by type) | needs three capabilities, one of them the open-source one; real site images instead of seeded ones |
| H3 | same sentence | the 20 pictures plus `exports/asset-properties-images.json` | `image.asset-match`, `report.reconcile` (2 steps) | a different DAG shape (the property step is skipped) over the same deliverable |

Composite deliverables share the output type of their last step (the planner plans toward a type, not a name), so H1 to H3 are declared as workflows, not as new type rows.

Real picture set (Goal C / H2 / H3): 20 PNGs, 1,374,850 bytes total, each at most 256 KB, copied unmodified from `0b3854a` to `exports/images/` with `PROVENANCE.json`
(original path, commit, bytes, sha256). They hold four exact byte-duplicate pairs (the two coach icons at 192 and 512 px in `apps/coach/icons` and `docs/moms-suite`; the pause-squat/slow-squat and
high-incline/low-incline pushup previews) and the same icon at 180/192/512 px for coach, corgi, misinformation, alarm, fuel and little-boyfriend. `asset-properties-images.json` is the `asset.properties`
oracle run over those files (derived, not fabricated).

## 6. Tests and open risks

`tests/test_p_site.py` (oracles on hand-computed cases, generators vs oracle, baselines fail, contracts validate, evaluator pin equals the contract pin, export script, goal mapping) and
`tests/test_p_site_planner.py` (gaps, chains, alt candidate, H1 to H3). Run with `python -m pytest tests/test_p_site*.py tests/test_capcontract.py tests/test_g3_suites.py -q --basetemp D:/tmp/pb1`.

Risks: (1) the grammar is a deliberately simplified HTML model (no entity decoding, no `<base>`, no `@import`, no `poster`/`data-src`); a faithful model would not match the oracle on odd real markup, but the spec states every rule.
(2) Strict URL rules (`%2e%2e` acts like `..`) are an oracle choice, spelled out in `spec.md`. (3) Prefix matching is plain string prefix; fixtures only use whole-segment prefixes except the stated `tv` rule.
(4) Error cases with a wrong file count cannot occur through the goal runner (arity is checked first); they only test the adapter's own guard. (5) Not yet run: a real model attempt at any of the three; difficulty of `site.ref-extract` for gpt-oss-20b is unknown.
(6) `committed_at` comes from the site's git history, not from the snapshot directory.
