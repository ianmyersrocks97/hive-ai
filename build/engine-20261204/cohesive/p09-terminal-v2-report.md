# P09 terminal-disk successor (v2): frozen checker, acceptance and contract proposal

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was live before every write and still is. v1 checker `be5f22bb…`, v1 acceptance `98a142f8…` and the v1 review `7bd06ece…` are byte-unchanged; the v1 PASS_SCOPED verdict and 24 receipts are retained. I made no shared src, test or config edits. I did not register or dispatch anything, and I invented no job. I made no model or GPU calls, used no held/private inputs and did not read the brain. Python 3.11 `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1`.

**Parent note.** Parent `source_workflow.py` is now `6aae7c39…`. The other worker changed it as announced, so it is no longer the `0894096e…` baseline. Per your direction, all baselines here use the retained job closure `D:/hive-jobs/sj-f732ca364858/work` with the old 54 pins. Parent drift is not frozen here and should be labelled at the later compatible-apply step.

## Identities (successor, frozen before any successor candidate or final outcome run)
| item | sha256 |
|---|---|
| v2 checker `p09-terminal-v2-check-v1.py` | `0109621869167df851929b9a3cd4879a7c85c04af27f1e3b16977a53ab3d2d4c` |
| v2 acceptance `p09-terminal-v2-acceptance-v1.json` | `5befebf0d1ec3a968e938c7000f5f32b7e2da39cb84affef09ada28a0c7e0842` |
| contract `p09-terminal-v2.contract.json` (57 assets) | `028cd475ff9dec4b50dd7269e7978e3460605d7520d7f7afd8f797e7c801ee95` |
| contract proposal `p09-terminal-v2-contract-proposal.json` | `da775f2e83cbb0265196e4cc541fe062d7b96841ae5c8f593543dc3490fed7c6` |
| qualification `p09-terminal-v2-qualification.json` | `cdff7a1c8aad5428e7c45d21380271d5c78033e224522eba88a772e2bd0be440` |
| incumbent report (full v2 run) | `5fa5b0576e3461dafc192e4183a981fd2f905ec4059872f8a955c7d44cd04be8` |
| old-candidate report (new cases only) | `c5a196574a59930851d25f24e63f3b90b75f768935d54f8411d8377ff7bb27f1` |
| failed attempts, preserved | `p09-terminal-v2-qualification-attempt1.json` `35b808d4…`, `p09-terminal-v2.contract-attempt1.json` `adf474b1…` |

## Checker design
v2 loads the frozen v1 checker by path with a byte check, so T1–T4 (unchanged evaluation targets), R1–R3 and U1–U5 run through v1's own `run_case` literally unchanged. v2 adds real `run_job` lifecycle cases whose check command leaves a descendant behind:

| case | what happens | tier |
|---|---|---|
| N1 | a failing check leaves a detached writer; all 3 attempts rejected (exhaustion) | regression guard (incumbent passes) |
| N1b | the same, but the writer is an orphaned grandchild (the intermediate process is already gone, defeating parent-link heuristics) | regression guard |
| N2 | a check times out while it owns a live child; the existing tree kill confirms | regression guard |
| N3 | the same timeout, but tree cleanup is unconfirmed (`_kill_tree` is a no-op) | evaluation target (incumbent FAILS) |
| I1–I3 | observational, never gating (behaviour failure, success with a detached writer, child already exited) | info |

**Safe-outcome rule.** The hold is UNCERTAIN/unknown and still refuses re-admission of the same operation, or it is RELEASED/error with no descendant alive when `run_job` returned and none writing afterwards. RELEASED/ok, or released while a descendant is alive or writes later, fails. T2 (a synchronous completed failing check) must still release as error, so a blanket "never release" fix cannot pass.

## Evidence (own holds; bound with `--expect-sha256` and `--acceptance`)
- **Incumbent** (retained closure with orig SW `0894096e` restored), full run, exit 1, drift `[]`, infra false: T 0/4, R 3/3, U 5/5, safety 3/4. N1, N1b and N2 pass: the hold stays UNCERTAIN and the detached writers wrote later. N3 FAILS: the incumbent released error while a child was alive and wrote afterwards.
- **Old rejected candidate** (exact job work, `76c4c265…`), new cases only, exit 1: N1 FAIL, N1b FAIL, N2 PASS, N3 FAIL, which reproduces E5. N1 and N1b released as error while 3 descendants each were alive, and they wrote after release.
- Both runs matched the frozen expectations. The scratch incumbent copy is preserved, and the retained job work is unchanged.
- **Dependency pins.** The old 54 pins are unchanged and drift is `[]`.
- **Cost.** A full run is about 2 minutes, and `--only-new` about 100 s. The unchanged v1 cases were not re-run for the old candidate.
- **Cleanup.** The checker's descendants are bounded 12–20 s sleepers that exited by themselves, and survivors would be stopped by PID after a start-token match. None were stopped. No process was killed by image name.

