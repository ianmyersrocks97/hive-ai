# Coverage report detachment repair - 8 December 2026

Target: `C:/hive-work/cmp`, `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`; shared dirty source preserved.

Independent review in `COVERAGE_RECHECK.md` found F1: the report returned by
`reconcile()` shared nested operator metadata with the process's operator
registry. Mutating a returned report could therefore change later metadata
queries. The single-shot CLI and supplied JSON inputs did not expose that path.
The original review's 189 passing cases and one failure remain historical.

The coordinator changed one line: `tools = O.list_tools()` becomes
`tools = copy.deepcopy(O.list_tools())`, using the existing import. The original
independent regression and all existing tests remain unchanged. An exact byte
comparison against the prior wheel confirms this is the only source change;
the other 213 entries in its source manifest are unchanged.

After repair, the coordinator ran:

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
$env:HIVE_RESOURCE_FIXTURE='1'
$env:HIVE_RUNTIME_PROFILE='development'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_coverage.py tests/test_pantheon_coverage_recheck.py
```

**218 passed in 59.58 seconds**, exit 0, no skipped/xfail cases. Log:
`coverage-detachment-repair-pytest.txt`. This is the 28 author cases plus the
190 independent cases, not an additional nonoverlapping test total.

| File | SHA-256 after repair |
|---|---|
| `src/hive/pantheon_coverage.py` | `7727dee2f0c5de51726fb505729640a1434f40dfd52ca46d66853a33937b890a` |
| `tests/test_pantheon_coverage_recheck.py` (unchanged) | `7083c109bbffbc6d265741f018a652cb10d249787e5ae373d815ff27a668e3dd` |
| `src/hive/pantheon_cli.py` (unchanged) | `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` |

The previously accepted wheel `5843ccacb403cc08d48de750ab9b87b34c8910f654c712b2188d92069da28cad`
remains intact with its original acceptance evidence. It does not contain this
repair. The fresh independent recheck in `COVERAGE_FINAL_RECHECK.md` passes the
original regression against the corrected source and a separate probe against
the actual installed wheel. Both prove returned-report mutation leaves the
operator registry and the next report unchanged. The old installed wheel
reproduced the failure as a negative control; its files remain unchanged.

`PACKAGE_CURRENT.md` accepts the corrected wheel under
`final-package-20261208-051816-coverage-fixed/wheel/`, SHA-256
`57a2eab03f77f337292a2d8d3204285ac997db450f52bf74b8febc745f0aa36c`.
All 48 installed processes passed on the first attempt. Root independently
verified the wheel digest, all 214 current source pins, identical before/after
manifests, all 48 expected zero exit codes, and the eight passed acceptance
blocks. Relative to the old wheel, only the coverage module and RECORD differ.
No historical receipt is relabelled as final-source evidence.

Checks used synthetic scratch data only. No canonical Store, private evaluator,
MOM/OBS, model inference, network/service, Git mutation or deployment occurred.
Coverage remains reporting only: qualification UNKNOWN, supplied registry
snapshots UNVERIFIED, no model eligibility or natural-learning acceptance.
