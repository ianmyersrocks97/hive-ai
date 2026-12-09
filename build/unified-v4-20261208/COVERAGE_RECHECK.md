# Coverage reconciliation — independent recheck

Target: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87` (unchanged before/after). Large dirty
tree preserved: `git status --short` (2366 entries, excluding this review's own two
files) hashed `e9cf6078…2134` before **and** after. No git mutation, no fixture commits.

Reviewer: Claude Sonnet 5.5 (harness-reported model `claude-sonnet-5-5`), independent of
the Sol author. No nested agents, network, loopback server, model inference, service,
download, extra API spend, canonical Store (`C:/hive-work/demo/c5d`), private
eval/holdout/MOM/OBS/agent memory. Laya was not used. Routing advice in the brief
(Ruflo 49 % weak, reviewer 39 %, Sonnet 85 %) is recorded as given; I claim no provider
or model execution beyond this harness session.

## Verdict

**One correctness finding (F1, below); everything else held.** The failing regression is
left visible, not xfailed. Core frozen modules were not touched and no existing
test/source/doc/config was edited. Owned files only:
`tests/test_pantheon_coverage_recheck.py`, this file.

## Hashes (identical before and after)

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_coverage.py` | `5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5` |
| `src/hive/pantheon_cli.py` | `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` |
| `tests/test_pantheon_coverage.py` | `d152dcea992b19441bae1b295090999fffa390dc9a608d70b5c25777f65be4fe` |
| `…/cohesive-20261206/capability-inventory.json` | `3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b` |
| `tests/test_pantheon_coverage_recheck.py` (new, final) | `7083c109bbffbc6d265741f018a652cb10d249787e5ae373d815ff27a668e3dd` |

Prior CLI body: both `pantheon_cli.py` and `pantheon_coverage.py` are untracked in git, so
there is no diff. I removed exactly the five added lines in memory (41–42: import +
`add_arguments(...)` parser; 93–95: `if cmd == "coverage"` dispatch branch) and the remaining
bytes hash to `f61785e4242b5bedd78fc4e4582b80d1eea7f001dc627350220432c11f1efcd6`,
matching the claimed prior-body hash. Nothing was written.

## Commands

Environment for every run: `PYTHONPATH=C:/hive-work/cmp/src PYTHONDONTWRITEBYTECODE=1
PYTHONIOENCODING=utf-8 HIVE_RESOURCE_FIXTURE=1 HIVE_RUNTIME_PROFILE=development`, Python
`C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`, `-B -m pytest -p no:cacheprovider`.

