# P09 terminal v2: activation boundary decision (independent, read-only)

**Recommendation: ACTIVATE the terminal-v2 release rule in a limited, explicit way. Do not keep it inactive, and do not narrow it to "no-check-execution only".** Two conditions come first:

- (1) Record a contract-scope decision *before* activation. This is not a relabel.
- (2) Rebase the candidate onto the current parent and run it through the existing parent-compatibility stage. Do this after the running CPU job `sj-2eb15f915929` is terminal.

No OS sandbox is claimed. The frozen 16 cases, v1 NONPROMOTED and every earlier verdict stay as they are.

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Inputs re-hashed:
- review JSON `80a99ccd…f56d`
- probes `f4d7d5c0…4532`
- candidate SW `D:/hive-jobs/sj-6b8e03b50336/deliver/final/src/hive/source_workflow.py` = `a7f724e0…031a`; orig `0894096e…`

I read the review md/json, probes, acceptance v1 (gated cases, expected maps, requirement r2, safe-outcome rule) and the T1/T2 case construction in the frozen checker, and I diffed the exact source ignoring line endings. Root hold `dk-bb2e4055a3ec` (pid 21792, token `134410452943140077`) was live with a matching start token, checked through a closed ReadOnlyStore immediately before writing these files. There was no execution of any kind: no probes, no model, no torch, no network, no edits.

## Why L1 is not a new trust class (evidence)

1. **The incumbent already releases while out-of-tree writers live, on two paths.**
   - Success: the frozen observation I2 (incumbent) shows RELEASED/**ok** while a detached writer is alive and writes after release.
   - Check timeout: acceptance N3 is "FAIL on the incumbent too": BLOCKED leads to RELEASED/error after an unconfirmed tree kill while a child still writes.
   - The incumbent's UNCERTAIN on *failed exhaustion* comes only from the coarse `outcome = "unknown" if started`. It is not a consistently applied safety property.
   - Static inference (not probed): a WMI writer from a check on the incumbent's success path would release **ok**.
2. **Requirement r2 is scoped to descendants.** Its text is "an unconfirmed **check descendant** that may write". The safe-outcome rule is about descendants too. P2's writers are created by `WmiPrvSE` (`Win32_Process.Create`) and are not descendants of the check. L1 is outside the frozen requirement's own language. The review correctly says it did not change any gated verdict.
3. **The frozen targets require releasing after a check has run.** T2 (`edit-rejection-failed-check-no-change`) applies an edit, runs a failing check, then exhausts, and it requires RELEASED/error. R1 requires RELEASED/ok after checks. A rule that releases only when no check executed **fails T2**, so it could not pass the frozen 16 without changing acceptance after the results are known. That would be relabelling, so it is rejected.
4. **Net exposure** (path × writer class that can survive a release):

| path | incumbent | candidate |
|---|---|---|
| success | detached, orphaned and broker writers (releases ok) | broker only (job killed and proven empty) |
| check timeout | unconfirmed members and broker (releases error) | broker only (unproven gives UNCERTAIN) |
| failed exhaustion / prepare git error | none (UNCERTAIN, but T1–T4 fail) | broker only |
| assign/resume failure | n/a | none (proven never ran, P3) |

Within the contract (normal process creation, including detached, orphaned and breakaway attempts, P1 and P7), the candidate is strictly safe and the incumbent is not. The only exposure the candidate adds is broker-created writers on the exhaustion and prepare-failure paths. That class is already accepted on the incumbent's success and timeout paths.

## Decision to record before activation (explicit, uniform, not flag laundering)

> A disk-hold release after a check proves exit of every process in the check's Job Object. That covers all processes created by normal process creation from the check, including detached and orphaned descendants and breakaway attempts, which are refused. Processes created on the check's behalf by OS brokers are **out of contract on every release path (success, timeout, failure alike)**. Brokers here are WMI, Task Scheduler, the service control manager, DCOM out-of-process servers, and WSL/VM/container runtimes. Checks are trusted native commands, and this is **not an OS sandbox**. P2 is recorded as a known out-of-contract observation, never as a pass.

This is a scope statement on the trust boundary that both the incumbent and the candidate already rely on. It is not a per-contract capability flag. A per-contract "spawns no broker processes" declaration would be unenforceable, because any script can reach WMI or COM, so it is not recommended.

## What actually closes it (smallest bounded steps)

1. **Contract decision record.** The text above goes in the activation record, citing I2 (incumbent), the N3 note, requirement r2 and P2. v1 NONPROMOTED (E5: a normal detached descendant, which is in contract) stays.
2. **Rebase / parent compatibility.**
   - Apply the 7 semantic hunks to the current parent SW `8d9dc68c…`. They touch the imports, `_run_check`, `_run_claimed`'s generic except, `_drive`'s prepare and exhaustion. The base-only fixes touch `_propose` and `_recover_reply`, which are disjoint regions.
   - The rebased bytes are a new identity, so evaluate them through the deferred parent-compatibility stage. Run the frozen checker `0109…d4c` with acceptance `5befeb…0842` unchanged; it must give 16/16. Also run `tests/test_source_model_service.py`, the four nearby files, and the frozen P1/P3/P4 probes. P2 is expected to stay out of contract.
   - Do not overwrite a job's retained closure.
3. **Timing.** Swap only after `sj-2eb15f915929` is terminal, then restart the registered supervisor onto the combined bytes. A running process keeps its imported SW.
4. **Accepted behaviour change.** Every check end now kills all job members, including persistent daemons such as Gradle or MSBuild node reuse. Record this as intended. It is a performance-only effect.
5. **Optional, small evidence addition (fold into the rebase bytes if wanted).** Record `job_stop: {proven, active_processes: 0}` in each check result, so a later RELEASED/error is auditable from the job record rather than inferred.

## Not recommended now

- **A WMI-parent sentinel** after stop: one Toolhelp snapshot, and any live process parented by `WmiPrvSE.exe` and started after the check began raises `WriterMayRemain`. It would close P2 exactly with a low false-positive rate. It does nothing for Task Scheduler, services, WSL or containers (WSL Linux processes are not Windows processes). That makes it probe-shaped closure. Build it only if a real contract's checks are shown to use WMI.
- Treating the svchost/scheduler/service/WSL family the same way would produce frequent false UNCERTAIN results on a busy desktop, and would amount to an OS sandbox by other means. Do not build it.
- The prepare-git caveat in T3/T4 ("a completed `CalledProcessError` leaves no writer") holds for the git commands `_prepare` actually runs: `rev-parse`, `ls-tree`, `archive`, and `apply` without `--index`. None of them triggers detached auto-gc. A user-level `core.fsmonitor` daemon would write to the source repo, not the job dir. If hardening is wanted, add `-c core.fsmonitor=false`. It is not a prerequisite.

## Residual limits stated with the activation

- Out of contract: L1 (broker writers). The POSIX path is unexercised (a zombie leader may give an over-conservative UNCERTAIN).
- The evaluator and the checker author share the Sonnet role family.
- Parent compatibility is unproven until step 2.
- The C: and D: volumes are nearly full (C: about 19.8 GB free, D: about 5.7 GB free at the earlier check), so an out-of-contract writer after release would matter more. That is one more reason to keep the scope statement explicit, and it does not justify keeping UNCERTAIN only on the failure path.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5, authorized subscription, $0 extra. No nested workers, polling, private evaluator, reserved inputs or brain. No source, config, canonical, supervisor, model or native action.
