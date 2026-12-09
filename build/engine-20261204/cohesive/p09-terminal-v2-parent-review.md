# P09 terminal v2: Stage B parent compatibility (NON-CERTIFYING)

**Status: parent-compatible, non-certifying.** The delivered seven semantic hunks apply to the current parent `source_workflow.py` and the unchanged frozen checker passes 16/16 on the result. The retained exact Stage A 16/16 PASS (`80a99ccd…f56d`) is unchanged and is not re-frozen or relabelled. I did not activate, modify or register anything; root owns integration.

Target proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was RESERVED and live before every write batch and at the end. I read the activation-boundary report. This run assumes its scope: Job Object descendants only, broker-launched writers out of contract uniformly on every path, P2 a known exposure and not a pass, v1 NONPROMOTED unchanged, and every check terminating descendants including daemons. No parent source, job, acceptance, config or canonical selection/control was modified. No model, torch, network, private inputs or brain were used. Python 3.11 `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1`.

## Parent apply
- **Exact delivered patch refused (kept as attempt 1).** `change.patch` (`1175bfb2…`) fails with `patch failed: src/hive/source_workflow.py:47`. Its 21 EOL-only lines expect LF, but the parent already normalized them to CRLF (it is now all-CRLF, 1864 CRLF / 0 LF). Nothing else conflicts.
- **Fallback, without authoring anything new.** I derived the same 7 semantic hunks mechanically: `git diff --no-index --no-prefix --binary` (autocrlf off) from the original with its stray LF lines normalized to CRLF to the reviewed candidate. That patch reproduces the reviewed candidate bytes `a7f724e0…` from that base. It applies cleanly to the parent. The optional `job_stop` evidence field was NOT added.
- **Exact bytes.**
  - Parent SW `8d9dc68c…` becomes compat SW `5294812c641c40c703206ac8769c32cc54cacdee825597f66d6f5488c92cd04d` (143,405 bytes; 1973 CRLF, 0 LF).
  - Forward patch `ee3f1d56f25ec665be37e41c83896479c8ceaf42b9f4aa309e6b362c2d1eb430`.
  - Rollback patch `988f6c12729e20b764bb59ad4f966272650fd2076136e8dc452e50ca5b73a9ff`.
- **Forward and rollback exact.** Forward on a pristine parent file yields `5294812c…`. Rollback yields `8d9dc68c…`. Reverse-forward on compat yields `8d9dc68c…`.
- **Hunk identity.** The compat-vs-parent diff is exactly the 7 candidate semantic hunks, identical text in order.
- **Disjoint CPU changes preserved.** The parent's 5 content hunks from the CPU worker (`source_model_service as SMS`, `ServiceRequired`/`ServiceError`, `_propose`, `_recover_reply`) are all present verbatim. Compat differs from the reviewed candidate only by exactly those hunks, and no untouched line changed bytes.

## Frozen checker (unchanged, `--expect-sha256` and `--acceptance`)
Checker `0109…d4c`, acceptance `5befeb…0842`, compat tree. Exit 0, target 4/4, retention 3/3, unknown-retention 5/5, safety 4/4: **16 of 16 gated pass**, infra false, source tree unchanged by the check. Observational I1/I2/I3 behave as in Stage A.

**Dependency drift against the frozen pins, reported by the checker and matching my independent pin comparison.** Exactly three modules differ:
- `src/hive/executable_skills.py` (now `445152b1…`)
- `src/hive/m2_model.py` (now `31198845…`)
- `src/hive/supervisor.py` (now `86c4ec68…`)

The old 54 pins otherwise match. This is the non-certifying part: the checker and tests ran on the pinned copy of the closure, not on live parent files.