| Run | Result |
|---|---|
| `tests/test_pantheon_coverage.py` (author's 28 coverage cases) | **28 passed** (6.5 s) |
| `tests/test_pantheon_coverage_recheck.py` (mine) | **189 passed, 1 failed** (≈49 s) — the failure is F1 |
| author 28 + `test_pantheon_cli_surface.py::test_inventory_catalog_and_missing_store_are_read_only` + `::test_malformed_catalog_filter_rows_refused` | **30 passed** (11 s) — the only CLI regression needed for the 5 added lines |

Not rerun (per brief): long core/disk/e2e suites, the author's wider "90 passed" set,
live Store. Fixtures were audited before execution: all synthetic, built under pytest
`tmp_path`; subprocesses are local `python -m hive …` / `python -B <harness>` only;
the only reads outside scratch are `configs/**` and the pinned public inventory.

## What I verified (literal or raw-config expectations, not producer-derived)

- **Scope**: 26 + 11 rows in order; 6 fixture files, 52 cases, capability→tool/fixture
  mapping recomputed from the raw fixture JSON; 3 scoped verifier candidates only on the
  6 registered rows; 338 models / 1 conflict / 97 without an exact hint counted from the
  raw catalog against my own literal 17-pair hint table (also reasoned against the
  packaged capability names: all hints are semantically sound; `speech-wakeword`,
  `speech-vad`, `vision-pose`, `reasoning`, `multimodal`, `science` stay unmapped).
- **Metadata can't promote**: inventory rows stuffed with `status/readiness/eligible`
  never reach output; links + snapshot + inventory together leave every row
  `UNKNOWN/NONE`, `eligible_count 0`, candidates ineligible, registry rows
  `UNVERIFIED`, `eligible False`. Invented `authority/eligible/verified/qualified/
  qualification` keys in snapshot, version, provenance, links, link rows, and inventory
  are refused (closed schemas).
- **Strict namespaces/maps**: exact A01–F48 range semantics (`inv:cap:A09`, `B08`,
  `C25`, `F49`, lowercase, unpadded, whitespace/newline, uppercase prefix, wrong-namespace
  and non-string/unhashable sources all refused; `B09`, `C17`, `D25`, `F48`, `C20`
  accepted); 23 bad targets in both link groups; container, extra/missing key, schema,
  duplicate/conflicting source, 2048-row cap, unknown model/registry IDs, registry links
  without snapshot all refused; many-to-one links stay ordered and non-promoting;
  authority-ref length/charset/credential edges (80 accepted, 81 refused; `sk-`+11
  accepted, +12 refused).
- **Inventory**: 22 mutations (rows, namespaces, dates incl. full-width digits, digest
  case/length) refused; digest for API input equals SHA-256 of canonical compact JSON
  (my own computation); CLI digest equals SHA-256 of the exact file bytes including a
  BOM; CLI output equals API output for the same inputs.
- **Registry bookkeeping**: absent → exact `unknown/NONE/None…` dict vs empty snapshot →
  `[]/0/[]`; rollback with `current=None` (newest unrevoked, matches
  `capability_registry.rollback_target` docstring), chain-revoked, global/store-scoped
  body revocation (per-capability, foreign Store ignored), copied-statement lineage
  (store scope only; global statement ignored), revoked currents excluded from duplicates,
  duplicate pairs/priority, old non-current versions ignored, input-order independence,
  canonical digest independent of key order; the fold was also compared line-by-line to
  `capability_registry._state`/`revoked_impls` and mirrors them. 56 malformed-snapshot
  mutations refused (bool/float/0/negative versions, case/length digests, partial
  provenance, scope/Store mismatches, row/version/revocation limits, `sk-`/path cap IDs).
  Store ID, provenance repo/revision/tree and digests never appear in output.
- **Bounded JSON**: exactly 2 MiB accepted, +1 byte refused; BOM; duplicate (nested)
  keys, `NaN/±Infinity`, `1e999`, 5000-digit int, trailing data, empty, invalid UTF-8,
  UTF-16 BOM, NUL, 60-deep nesting, directory, NUL-in-path, symlink (when creatable),
  lone-surrogate escapes → all `CoverageError`, no crash. Cyclic lists/dicts, `str`
  subclasses, tuples, bytes, non-`str` keys, NaN in the Python API also refused.
- **Static purity** (AST of the module): no `socket/subprocess/sqlite3/urllib/shutil/
  glob/os/ctypes` imports; no local import of storage/registry/selection/runtime;
  no write/mkdir/unlink/rename/listdir/scandir/connect/Popen attributes; only
  `Path.open("rb")`; every raised `CoverageError` message is a literal constant, so error
  text cannot interpolate input.
- **Fresh CLI, read-only** (subprocess, synthetic Store with real SQLite + synthetic
  `-wal/-shm/-journal/STOP/artifacts`, mtimes set to 2001): 12 runs across three input
  shapes × (`--store` existing / nonexistent deep path / default) + standalone module →
  every byte, size, **mtime_ns**, directory mtime unchanged; no `.hive`; nonexistent
  `--store` path not created; cwd listing unchanged; `pantheon coverage --store X` and
  `--registry-store X` exit 2 with empty stdout; store-independent identical output.
- **Audit-hook run** (`sys.addaudithook` around `hive.cli.main`): no `sqlite3.connect`,
  `socket.*`, `subprocess.Popen`, `os.system`, mkdir/remove/rename/chmod/truncate; every
  `open` is read-only; no path under the Store/`.hive`; only `os.listdir` events are
  Python import-machinery directories (src/hive, adapters, stdlib/site-packages), none in
  scratch; data reads are `configs/**` and the explicit inventory only.
- **Error-path privacy** (11 hostile file contents × `hive pantheon coverage` and
  `python -m hive.pantheon_coverage`, plus 4 unreadable targets × 3 flags in-process and
  one subprocess pass): exit 2, empty stdout, exactly one JSON stderr line, no traceback,
  none of the secret value / private directory / scratch path / file name in stderr.
- **Installed resources** (simulated, see limits): copied `src/hive` to a scratch site dir
  with `_data/` built by `setup.py`'s file list, `_SOURCE_LAYOUT=False`, run from a cwd
  containing decoy `configs/` (empty catalog, invalid capability YAML, bad fixture):
  output **byte-identical** to the source-layout run. Removing packaged
  `pantheon-fixtures` yields a clean refusal (exit 2, no traceback, no scratch path).

## Finding

### F1 — returned report is not detached from operator-registry state (contract/robustness, low–medium)

`reconcile()` documents "Return detached public coverage", but each row's `tools` entry is
the object from `O.list_tools()` (`src/hive/pantheon_coverage.py:309`, used at `:348`).
`pantheon_operators._public` is a shallow copy (`:943`), so the nested
`limits`, `required_input_keys`, `supported`, `unsupported` are the live registry
objects. Mutating the returned report mutates the operator registry for the rest of the
process:

```text
r = K.reconcile(); t = <row with tools>["tools"][0]
t["limits"]["max_bytes"] = 999999999; t["supported"].append("INJECTED")
O.list_tools()[0]  →  limits now include max_bytes=999999999, supported ends with "INJECTED"
```

Impact: in-process only (the CLI is single-shot and untrusted JSON inputs cannot reach
this); it matters for API callers/tests and can silently change operator limit metadata
that other code reads. The same shallow behaviour exists in `O.list_tools()` itself
(core, frozen, out of scope), so the minimal root fix is in coverage: deep-copy the tool
list at the single entry point (`tools = copy.deepcopy(O.list_tools())`; `copy` is already
imported). Fixtures/verifier/catalog regions were checked and are properly detached
(targeted mutation of each did not leak).

Regression, intentionally failing until fixed:
`tests/test_pantheon_coverage_recheck.py::test_returned_report_is_detached_from_operator_registry_state`
(runs in a subprocess so it cannot poison other tests). Note: the author's
"no input mutation" tests do not cover output aliasing, which is why this passed 28/28.

## Observations (not defects; recorded as limits)

1. `inventory_sha256=` on the Python API is a caller label: any lowercase hex-64 is
   accepted and echoed as `inventory.sha256`. The CLI always derives it from the file's
   bytes, so the CLI path is honest; the doc already calls these "integrity identifiers,
   not issuer authentication".
2. argparse's own "unrecognized arguments: … <path>" error (e.g. `--registry-store <path>`)
   echoes the caller's argv, path included, to stderr. This is argparse/`hive` global
   behaviour, not coverage code, and the argv is the caller's own; no coverage-owned error
   path echoes input (verified above).
3. Hints are deliberately narrow (e.g. `embedding → C06 "Memory embeddings"` is only a
   descriptive hint, `speech-wakeword` is not mapped to C22). Conservative, labelled
   `HINT_ONLY`, never joined to inventory or registry.
4. Many models may explicitly link to one registry capability, and links may name a
   revoked snapshot capability; both are reported as `reported_link`, never eligibility.
5. A conflicted model that did carry a catalog category would still receive that exact
   hint (flagged `conflicted: true`); the shipped catalog's single conflicted model has
   no category, so this is untested against real data.

## Limits of this review

- Installed-resource lookup was checked with a **simulated** wheel layout (copied tree +
  `setup.py`'s documented file list), not a real built wheel, and not `build-lib`; the
  parallel package worker owns the real build. The simulation proves the lookup logic,
  not that every needed file is in the real wheel's `package_data`.
- No claim about live Store/registry reconciliation, real revocations, model
  installation, or capability readiness; the module reports none and I measured none.
- Windows only; symlink refusal skipped if the OS refuses symlink creation.
- Windows permissions/ACL behaviour, concurrent writers during a CLI run, and huge-nested
  non-ASCII canonical-size edges were not exercised.
