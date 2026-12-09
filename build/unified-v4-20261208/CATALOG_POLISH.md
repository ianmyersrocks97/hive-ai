# Catalog P3 polish — 2026-12-08

Checkout: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`, verified before and after.
Implementation worker: fresh native Codex. The parent supplied the routing and
model-selection provenance; this report does not measure it. No nested workers.
Existing dirty work was preserved; no git mutation or publication occurred.

## Repairs

- **P3-1:** Public text sanitization now decodes percent escapes to a fixed point
  before checking local syntax. Forward-slash UNC, home/user-home, relative,
  `$HOME`/`${HOME}`, drive paths and encoded controls become `unknown`. Embedded
  URL assertions and source URLs use stdlib `urlsplit`/`ipaddress`, without DNS:
  local host naming conventions, non-global/reserved/multicast IPs, ambiguous
  numeric address spellings and URL credentials are rejected. Local paths in URL
  query strings are still rejected. Legitimate public HTTPS links, candidate IDs
  and metadata hints are preserved. The independent UNC test lost only its
  strict-xfail decorator; its assertion is unchanged and passes ordinarily.
- **P3-2:** Removed the unreachable output-limit branch and its unused counter.
  Output entries cannot exceed observed model files. Existing shared traversal
  limits, lazy traversal, depth limits, zero-budget behavior and junction checks
  remain in place. Traversal truncation reports partial observation; the
  compatible `output_truncated` field is explicitly false. No independent output
  truncation is claimed and no bound was expanded.
- **P3-3:** TSV parsing maps only documented, case-sensitive `V` and `C` codes to
  matching CSV/SQLite evidence prose before reconciliation. Unknown codes are
  preserved as uninterpreted hints; they cannot become runtime verification.
  Updated `CATALOG.md` counts and appended a dated correction to the historical
  `CATALOG_FIXES.md`; the independent review report remains unchanged.

## Exact metadata re-import

Read only exact `hive_models.csv`, `seed.tsv`, `hive_models.sqlite` members from
the attached ZIP via `zipfile`. Each name occurred once, declared and read bytes
were bounded to 2 MiB, and bytes/SHA-256 were checked before parsing. No attached
code was opened or executed. SQLite used the existing disposable read-only-copy
API, not the attached database in place.

| Member | Bytes | SHA-256 |
|---|---:|---|
| hive_models.csv | 147726 | `747a1aaa2fbd2a5c4f49e32427e0af0843603352a11331cf7b8287b33c93acf5` |
| seed.tsv | 53046 | `bc918de7ff1de2c153382bdbd517cf0096559c9a56ad4110cae0da166870398a` |
| hive_models.sqlite | 229376 | `f21f14c69d4e56b7660355f0c59575e6ca62067f500270f57860fddebb39e0b6` |

Known metadata comparison verified all **338** model IDs and evidence hints match
row for row across the three parsed sources after normalization: **120**
`primary listing checked; weights not tested`, **218** `candidate; source/size
needs recheck`. There are **0** evidence-status source assertions and **0**
unknown unified evidence hints. There remains exactly **1** material category
conflict and **1** conflicted row, `lyuwenyu/RT-DETR:r18`; unified category is
null and original typed conflict observations/provenance are preserved.

All **338** candidates remain `installation: not_observed`, `trust: unknown`,
`license_verified: false`, `runtime_verified: false`, and ineligible. Positive
license/runtime/installation evidence counts are all **0**. Every original
source object and conflict object is identical to the previous artifact;
per-model fields other than evidence status/source assertions are identical.
Two independent `build_catalog(..., generated_at="2026-12-08")` serializations
were byte-identical. The new artifact is **380404 bytes**.

## Verification

All test commands used workdir `C:/hive-work/cmp`, Python
`C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`, and env
`PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`,
`HIVE_RESOURCE_FIXTURE=1`, `HIVE_RUNTIME_PROFILE=development`.
Synthetic test files and disposable Stores were created only in scratch.

Final command (the complete scoped rerun after the final source changes):

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_catalog.py tests/test_pantheon_catalog_fixes.py tests/test_pantheon_catalog_cli_review.py tests/test_pantheon_catalog_guide_recheck.py tests/test_pantheon_catalog_polish.py tests/test_pantheon_tutorial_acts.py tests/test_pantheon_packaging.py tests/test_pantheon_cli_surface.py::test_guide_all_editions_levels_packs_have_real_or_honest_controls -k 'not existing_store_readers' --basetemp C:/Users/ianmy/AppData/Local/Temp/hive-catalog-polish-p3-final-20261208
```