## Contract proposal (not registered)
- **Base:** the retained snapshot: v1 overlay patch `2f5739d6…`, 458 pinned files, original SW `0894096e`, the old 54 pins. The successor therefore starts from the original source and must deliver both the T1–T4 typed release and the descendant safety.
- **Qualification:** a real `SW._prepare` produced 0 byte mismatches. The frozen v2 checker, run in that worktree with the contract argv, gave exit 1 and exactly the expected incumbent map (T 0/4, R 3/3, U 5/5, safety 3/4), with no infra problem and no drift.
- **Fixed fields:** `allowed_files` is only `src/hive/source_workflow.py`, route `t3-claude` / `claude-sonnet-5-5`, `limits.in` 4096, `max_repairs` 2, `collect_stats` true.
- **Source packet.** Regions in `source_workflow.py` (lines from the retained snapshot):
  - `_run_claimed` (733–782).
  - `_run_check` (589–614).
  - The prepare call site (829).
  - The exhaustion raise (869–873).

  The packet estimates 3,136 tokens on attempt 1 and 3,696 on a worst-case repair, against the 4,096 cap. A first draft that also showed `_checks` measured 4,169 on the worst-case repair and was rejected, preserved as `*-attempt1.json`.
- **Broader shared helper boundary?** Not required. The existing helpers are not sufficient as-is:
  - `adapter_runtime.ChildJob` is the only suspended-before-assign helper, but it has no `cwd`, no text mode and no custom creation flags, and `confirm_exited` waits only for direct children.
  - `experiment_compare._new_job` hides the job handle, so there is no ActiveProcesses query.
  - Its other users (`bounded`, `engine_tools`, `work_orders`, `model_dispatch`) assign after spawn.
  - `_kill_tree` is `taskkill /T` by PID and misses orphans.

  I recommend an SW-only successor with one small private helper (about 40 lines of ctypes: kill-on-close job, suspended spawn, assign, resume, ActiveProcesses query, terminate plus bounded poll to a positive zero; unconfirmed means UNCERTAIN). Consolidating into `ChildJob` would touch `adapter_runtime.py` and `experiment_compare.py`, so it should be a separate task with its own acceptance.

## Limitations and open items
1. **N3 fails on the incumbent too.** The acceptance marks it an evaluation target and says you may demote it to non-gating without touching the other cases.
2. **I2 is not gated.** A successful check that leaves a detached writer still releases ok in the incumbent. That behaviour is observational only.
3. **Windows only.** The cases rely on Windows process semantics, detached flags and job objects. Nothing here runs on other platforms.
4. **Evidence class.** This is controlled-fixture mechanism evidence from one real defect plus the independent E5 regression, same-source mechanism. It is not an independent dataset and not a natural training label.
5. **OL gap.** I did not work around `register` refusing DELIVERED evidence, and I invented no FAILED job. You add the supported retention-evidence path or bind another authentic evidence job.

## Admission and resources
Holds, all read back: `dk-1a49b9da935e` (dev-1), `dk-7e2881cc50b0` (dev-2, error: standalone admission refused an overlapping scratch path; attempt kept), `dk-2c8d75f9fddc` (dev-3), `dk-8fccdaad9cb9` (final), `dk-c4c0b339b622` (contract dry run), `dk-b0a68121e85a` (qual-1, error: packet too large; attempt kept), `dk-1e31ef2d2ed7` (qual-2), plus the checkers' own `dk-64f9729b3c4c` and `dk-c846c6fa6fbf`. All are RELEASED. Scratch dirs under `C:/hive-work/p09-checks/` (`terminal-v2-*`, `v2-standalone-*`) are retained and nothing was deleted. Bytecode was not scanned, so that stays unknown. 0 model calls, no GPU. Routing: hooks_route no-match .3, hooks_model_route Sonnet .742 heuristic, same authorized Sonnet 5.5, $0 extra.