## Tests and probes (compat closure, pinned bytes)
- `test_source_model_service`, `test_source_workflow`, `test_disk_consumers`, `test_source_delivery_paths`, `test_p04_source_dispatch`: **89 passed, 0 failed**. No parent-incumbent baseline run was needed.
- Probes P1, P3, P4a, P4b and P4c all behave exactly as in Stage A:
  - Breakaway is refused.
  - With assign failing, the check never ran.
  - An unproven stop (normal exit, after timeout, or raising) keeps the hold UNCERTAIN.
- P2 (WMI) was not rerun, per the boundary decision.

## Readiness and limits
- **Ready to apply** with `git -c core.autocrlf=false apply` of the forward patch, provided parent SW is still `8d9dc68c…` at apply time. At the end of this run the parent SW was unchanged and no pinned file had moved (P11's `upstream_learning.py` and tests did not move in this window). If the CPU worker changes SW again, re-derive and re-run. The delivered artifacts are the forward patch, the rollback patch and a candidate source copy.
- **Known limits.**
  - Broker-launched writers are out of contract on every path (P2 class, a known exposure, not a pass).
  - Every check end terminates all job members, including persistent daemons.
  - The POSIX branch is unexercised.
  - I1 still leaves UNCERTAIN.
  - The evaluator and checker author share the Sonnet role family.
  - This is same-source mechanism evidence from a controlled fixture, not an independent dataset or natural label.

## Deliverables (`build/engine-20261204/cohesive/`) and hashes
| file | sha256 |
|---|---|
| `p09-terminal-v2-parent-source_workflow.py` (compat candidate source) | `5294812c641c40c703206ac8769c32cc54cacdee825597f66d6f5488c92cd04d` |
| `p09-terminal-v2-parent-forward.patch` | `ee3f1d56f25ec665be37e41c83896479c8ceaf42b9f4aa309e6b362c2d1eb430` |
| `p09-terminal-v2-parent-rollback.patch` | `988f6c12729e20b764bb59ad4f966272650fd2076136e8dc452e50ca5b73a9ff` |
| `p09-terminal-v2-parent-manifest.json` (462 pinned parent files, aggregate `1195605b…3a9a`) | `48f9974bfb7c1a367729d06aadfdc6c636e4f24cfc2f529ee1d05440a1ac9c83` |
| `p09-terminal-v2-parent-check-report.json` (raw frozen-checker output) | `5d8f6db79031cca90776e71e3234c42f63b2f743665abc41617bb21825df618b` |
| `p09-terminal-v2-parent-stageB1.json` | `a9fd7b53373ff77c8c9d3693500816a0fc6eeea4a689a64b22fd1836ad990aff` |
| `p09-terminal-v2-parent-tests.json` | `a675fb77ccc0a968bbbfa988d5c4a2a670ca66a1de31f82b963bfc7a222cf3d3` |
| `p09-terminal-v2-parent-probes.json` | `4e5d362540446a31c32a695c2b7ffbc2a00fa9d5c9885af13c0c732542846671` |
| `p09-terminal-v2-parent-review.json` | `3341fb51910faca2ceb9b0adddf27708f8d18c250099e9ab5839be339aeb4fb6` |

## Admission, attempts, cleanup
- **Holds.** Own holds `dk-e1a713b94779` (attempt 1, released error: exact patch refused, nothing written), `dk-980490101852` (apply, proofs and checker) and `dk-536b60b0fca9` (tests and probes) were all reserved before any scratch or test. All read back RELEASED. One earlier invocation stopped on a manifest key name before any hold or scratch existed, so nothing was created.
- **Scratch.** `C:/hive-work/p09-checks/terminal-v2-parent-1/2/3` is retained, with all logs, and nothing was deleted.
- **Descendants.** Every bounded descendant exited by itself, and none were stopped by image name.
- **Bytecode.** Not scanned, so unknown.
- **Usage.** No models; tokens unknown; $0 extra.
- **Routing.** tester .95, weak-model Opus .499 / uncertainty .741 / complexity .432; the existing qualified Sonnet evaluator was reused for mechanical compatibility.
