# c5d hour-24 checkpoint (architecture freeze), written 28 Nov 16:40 PT (hour 16.9)

Code is frozen at **0029760** on build/prototype, checkout C:/hive-work/cmp, with tag `c5d-h24`. From here on, engineering changes require an observed defect, a failed requirement or a bounded HIVE-generated adaptation, per plan section 4. Repair time is logged separately from test and observation time.

## The loop as built (all through existing machinery)
1. **Goal:** `hive job submit`.
2. **Supervisor:** queue, leases with start-time tokens, checkpointed recovery, singleton instance.
3. **Artifact:** goal_runner typed DAG plan with retained capabilities in pinned containers.
4. **Verification:** independent oracle check per step.
5. **Experience:** a MemoryStore episode, plus `hive job feedback` for operator-reported wrong results.
6. **Sleep cycle:** `hive.maintenance.run_cycle`, after 8 episodes or 4 h with at least one new episode.
   - It promotes passed gap-discovery experiments.
   - It acquires one recorded gap through the g3 campaign driver.
   - It ranks failures by `frequency × impact / (repair_cost + ε)`.
   - It runs one bounded improvement: a qualification-gated repair, or a contract-version upgrade.
7. **Decision:** the signed authority `scripts/hive_admission.py` rechecks everything, or the candidate is rejected with evidence.
8. **Restart and reuse:** the supervisor restarts on new code; retained capabilities run with 0 model calls.

Supporting machinery:
- **Local-only:** `configs/runtime_profile.json` makes hosted inference refused at `Model.__init__`.
- **Attempt ledger:** tamper-evident, at `~/.hive-spend/campaign-c5d-attempts.jsonl` (HostedLedger), 256 total with day caps.
- **Preferences:** persist across restarts and only tighten limits (CUSTOMIZATION.md).

## Evidence so far
- **Tests:**
  - S0 full suite 2056/0/7 (BASELINE_S0.md).
  - Targeted gates on every merge: 287 → 359 → 397 → 406 passed, 0 failed.
- **Independent reviews:**
  - R-01 BLOCK, fixed.
  - R-02 BLOCK, fixed.
  - R-03: WO-01 sound, WO-02 gaps fixed.
  - R-04 changes required, fixed.
  - R-05 accept with fixes, fixed.
- **Real jobs:** A1–A3, B1–B4 and reruns COMPLETE; A4 FAILED on the known extract bug.
- **Local learning: 4 of 4 experiments correctly REJECTED, no capability gain yet.**
  - Extract repair 1: dev 8/9, out-token cap.
  - Extract repair 2: gained 9, regressed 2 on the sealed 62-case qualification set.
  - Resolve 1.1.0 upgrade 1: 2 calls, input cap.
  - Resolve 1.1.0 upgrade 2: 3/10 dev ×2, input cap.
  - Both v1 bases are exhausted (2 per base).
  - Process repairs between attempts: WO-05 (whole parent body, decoded dev cases) and WO-08 (8k-token packet).
- **Image:** the sealed holdout was spent with FAIL 1/3; workflow C is blocked.
- **Next learning target:** gap `site.change-impact` (workflow B's "broken references they affect"), recorded by job `j-98213ce7cd55`. It runs as an acquisition campaign on campaign day 1 (after 28 Nov 23:48 PT). Day 0's 4 model-using experiments are spent.

## Ledgers at the checkpoint
- Runtime attempts: 13 of 256 (day 0: 13 of 48). External API: $0.
- Coding agents: $100.40 list of $500. Integration category: $225.
