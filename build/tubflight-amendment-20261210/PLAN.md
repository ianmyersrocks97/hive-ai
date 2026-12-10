# Tub Flight pressure test + tool intelligence amendment: plan (10 Dec 2026)

Inputs: Ian attached `HIVE_Tub_Flight_Pressure_Test_Tool_Intelligence_Amendment` and `HexGenieOS_Layered_Activity_Design_Note` with no words, which counts as a go. Conductor: Opus (this session). Ruflo routing was unavailable (MCP connect timeout). Fallback: the hive-team-tiers rule, Sonnet for code lanes and Opus to review and integrate. Workers do not commit.

## Ground truth at plan time (read-only, 00:55 local)
- Active run `tub-flight-recreation-20261209-b2`, arm **B (recreation)**. Packet `C:/hive-work/projects/tub-flight/packet`; reference/ is verifier-only. 10 frozen functional tests; the manifest is intact. The driver is `scripts/project_run.py`, with a single hard-wired route: `opencode-local` running `openai/gpt-oss-20b` at 32k. **No registry, discovery, selection or recipe step is consulted.** This is the "missing invocation path" that §1 asks about.
- The run has **two segments**, which must be reported separately (amendment §1/§6):
  - **b2a = fixed baseline.** Iterations 1-16 used the L15 prompt with stall cap 8 and a 1200 s deadline. It **parked at 6/10** (stall cap). An independent re-run of the frozen tests gave the same 6/10.
  - **b2b = changed regime.** Iterations 17 and on, resumed by Claude on Ian's "Continue this". It used 2 new prompt lines (`python check.py` is the only command; extend the build and don't rewrite it), stall cap 16 and a 2400 s deadline. Iteration 17 reached 8/10, adding t05 score/stage and t08 pause. Iterations 18-24 then held at 8/10 with t06 (win) and t09 (touch) still failing. b2b is not a clean baseline: it continued from b2a's best build with a different prompt.
- Visuals, audio and packaging are **not covered by any frozen test**. Screenshots are in the packet but nothing compares against them. audio.js is empty. So "8/10" means functional only.

## Lanes (disjoint files)
| Lane | Owner | Files | Delivers |
|---|---|---|---|
| T1 reconcile + windows | Sonnet | `src/hive/run_record.py` (extend; keep `failure_fingerprint` as is), `scripts/run_reconcile.py`, `scripts/hive_window.py`, `tests/test_run_record.py` | §1 per-round record for b2 (`<run>/reconciliation.json` + `RECONCILIATION.md`). HexGenieOS layers in HIVE Window: Communication, Work, Tools, Code, Tokens, from real runtime files, with unavailable metrics labelled as unavailable. |
| T2 adaptive policy | Sonnet | `scripts/project_run.py`, `tests/test_project_run.py` | §6 opt-in `--policy adaptive`: a checkpoint every 10 rounds, a 30-round cap, reroute focus to a different failing test after 2 identical fingerprints, then park as `fingerprint_exhausted`. `fixed` remains the default. |
| T3 circuit discovery | Sonnet (read-only) | `build/tubflight-amendment-20261210/T3-discovery.md` only | §3/§4/§7. Maps the existing registry, discovery, recipes, selector, Pantheon and outcome learning to the amendment roles. Covers tools that are installed vs callable vs qualified, where project_run bypasses them, the smallest additive integration, the A-arm spec, held-out C request, injected failure, invalid candidate, and the no-model and direct-coding baselines. |

## GPU queue (one gpt-oss slot; append to D:/myr5-work/modly-coordination.ndjson)
1. b2 finishes (park or pass). Preserve everything; no further edits to its regime.
2. **b3**: from scratch, current prompt, `--policy adaptive` (30 rounds, checkpoint 10).
3. **b4 control**: from scratch, current prompt, `--policy fixed` with the same 30-round allowance. b3 vs b4 = routing effect; b4 vs b2a = allowance + prompt (reported separately, per §6).
4. **A arm**: only after T3 specifies which original components are given. Seeding the whole reference build would pass trivially and prove nothing.

## Status (10 Dec)
- T1, T2 and T3 done in commit ed40af9; the queue fix is e516d02. T4 (`src/hive/project_circuit.py` + 6 tests + `configs/project_circuit.json`) is done; its hook plan is in its handback, to apply after b3/b4 finish, behind `--circuit`.
- `--circuit` with only `opencode-local` in the catalog parks on `fingerprint_exhausted` after 2 identical failures. Rerouting needs a second registered route of a different kind. Candidates are the NVIDIA small-model route and a direct Claude-coding baseline; neither is allowed to add paid spend.
- From iteration 24 on, b2 failed on the harness while another session's hexgenie-city Playwright held the CPU at 100%. `queue.ps1` waits for a quiet box before starting b3 or b4.

## Phase 2 (after T3 review): §7 minimum release
Route project_run through the existing circuit (registry → selector → dispatch → verifier → retained recipe), not a new orchestrator. Acceptance evidence:
- a new multi-step task produces a graph
- it finds and invokes an installed tool
- it combines 2 components
- the result is independently accepted
- it recovers from an injected tool failure
- 1 invalid candidate is rejected
- it reuses the recipe on a held-out request
- comparison against no-model and direct-coding baselines

No paid spend or publication is authorized.