Result: **150 passed, 1 deselected in 26.89s; 0 xfailed, 0 failed**. This includes
61 new polish cases, the independent UNC reproduction as an ordinary pass,
original catalog author/fix/reviewer checks, guide acts, guide presentation and
packaging-resource checks. A prior scoped run before four added URL-query path
regressions passed 146 tests; the final command above supersedes it.

Normal query checks include 23 LiquidAI publisher candidates, one Apache-2.0
license hint, 260 candidates under an 8-billion parameter budget, 40 language
candidates under a 1-billion budget, and zero verified-license results. The
independent recheck verifies all exported model IDs remain unchanged. Original
catalog author/fix/reviewer tests and junction/budget tests remain intact.

## File identities and handoff

| File | Final SHA-256 |
|---|---|
| src/hive/pantheon_catalog.py | `ecb814fa5ea36f10311e4997db99bf8d3a616e1f8ff800697a7994ea8af9e5fe` |
| configs/pantheon-model-catalog.json | `6c732294e7251de84e8c24b80a3f5879b0a4ccb0578cb72cb204244c3016ec48` |
| tests/test_pantheon_catalog_guide_recheck.py | `a0c3944b885f3229760ed5d9fc1a98a2ec2f67b299edc9faa10cae99ff8e5158` |
| tests/test_pantheon_catalog_polish.py | `d95d63e3e613489253d45c216a3715272546573dbf1e3544da5dcbdbed197c0c` |
| build/unified-v4-20261208/CATALOG.md | `d9531e1ad9680ef24f066d3c7629ef589733fce31286563271892f16a0fc1fcc` |
| build/unified-v4-20261208/CATALOG_FIXES.md | `2ac496ca51bd3db2ebfa31d624287a6ddb7702d43f319ccb12834fb78dad1a9d` |

Before source/artifact hashes were `6fcbd04636d2a493a1d8a2426e55a65ee5af8ce615147018d560164668056101`
and `415ef28ebf8e04bac4fa10428d951397d26e25edf9b89faf764bd46ea71eb63e`.
Unchanged original tests: author `74a65455aa845a96c3cd760c96204f790c5fd78242c98a151f70050cf25e81d1`,
reviewer `c1aba5d11ef78e264816117b8de12581a89c850286cabc9c78693cb9825e68b5`,
fixes `832d903de7351c201d923ec3998e524d33625841eefa422360144d1345b19d82`.
CLI and guide were not edited and retain `f4201005d7ad9b57927b26a9fec5053c06050909dd98ebd9c71e1e4502b6193a`
and `db0608c33d16e4445e2701e740f55ed5bdf0b68800f4b2db3734586f42abd136`.

Limits: no network/DNS, inference/model/API call, actual model/weight inventory,
canonical Store, private evaluator/brain, live MOM/OBS, installed-wheel rebuild,
or broad runtime suite. Public-looking domain syntax does not prove a hostname
resolves publicly; no DNS lookup occurs. Filesystem traversal remains a trusted
local metadata check, not an atomic handle sandbox against concurrent hostile
replacement. The one existing-store reader is deliberately deselected because
the parent/core reviewer owns its runtime integration validation. No xfail hides
catalog behavior. This report establishes metadata component checks only.

All owned files are released to the parent after the final scoped pass.
