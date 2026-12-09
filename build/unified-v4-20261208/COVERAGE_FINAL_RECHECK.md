# Coverage F1 — independent final recheck (8 December 2026)

Target `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (read-only `rev-parse`, unchanged). Large dirty tree preserved; no git write, no source/config/existing-test/`setup.py` edit by me. Reviewer: Claude Sonnet 5.5 (harness model `claude-sonnet-5-5`), no nested agents, no network/loopback server/model/service/download/API spend, no canonical Store `C:/hive-work/demo/c5d`, private eval/holdout/MOM/OBS/agent memory. Ruflo advice (coder 85 / tester 75 / reviewer 65, Sonnet 66 %/45 %) is recorded as given; I claim no routing execution.

## Verdict

**F1 is fixed and independently confirmed in source and in the installed wheel.** No new defect found.

## Source check (safe ZIP read of the previously accepted wheel vs current source)

| Item | Result |
|---|---|
| Old wheel `hive/pantheon_coverage.py` SHA-256 | `5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5` |
| Current `src/hive/pantheon_coverage.py` | `7727dee2f0c5de51726fb505729640a1434f40dfd52ca46d66853a33937b890a` |
| Unified diff (old wheel → current) | exactly one hunk at `:309`: `tools = O.list_tools()` → `tools = copy.deepcopy(O.list_tools())` (`import copy` already at `:12`) |
| `pantheon_cli.py` | byte-equal to the old wheel's, `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` |
| 214-entry source/config manifest vs accepted `source-before.json` | 214 = 214; the only differing key is `src/hive/pantheon_coverage.py` (asserted by the build script) |
| Original failing regression `test_returned_report_is_detached_from_operator_registry_state` | **1 passed** (1.0 s), test file unchanged `7083c109bbffbc6d265741f018a652cb10d249787e5ae373d815ff27a668e3dd` |

I did not repeat the 218-case suite (the root ran it: 218 passed, no skip/xfail).

## Direct F1 evidence

- **Installed, new wheel** (venv `…\hive-final-v4-20261208-ix_gs0ci\venv`, cwd `installed-acceptance/hostile-cwd`, no `PYTHONPATH`): the reviewer's `DETACH` string (copied verbatim, no import of the source test module) printed `{"registry_unchanged": true, "second_report_unchanged": true}`. Process 47 first asserted `hive`, `hive.pantheon_coverage`, `hive.pantheon_operators` all load from the venv's `Lib/site-packages` and no `sys.path` entry is inside the checkout.
- **Negative control, previously accepted (now historical) wheel's venv** (`…-0u3tp5tl`, run with `-B`, venv file hash unchanged): same probe printed `registry_unchanged: false, second_report_unchanged: false` — F1 was real in that wheel and is gone in the new one. Saved: `final-package-20261208-051816-coverage-fixed/negative-control-old-accepted-wheel.json`.
- Installed coverage JSON (default and public-inventory modes, CLI and `python -m` both) is semantically equal to the previously accepted wheel's recorded output (`acceptance-commands/043–045` there).

## Limits

- One-line fix covers `O.list_tools()` aliasing in coverage; `O.list_tools()` itself stays shallow (core, frozen, out of scope). Fixtures/verifier/catalog regions were already checked detached by the earlier review.
- Everything in `PACKAGE_CURRENT.md` limits applies (UNKNOWN qualification, snapshot/links UNVERIFIED, no natural-learning/model-recipe/RCP03+/R2R3/multi-process qualification, three P3 selection limits unchanged). No test-count sum or zero-coding-cost claim.
