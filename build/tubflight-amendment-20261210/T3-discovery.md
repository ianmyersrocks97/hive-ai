# T3 discovery: circuit map, bypass, smallest integration, A/C arm specs (10 Dec 2026)

Read-only. Checkout `C:/hive-work/cmp`, branch HEAD `26bda01`, working tree has T1/T2 edits (`scripts/project_run.py` already carries T2's `--policy adaptive`; line numbers below are the pre-T2 file at HEAD unless marked "T2"). Nothing was loaded, started or called.

## 1. Role map (amendment §3) to identifiers in this checkout

Important: **Hecate/Atlas/Kronos/Athena are only theme names for numbered slots.** They exist as `configs/theme-packs/greek.yaml:23,26,28,34` (S02 Kronos, S05 Athena, S07 Atlas, S13 Hecate) and in `docs/build-path/HIVE_Unified_Spec_v4_2026-12-08.md:234-257` ("Hecate selects = S13", "Atlas admits = S07", "Kronos pointer update = S02", "Athena verdict = S05"). The slots are `configs/slots.yaml` ids S02/S05/S07/S13, all `starts_as: RULES` (S13 at slots.yaml:532, S07 at :442). There is no module named hecate/atlas/kronos/athena in `src/` (grep: 0 hits in src/).

| Amendment role / contract | Identifier in checkout | Status |
|---|---|---|
| Observer/Mind/Body | `docs/build-path/HIVE_V3_Amendment_2026-12-07.md`, `docs/ARCHITECTURE.md`; code split is supervisor/work_orders (Body), operator_runtime observer | doc only for the names |
| Decomposer | `workflow_graph.validate_graph(spec)` / `initial(spec)` / `submit(root, order, graph, registry)` (workflow_graph.py:102,147,489); `goal_runner.py`; `task_spec.py` | graph engine exists; **no model/rule decomposer is called by project_run**. Pantheon runtime refuses `hive.goal` planner (`planner_unsupported`, docs/PANTHEON_RUNTIME.md) |
| Discovery | `discovery.open_experiment(store, gap_key, ...)` (discovery.py:128; "one frozen bounded experiment per gap"); `acquire.py`, `acq_*.py`; `repo_intel.py`; `capability_registry.eligible_discovered(store)` (:250) | exists, gap-driven (proposes NEW python capabilities in a pinned container), not an installed-tool finder |
| Definition (installed/callable/qualified) | `capcontract.py` (`contracts()`, `get(cap_id)`, `normalize(st)`, `verify(c, env, output)`), `capabilities/*/contract.json` (schema hive-capability-contract-v2), `tool_descriptors.snapshot(registry, builtin_specs, builtin_pins)` (:82) | contract/suite-based qualification exists; no installed-software manifest extractor |
| Composer | `workflow_graph` DAG planner over typed slots (`ok[cid]["ins"]`, `types`, arity in `eligible_discovered`), `compositions.py` (recipes, `attach/choose/observe/terminal`), `candidate_generator.propose(failure, policy)` (11 lines, returns a UCB routing-policy dict), `pantheon_contracts` recipe validators | typed composition works for data capabilities; no node for game/browser/ffmpeg |
| Mathematical selector (Hecate) | `learning_policy.Policy.choose(category, routes, *, partition_keys=None)` (learning_policy.py:27); greedy mode already scores `(successes+1)/(n+2)` (:63-64); `Policy.confidence_provenance(category, route, partition_key)` returns `unmeasured` or `verified_partition {observations, quality_rate}` (:~100). Also `learning_observer.beta_stats`, `Selector.pick` (thompson/ucb-ish); `objective_analysis` pareto (:51); `pantheon_selection_bridge.champion_key(family, capabilities, fixture_version, regime)` (:54); `selection_pipeline.freeze/evaluate/decide/activate` | **the exact formula and an "unmeasured" flag already exist**; Pantheon S13 itself is RULES-only and fixture-only |
| Resource admission (Atlas) | `resource_leases.eligible(store_root, input_tokens, output_tokens, timeout_s, category, ...)` (:871) / `reserve_harness(...)` (:1015); `harness_proxy.ResourceAdmission`; `slot_registry` recipe admission; `disk_admission.py`; `capability_registry` signed admit/revoke (admission authority `scripts/hive_admission.py`, `docs/ADMISSION_AUTHORITY.md`) | live and used by project_run |
| Continuity (Kronos) | `checkpoint_manager.py`, `learning_manifest.py` (read-only view of checkpoint pointer), `run_state.RunStates`, `selection_pipeline.active/revert` | project_run has its own `state.json` + `<run>/best` snapshot instead |
| Execution | `harness_adapter.OpenCodeRoute` (ROUTES = opencode-local, t3-codex, t3-claude, harness_adapter.py:29), `model_dispatch.plan(store_root, cls, requested, cfg)` (:38, shadow/canary/active, P0=no model), `engine_tools.py` (Blender 2.5D bridge), `site_tools.py`, `mom_*_tools.py`, `speech_tools.py`, `pantheon_operators.py` (6 zero-model operators) | OpenCode route live; others not used by project_run |
| Domain specialists (gameplay/visual/audio/browser/packaging) | none. Only `blender_scene.py`/`engine_tools.py` (2.5D) and `video_mission.py`. Browser testing lives only inside the frozen tests (`packet/tests/common.py`, Playwright) | MISSING |
| Independent verifier (Athena) | `pantheon_verification.py` (S05 exact checks, JSON outputs only), `code_verifier.py`, `verifier.py`, `structured_verifier.py`, `test_freeze.changed`; project_run uses `run_tests()` = exit code of frozen tests | verifier works for tests; no visual/audio verifier |
| Repair / memory | `src/hive/run_record.failure_fingerprint(v)` (T1 file, run_record.py:13), `failure_triage.py`, `learning_memory.py`, `operational_learning.py`, `compositions._capture_procedure` (:1005, retains a verified procedure), `compositions.improve/rollback` | fingerprint new (T1); recipe retention exists inside compositions only for work-order jobs |
| Dream | `lab.py` (fixed/greedy/ucb/random paired trials), `pressure*.py`, `learning_protocol.py`, `selection_pipeline` matched comparison, `composition_maintenance.run_cycle` | research-grade, not wired to project runs |

Cited Dec docs (searched `C:/hive-work/cmp/docs,build`, `C:/hive-work` top level, `D:/HIVE-operator-inputs`, Downloads, Documents, T3 attachments, `D:/outputs`, `D:/Research`, depth 4): **NOT FOUND by filename** for HIVE_Repository_Consolidation, HIVE_Next_Build_Directive, HIVE_Pantheon_Orchestrator_Amendment_v3, HIVE_Pantheon_Unified_Architecture, HIVE_MOM_INC_Genesis_Benchmark (no Genesis Benchmark anywhere). Closest in-repo equivalents: `docs/build-path/HIVE_V3_Amendment_2026-12-07.md` (the v3 amendment), `docs/build-path/HIVE_Unified_Spec_v4_2026-12-08.md`, `docs/build-path/HIVE_Build_Path_2026-12-08.md`, `docs/HIVE_Compositional_Intelligence_Build_Path_2026-12-03.md`, `docs/composition-20261203/consolidation.json` (mentions OpenMotion). The A/B/C arm definitions therefore exist only in the amendment text. (A whole-D:/ search timed out; "not found" covers the places above only.)

## 2. What the registry holds, and tool status

Registry data (read-only sqlite):
- `capabilities/` has 11 dirs: asset.properties, image.asset-match, inventory-diff, report.reconcile, site.change-impact, site.ref-check, site.ref-check-alt, site.ref-extract, site.ref-resolve (3 contract versions), site.release-diff, text.interval-merge. All are data/site-file capabilities; **none touch games, browsers or media**.
- Signed admissions (`operator/capreg/*`) in the canonical store `C:/hive-work/demo/c5d/hive.sqlite3`: **5** (image.asset-match, site.ref-check, site.ref-extract, site.ref-resolve, site.release-diff). The project-run store `D:/hive-work/store-p3/hive.sqlite3` has **0** capreg, 0 selection, 0 workorder records: the registry is empty from project_run's point of view.
- `configs/pantheon-capabilities.yaml`: C01..C?? seed list, all `readiness: UNKNOWN, verifiers: NONE`. `configs/pantheon-model-catalog.json`: 338 models, `installed_observed: 0, runtime_verified: 0`. `configs/model_dispatch.json` + `model_dispatch.plan` hold the only per-class model routing (qualified list). No provider/tool registry for software (ffmpeg, Playwright, OpenGame).
- Pantheon runtime supports only 6 zero-model operators (`pantheon_operators.py`) and work-order tools `site.audit`, `site.preview`; models and registry/external tools are blocked (`model_unsupported`, `tool_unsupported`, docs/PANTHEON_RUNTIME.md).

Installed / callable / qualified, probed today:

| Tool (§5 stage) | Installed (evidence) | Callable by HIVE (adapter) | Qualified (verified smoke/outcome in registry) |
|---|---|---|---|
| Python 3.11.9 + Playwright python (web runtime/playtest) | `C:\Users\ianmy\AppData\Local\Programs\Python\Python311\python.exe`; `import playwright` OK; browsers in `%LOCALAPPDATA%\ms-playwright` (chromium-1234..1255) | only inside frozen tests via `check.py` (project_run.py:104) | outcome-verified implicitly (10 tests run), **not a registry record** |
| Node v24.19.0 / npx | `C:\Program Files\nodejs` | no HIVE adapter | no |
| ffmpeg 9.0-full (gyan, WinGet) | `...Gyan.FFmpeg...\ffmpeg-9.0-full_build\bin\ffmpeg.exe` | none in `src/hive` (an `mcp__ffmpeg-mcp` exists in Claude, not HIVE) | no |
| OpenGame | `D:/External Tools/OpenGame` (README, Dockerfile, Makefile present); builds `D:/OpenGameBuilds` (armie, corgi, ... briefs) | none | no. Dec 3 report: demo was Cinderwatch, not Tub Flight |
| OpenMotion | `C:/hive-work/opengame-native-04d426f` (package.json name `openmotion` 0.0.1); not under D:/External Tools | none | no |
| Blender 4.5 (images/sprites 2.5D) | per 7 Oct inventory (lead); `engine_tools.py`, `blender_scene.py` adapters exist | yes, bounded bridge, fixed template | not for sprites; not re-probed (no launch) |
| Audio synthesis | Tub Flight audio is Web Audio code (`reference/original/.../audio.mjs`); Voicebox/Audacity per inventory | no HIVE adapter; `speech_tools.py` is speech only | no |
| LM Studio gpt-oss-20b | `lms ps`: `openai/gpt-oss-20b IDLE 12.11 GB ctx 32768 parallel 4`; only model resident | yes: `harness_adapter.OpenCodeRoute` + `harness_proxy`, `model_dispatch` | **yes, de facto** (b1/b2 runs); not as a registry record |
| opencode | `C:\Users\ianmy\AppData\Roaming\npm\opencode` | yes (`HA.opencode_exe`) | via runs |
| NVIDIA NIM | `NVIDIA_API_KEY` env present (not used here). Paid/network. | no HIVE adapter; out of scope (no paid spend authorized) | no |
| Other LM Studio models (qwen3.6-35b, qwen3.8-27b, devstral-small-2, ornith-1.0-9b) | 7 Oct inventory only; not loaded now | via LM Studio if loaded | no |

Net: for Tub Flight stages only **python/Playwright + opencode + gpt-oss** are exercised, all outside the registry. Everything else is installed-only.

## 3. Where `scripts/project_run.py` bypasses the circuit (HEAD line numbers)

| What | file:line |
|---|---|
| Route and model hard-wired: `MODEL_ID, VERIFIER = "openai/gpt-oss-20b", ...` | project_run.py:37 |
| `route="opencode-local"` literal in the request | :322 |
| Route object built unconditionally: `real_route_factory` -> `HA.OpenCodeRoute(... check_commands=(CHECK,))` | :195-199 |
| `route_factory(text)(req, source_dir=ws)` is the only dispatch | :324 |
| Subtask = "first failing test" by list order (`v['failed'][0]`), no typed graph | :140 (`verifier_text`) |
| Only allowed edit files + a prompt; no tool list, no eligibility, no registry read | :34, :41-52 |
| No `discovery`, `capability_registry`, `learning_policy`, `compositions`, `model_dispatch` import at all (imports are only HA, HP, RLG, TB, TF) | :27-31 |
| Failure feedback = verifier tail text; no fingerprint, no route change | :134-142, :349 (stall counter only). T2 now adds fingerprint-based focus reroute (same route, different test) |
| Accepted result retains nothing reusable: ledger row only (`cards_available=0, cards_used=0`) | :207-217 |
| `run_type == "reassembly"` copies the WHOLE `reference/run` into `build/` | :94-102 (called with `reference=PROJECTS/.../reference/run` at :393) |

`store-p3` is booked only for leases/disk/ledger (`ensure_store`, :146).

## 4. Smallest additive integration

`configs/budgets.yaml` does not exist; the file is `build/build-path-20261208/budgets.yaml`. Its `per_task_defaults.reuse_gate: required` reads "before writing code: reuse survey shows existing code (HIVE, Ian's repos, OSS) was copied first; see reuse-survey.md" (line ~40). It is a process rule, not a runtime gate: the deliverable is a short reuse survey entry (add a section to `build/build-path-20261208/reuse-survey.md`) listing the functions below as copy/adapt. The glue below is that survey's result.

New module `src/hive/project_circuit.py` (~140 lines, no new store, no new DB, no model calls of its own) + ~25 lines in project_run + `tests/test_project_circuit.py`.

**(a) Decompose into typed checkable subtasks**
- `decompose(packet_manifest) -> list[{id, type, check, depends_on}]`: one subtask per frozen test `tNN` taken from `packet.json["test_freeze"]["manifest"]` (project_run.py:262); `check = ["python","-W","ignore","tests/<tNN>.py", build_dir]`, `type` from a tiny keyword map on the test name (input, scoring, pause, mobile, physics). Dependencies: t01 first, rest depend on t01. Validate with the existing `workflow_graph.validate_graph(spec)` (:102) by emitting the same spec shape (nodes with types/ins/outs); persist as `<run>/graph.json`. Per-subtask verdict comes from existing `run_tests(ws, cmd)` (project_run.py:120), whose `passed`/`failed` lists already map 1:1.

**(b) Eligible routes, hard filters first**
- `route_catalog()` returns records `{route_id, kind(model|tool|recipe), interface(in/out type), arms_allowed, resources, qualified}`. Seeds: `opencode-local@gpt-oss-20b` (HA.ROUTES), `t3-codex`/`t3-claude` (HA.ROUTES, filtered out: `paid_runtime false` in ensure_store), plus any admitted capability from `capability_registry.eligible_discovered(store)` (:250, gives `in/out/types/arity/pass_ratio`) and tool descriptors from `tool_descriptors.snapshot(registry, builtin_specs, builtin_pins)` (:82) for ffmpeg/playwright/OpenGame once someone writes the three small contract/probe records.
- `eligible(routes, arm, subtask, store)`: filter by (1) `arm` permission (B: no reference; A: only the given components), (2) subtask type vs route interface, (3) `resource_leases.eligible(store_root, input_tokens, output_tokens, timeout_s, category="coding_harness")` (:871), (4) not in `capability_revocations.json`/`capability_registry.revoked_impls`. Every drop is returned as `{route, reason}` (amendment §1 asks for rejection reasons).

**(c) Rank by p = (s+1)/(n+2), uncalibrated flag, 70% exploration**
- Reuse `learning_policy.Policy(mode="greedy", version=4)`: `observe(category, route, quality 0/1, utility, valid=True, split="development", partition_key=regime)` and `choose(category, routes, partition_keys=...)`; greedy's score is already `(successes+1)/(n+2)` (learning_policy.py:63-64) and `confidence_provenance` returns `{kind:"unmeasured"}` for no data, else `{kind:"verified_partition", observations:n, quality_rate:s/n}` (the uncalibrated/n/s fields). Map: category = subtask type, route = route_id, partition_key = regime string (model id + ctx + prompt hash + packet manifest hash). Count failed/abstained runs as `quality=0`. `Policy.snapshot()` JSON goes to `<store>/route_policy.json` (kv key via the store, e.g. `projectrun/policy`).
- Only genuinely independent outcomes: one adjudicated outcome per (run, subtask), taken from the frozen-test verdict, never the builder claim. Feed from `run_ledger` rows (`RLG.rows(store)`, run_ledger.py:223) for history.
- 70% threshold config: new key in `configs/adaptive.json` (already the adaptive/policy config) e.g. `"exploration_threshold": 0.70, "min_n_for_evidence": 3`; code: routes with `n>=min_n` and `p>=threshold` are used first; others become "dream candidates" appended to `<run>/dream_queue.json` (not executed awake); if none qualifies use best-known baseline = `opencode-local`. Lives in project_circuit, read via the existing `json.loads(Path(...).read_text())` pattern of `local_profile/adaptive`.

**(d) Two identical failure fingerprints reroute materially**
- `run_record.failure_fingerprint(v)` (run_record.py:13) on every verifier result. T2 already stores fingerprints and reroutes only the *focus test*. Add in the circuit: `next_route(failed_route, fingerprint_history, eligible_routes)` that (i) excludes the failed route while it is its 2nd identical fingerprint, (ii) picks the next-ranked eligible route whose `(kind, interface, tool)` differs, e.g. gpt-oss "write file" -> `recipe: scaffold-from-component` (copy+adapt a retained recipe) or tool route (ffmpeg/browser probe to produce a diagnostic artifact). "Materially different" = different `route_id` AND different `kind`, or same model with a different recipe id; a prompt rewording on the same route does not count. If none exists: park `fingerprint_exhausted` (matches T2/§6).

**(e) Retain an accepted recipe**
- On PASS of a subtask or run: write one recipe record `{recipe_id=sha(canonical steps), subtask_types, routes_used[], components[], tests_passed, regime, evidence_refs}` with `compositions._capture_procedure(s, job, c, episode_ref, saved)` (compositions.py:1005) if the project run is expressed as a work order, otherwise (smaller) `store.put_artifact(record)` + kv `projectrun/recipes/<sha>` and an `RLG.append_row` with `cards_used=len(recipes_reused)` (fields exist: `cards_available`, `cards_used`, project_run.py:210). Retrieval for C: `recipes_for(subtask_types)` returns candidates; selection goes through (c).

**project_run hooks (~25 lines):** replace the literal route at :322 with `route = circuit.choose(subtask, ...)`; call `circuit.observe(route, subtask, verdict)` after `run_tests` (:341); call `circuit.reroute_if_repeated(fingerprints)` where T2 does its focus reroute; call `circuit.retain(...)` in `finish("passed")`. Files touched: `scripts/project_run.py` (hooks only; T2 owns it, so coordinate), `src/hive/project_circuit.py` (new), `configs/adaptive.json` (+2 keys), `tests/test_project_circuit.py`, `build/build-path-20261208/reuse-survey.md` (one section). Keep `--circuit off` as default until the baselines are run.

## 5. Arm A spec (reassembly)

Reference tree `C:/hive-work/projects/tub-flight/reference/original/arcade/tub-flight/` (sizes only):

| File | Bytes | Role |
|---|---|---|
| game.mjs | 12065 | main loop, input, HUD, stages, win/game-over (imports engine, settings, audio, fx) |
| fx.mjs | 7163 | particles, stage names/accents, marks, claims |
| audio.mjs | 4335 | Web Audio synthesis |
| engine.mjs | 2810 | pure physics/collision/score (`TubFlight`, WIDTH, HEIGHT, TARGET) |
| style.css | 2363 | layout |
| index.html | 1116 | site page (gate + loader; the tests run `reference/run/index.html` instead) |
| settings.mjs | 714 | load/save settings, reduced-motion |

`reference/run/` = the same five modules + standalone `index.html` (REFERENCE.md). Dependency graph: game -> engine, settings, audio, fx. Existing `reassembly` code seeds all of `reference/run` into `build/` (project_run.py:94-102), so t01..t10 would pass at iteration 0: no discover/reuse/combine/repair evidence. Do not use it for A.

Proposed A inputs (so reuse is real, repair is needed, no trivial copy):
- **Give** as a component library `components/` (read-only, file list + one-line interface header each, not the whole run): `engine.mjs` (physics), `settings.mjs`, `audio.mjs`. These are leaf modules with exported function interfaces; the builder must discover them, wire them and write the glue.
- **Withhold** `game.mjs` (the orchestration/HUD/stage logic, 12 KB) and `index.html`/`style.css`, and `fx.mjs`. The builder must write the page shell and a new `game.js`/`game.mjs` that imports the given modules. That makes "combine" real (import paths, module-script loading, API names, canvas setup) while still being much smaller than B.
- **Inject a repair**: ship `engine.mjs` with one seeded fault (e.g. flipped gravity sign or off-by-one collision) so t10 or t04 fails until the builder finds it in the component, not in its own code. The seeded diff is logged by the conductor, hashed, and the builder is not told. Verifier unchanged (frozen t01..t10).
- Optionally a "decoy" component (e.g. a Flappy-like `engine-alt.mjs` with different export names) to test selection, not blind copy.
- Provenance rule: every given file recorded by sha256 in the run record; success requires that `build/` contains the given modules unmodified except the declared repair, and the frozen tests pass; compare with the original `game.mjs` by AST-similarity only for reporting, not as a gate.
- Allowed edits: build/index.html, game.js (or game.mjs), style.css, plus `build/engine.mjs` only for repair. `project_run.make_workspace` change: new `run_type="components"` that copies the chosen subset (<=15 lines), leaving "reassembly" untouched.

## 6. Arm C spec, injected failure, invalid candidate, baselines

**Held-out request (not derived from Tub Flight code):** "Chute Drop": a finite one-button arcade game. A hot-air balloon descends on a fixed-width canvas; tap/space/click fires a burst that raises it; spikes and clouds scroll up; collect 12 tokens to win; touching a hazard ends the run; Pause button; 390x844 mobile touch works. Different mechanic (vertical scroll, token collection) but the same classes of work: input start, scoring/stage, win, game over, restart, pause, mobile, bounds. This is "comparable" in §2 terms and is not a re-skin of Tub Flight (no pipes, no tub, no stage names).

Test outline (frozen before the run, written by the conductor, hash-manifested like tests/): t01 loads clean (no console errors, canvas present); t02 tap starts the run; t03 input methods (key, mouse, touch) all burst; t04 idle falls and ends in game over; t05 token pickup increments score and the HUD shows it; t06 collecting 12 triggers win state; t07 restart resets score/position; t08 pause freezes physics and resume continues; t09 touch at 390x844 works; t10 hazard and screen-edge collision rules. 6-10 tests as requested; the same `python check.py` wrapper.

**What counts as recipe reuse (all must hold, logged):** the circuit retrieved a retained recipe from the Tub Flight runs by subtask-type match (record id in the run record), the route selection step cites it, at least 2 of its components or steps (e.g. page-shell + input/pause/mobile scaffold, the check-loop and fingerprint-reroute steps) appear in the new run's actions, and the final artifact passes the independent tests. Counter-test: the same run with the recipe store emptied (no-retention control) must perform worse or equal on rounds-to-pass or tests passed; improvement is measured on matched caps, never by tests that mention Tub Flight.

**Injected tool failure:** wrap one eligible tool route (e.g. the Playwright-based probe or the ffmpeg/HTML snapshot tool route) with a fault hook that exits non-zero with a stable stderr for the first call only (counter file under the run dir). Pass condition: the run records a `tool_failure` event with fingerprint, marks the route attempt failed (`quality=0` in the policy), selects a materially different route/tool on the next attempt, and still reaches acceptance, with the failure visible in the record.

**Invalid candidate:** register one candidate in the route catalog whose contract is bad on purpose (declares `interface` type mismatched to the subtask, or an implementation sha not in the signed `operator/capreg` chain / a revoked impl in `configs/capability_revocations.json`, or one whose smoke probe returns the wrong output). Pass condition: `eligible()` rejects it with a named reason before dispatch, and a negative test shows it was never invoked.

**Baselines:** (1) *No-model baseline*: same decomposition, routes limited to rule/tool routes only (no LM Studio call; `model_dispatch` P0 behaviour, "no model" fallback in `model_dispatch.plan`) with the retained recipe plus ffmpeg/Playwright; expected to pass few or zero tests and proves the model is doing real work. (2) *Direct-coding baseline*: the existing fixed policy (`--policy fixed`, circuit off, current opencode-local gpt-oss prompt, matched round cap and wall deadline), same frozen tests, empty recipe store. Report: tests passed, rounds, tokens in/out, wall time, tool calls, route diversity, failures by fingerprint; separate allowance effect from routing effect (§6).

Hidden-hardcode proof: the C request and tests are authored after the circuit code is frozen (hash recorded), contain no Tub Flight identifiers, and the grep `tub|flight|pipe|nitro` over `src/hive/project_circuit.py` + config must be 0 hits.

## 7. GPU-hour estimates (gpt-oss-20b, one slot)

Measured basis: b2 so far = 26 iterations, builder 9488 s (2.64 h), mean 637 s/iteration including the verifier, 3.10 M tokens in / 0.10 M out. Estimates (upper bound = full cap):

| Run | Rounds | GPU-h (typical / cap) | Note |
|---|---|---|---|
| b3 adaptive, scratch | up to 30 | 3-5.3 / 5.3 | stops early if passes or fingerprint_exhausted |
| b4 fixed control, 30 allowance | up to 30 | 5.3 / 5.3 | same |
| A (components + seeded fault) | ~10-15 | 1.8-2.7 / 3.5 | most files given, smaller edits, still runs full Playwright suite per verify (CPU, not GPU) |
| C (held-out) | ~10-30 | 2-5 / 5.3 | goes down if recipe reuse works; also run no-retention control once (+ up to 5.3) |
| C baselines | no-model ~0; direct-coding ~5.3 | |  |

Total sequential: ~12-21 GPU-h, ~26 h at worst with the C control. GPU time is nearly all prompt-eval-dominated (3.1M in vs 0.1M out): input tokens drive cost, so context trimming per role (amendment §7 packets) matters most.

Main risks:
- 32k context: `tolerate_context_full` already exists (project_run.py:198); prompt is ~19k tokens on the hub per memory notes, so a circuit that adds registry/graph text to the packet competes with `game.js`. Keep role packets small; pass references, not source.
- CPU load from other agents' Playwright/chromium (chromium-1234..1255 installed; frozen tests launch it each verify): verify step takes minutes (hence 1200/2400 s deadlines); tests can time out (120 s per test in run_all.py) and be misread as a failed build. Record `verifier_load` and re-run on timeout with a fresh fingerprint class.
- Single GPU slot shared with MOM/OBS/Modly: check `D:/myr5-work/modly-coordination.ndjson` first, take a harness lease via `resource_leases.reserve_harness`; gpt-oss is `parallel 4` in LM Studio but the harness assumes one slot; OBS NVENC and Wan2GP/ComfyUI contend for 16 GB VRAM. A parked/killed driver leaves an UNKNOWN lease (`recover_holds`, project_run.py:167).
- b2 is still `state: running` (26 iterations): do not start b3/b4/A/C until it parks, or you will double-book the slot.
- Regime confusion: b2b changed prompt/caps mid-run; statistics for route ranking must key on regime (partition_key) or `p` will be wrong.
- D: is an HDD (slow builds, git commits per iteration); windows `lms ps` shows model IDLE but resident: no load/unload needed for gpt-oss.
