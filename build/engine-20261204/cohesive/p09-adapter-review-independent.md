# P09 A/C/E adapter plumbing — independent review (Opus 5.5)

**Verdict: NEEDS_FIXES** (scoped). The run-002 fixture evidence holds up for what it claims: a real CPU LoRA update, a hashed PEFT artifact, behaviour that changes only when the adapter is selected, a restored base, serialized switching and a fault reset. Five defects need fixing before the parent wires this into normal gated serving or selection. Three of them reproduce with stdlib-only probes. None of this is a useful-specialist claim: data eligibility is still unqualified. The P08 ranker and production gate are unchanged. This review did not edit or re-adjudicate the original 12 objectives or the 48/15 dispositions.

Source `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, with accepted dirty P08+P09 files (printed first). The root hold `dk-bb2e4055a3ec` was verified as canonical RESERVED, pid 21792, with a live `_start_token` matching `134410452943140077`, both before the probes and before these report writes. No source, config, canonical record, supervisor or model was changed. No model was loaded or trained.

## Reviewed hashes (sha256)
| file | sha256 |
|---|---|
| src/hive/adapter_runtime.py | 7e8c70bcec81f1c34a91bbdc2471c4e61314d27e1d0f04452f9bcfed6c3bf84d (= `engine_sha256` recorded in run-002, so the run used these bytes) |
| src/hive/model_registry.py | d337042db68bdc34489195daae259b3e40cb570e7b179154f2180aafcdf40504 |
| src/hive/adapter_learning.py | 60915d058158e6f40f8084e5bd5612eda8b31b479d6be92270b7861090d55193 |
| src/hive/m2_model.py | 721be74a5165e5e622e120b01c3a60998337d98a6d14ec4eda3a0cecfe9ed54f |
| tests/test_adapter_lifecycle.py | 72a64be65d29493df4ca62e075dce255f308ee9e35dedc745d70f659304423af |
| tests/test_adapter_binding.py | d8d00d2f82008c99a8eb47ece9bb1df3ee04c588c300e9371a8de40263a29dac |
| src/hive/selection_pipeline.py (read only) | 0f8ff9310eb64f9b200d70504c178fb56c4641b6e7022986b3f7c92d5efcda74 |
| src/hive/checkpoint_manager.py (read only) | 4d25676ae0a17cd5496ed1e7157c6bd509c73d470ca39f4b26f3a01617d66476 |
| src/hive/resource_leases.py (read only) | 968c235161f0d0818077dc313f68bcecd606bd7dcb43faf56ea88d4c6730a382 |
| src/hive/local_profile.py (read only) | cd76b6298b3c03ef023214cb9b6ad12f18f760f2e08484e815a15dc85335dea2 |
| configs/model_dispatch.json (read only) | 7faad1efed63ea3de30542dc4cb581a87225994ee7598dfc789ff43462455b0b |
| p09-adapter-ACE-report.md | 19b072d8249674d765a2dbf2bdec981e98169340436abce8800a065306afff52 |
| p09-adapter-plumbing-report.json | 05b6cbbbbcec1860fce805ab6cd29571113cbf9235089360480afd94199131dd |
| p09-adapter-qualification.json | 8dacb89609a9e5744e80652fe0ad32285d77c95e8ecf7dafb3c11b7a7da69155 |
| p09-adapter-train-spec.json | 781507b22743d850f4d4aa19962080f7eed51dcb2aeafb7850d68eaff269b979 |

## Must-fix findings (author-owned files)

**F1. An "unknown" outcome frees the lease slot while a child may still run. REPRODUCED.** `adapter_runtime.Operation` reserves a plain `local_training` lease (`adapter_runtime.py:399`). `RL.settle(..., "unknown")` turns a lease without occupancy into `SETTLED` (`resource_leases.py:1240-1246`). Only the disk record becomes UNCERTAIN. Both the docstring (`:390`) and the `run_fixture` comment (`:509`, "keep both holds UNCERTAIN") are therefore wrong. The test at `test_adapter_lifecycle.py:102` checks only the disk record.
- Probe P1 (fixture store): after `close("unknown")` the lease was `SETTLED/unknown`, with `live=[]`, `unknown=[]` and `physical_holds=[]`. A second `Operation` on another path was then **admitted** (`rf-f152153c6200`).
- The same hole applies to owner death. If the parent dies, `_reconcile` marks the lease UNKNOWN. A plain UNKNOWN lease is not live, so the slot frees while the orphaned trainer or server keeps running. The children are not in a Job Object, and their PID+token is recorded only in the report, not on any hold.
- Minimal fix, reusing the existing mechanism: reserve with `hold_model=<"peft:"+base_id>`. That is the existing `occupancy="until_completion"`, which `reserve` already allows for non-resident, non-harness leases. Both owner-death and `unknown` then keep `_physical_hold` until `reconcile_occupancy`. Also put spawned children in a Windows Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (about 15 lines of ctypes in `spawn`), so that owner death means child death. Add a test asserting `RL.status(...)["physical_holds"]` after `close("unknown")`.

**F2. `Registry.restore` returns the wrong incumbent, and the registry is a second activation system. REPRODUCED.** `restore` pairs restores with activations by count (`model_registry.py:163-168`).
- Probe P2: activate A, restore, activate B, activate C (expected B), restore. The incumbent came back as `None` (base) instead of B.
- `restore` also has no compare-and-set.
- Beyond the bug, `Registry.activate/restore/incumbent` plus `events.jsonl` duplicate P08 `selection_pipeline.activate/revert` and `checkpoint_manager` (CAS `_switch`, `_check_compatible`, `rollback_compatible`, review_gate).
- Minimal fix: delete `activate`, `restore` and `incumbent` from `model_registry`. Keep `put`, `get`, `reject` and `candidates` as an immutable identity store, and route activation through P08 (see the integration section). The fixture's activate→restore probe becomes a fixture-store `selection_pipeline.activate(fixture=True)` and `revert`.

**F3. `qualify_plumbing` trusts caller flags. REPRODUCED.** Probe P3: a hand-written report made of booleans, with `base_sha256: "not-a-hash"`, one refusal `{"one": 400}` and one sequential row, returns `plumbing_complete: true`. The test fixture `good_report()` (`test_adapter_lifecycle.py:114`) is itself such a forgery.
- Every stage reads a self-reported boolean: `base_weights_unchanged`, `base_restored_equal`, `served_text_differs…`, `effective_logit_change`, `children_exited`. `mismatch_refused` accepts any non-empty subset.
- Derive each stage from primary fields instead:
  - `is_sha256(base_sha256)`, equal to `identity_after.identity.base_sha256`.
  - The served `identity_after.identity.adapters[adapter.id]` equal to `adapter.adapter_sha256`, and equal to the digest of the trained `adapter_files`.
  - Train `runtime.sha256` equal to the served `runtime_sha256` (true in run-002: `8353a2c7…`).
  - `base_state_digest_before == …after`.
  - Contents compared from `sequential`: base1==base2, adapter1==adapter2, base1!=adapter1.
  - `target_logprob.adapter > target_logprob.base`, numerically.
  - The refusal key set exactly `{wrong_adapter_sha256, wrong_base, wrong_runtime, label_names_other_adapter}` → 409 and `unpinned` → 400.
  - `resources_released_after_exit`: read the canonical lease `rl-…` (SETTLED) and disk `dk-…` (RELEASED) by rid through `executable_skills.ReadOnlyStore`, not `children_exited`.

**F4. Served tokenizer/template identity is a copied label, not a physical identity.**
- `PeftEngine` recomputes only the weight hash. `tokenizer_sha256` and `template_sha256` are copied from `spec["expect"]` (`adapter_runtime.py:299`), and the render kwargs come from `spec["template_kwargs"]`, unchecked. A swapped `tokenizer.json` or edited template would still pass the 409 checks and the echo check.
- `base_identity` hashes `tokenizer.json`, `vocab.json`, `merges.txt` and the template string. It leaves `tokenizer_config.json`'s other fields (special/added tokens, eos/pad) and `generation_config.json` out of any identity. `config.json` is hashed into the base record but is not in the binding or the serve check.
- The client echo check (`m2_model.py` `echo_ok`) only proves the server echoed the request it accepted.
- Minimal fix: in `PeftEngine.__init__`, call `MR.base_identity(snapshot, model_id, kwargs)` and require its `id == expect["id"]`. Add `tokenizer_config.json` and `generation_config.json` to the hashed tokenizer files. Bind the base record `id` (which covers weights, tokenizer, template+kwargs and config) in the binding.

**F5. The promised trainer-env repair was not done.** `adapter_learning._persist` still probes `importlib.util.find_spec` in the HIVE base interpreter (`adapter_learning.py:92`), so `adapter-plan` keeps reporting the training packages as missing. It also always appends the static blocker "Verify adapter export and selection through the actual serving API" and keeps the GGUF-base blocker. None of these reflects the P09 evidence.
- Minimal fix: add an `identity` worker command (`print(json.dumps(runtime_identity()))`) and have `_persist` run `[SOUP_PYTHON, -B, -X, utf8, -I, adapter_runtime.py, identity]` with `CUDA_VISIBLE_DEVICES=-1`. Record `runtime_sha256` and the packages from that result. Keep the data-eligibility blockers unchanged.

## Should-fix (hardening; not blocking the plumbing claim)
- **F6.** Reset verification is circular: `Serving` checks `engine.state() == "base"`, but `state()` returns the label that `reset_base()` just set (`:314-318`, `:152`). Derive it from PEFT instead, by checking that every LoRA layer has `disable_adapters` True. The run-002 fault probe (next base request equal to the earlier base) is real behavioural evidence for that one request.
- **F7.** `host_sample()["gpu"]` hardcodes the stale string "CUDA_VISIBLE_DEVICES empty" while `child_env` sets `-1`.
  - The ACE report's "GPU 12,914 MiB before/after" has only its "before" in an artifact: the lease `desktop_profile.measured.gpu_used_mib=12914`. Nothing retained records "after".
  - OBS and RAM are measured only at admission, and nothing ever writes `yield.flag`.
- **F8.** `runtime_identity().engine_sha256` hashes the whole `adapter_runtime.py`, including parent-side code. Any edit there invalidates every binding. That is acceptable but churny; the hash could be limited to the worker functions or a split worker file.
- **Fixture classification.** The run-002 "ordinary HIVE requests" used `m2_model.Model(stub=True)`, which goes straight to `_local_response`. That path has no `_gated_fetch`, no per-request lease, no approval/weights check and no `MD.loaded`. It proves the body/echo machinery only. **It is not ordinary gated HIVE serving**, and the ACE report wording should say so.

## Integration gaps (the parent owns these; precise minimal changes)
Leave the dispatch gate, the ranker and the production review_gate as they are. There is no second scheduler and no new quota numbers.
1. **`local_profile.check(root, category, sample=None, demand=None)`**
   - `demand = {"device": "cpu"|"gpu", "ram_mib": int, "cpu_threads": int, "gpu_mib": int|None}`.
   - `device == "cpu"`: skip the `gpu_free_mib` dimension. Require `ram_available_mib >= ram_reserve_mib + ram_mib`, and measured idle logical cores `>= cpu_threads`. Move the `GetSystemTimes` CPU sample from `adapter_runtime.host_sample` into `measure()`.
   - Keep the OBS refusal for `local_training`, and extend it to CPU-heavy serving.
   - `device == "gpu"`: keep the existing floor, plus `gpu_mib` when given.
   - `demand=None` behaves exactly as today. Thresholds stay the existing `local_profile.json` values.
2. **`resource_leases.reserve(..., physical_demand=None)`**
   - Validate the demand, pass it to `local_profile.check`, and store `l["physical_demand"]`.
   - In `_live_leases`, `_check` and `reserve`, count `gpu_concurrency` per device: legacy leases with no demand count as `gpu`, and CPU-device leases contend only with CPU-device leases. The same single-slot value applies per device; it is not a new quota.
   - Training and the resident server use `hold_model` occupancy (F1).
   - Without the per-device count, a resident CPU PEFT server holding the only slot blocks every LM Studio `local_inference` lease, and vice versa.
3. **`selection_pipeline.KINDS += {"model_adapter"}`.**
   - `candidate_ref` points to an artifact holding `{base record, adapter record, binding}`, i.e. `adapter_learning.candidate_record`.
   - `_pin_problems`: for `model_adapter`, re-hash the adapter files and the base weights, tokenizer and template against the frozen record (F4 identity).
   - The existing rule `evidence_class == "natural"` for non-fixture activation already keeps the plumbing adapter out of production. Nothing new is needed there.
4. **`checkpoint_manager._check_compatible` / `rollback_compatible`:** for `candidate_kind == "model_adapter"`, also require the policy's binding `base_sha256`, `tokenizer_sha256`, `template_sha256` and `runtime_sha256` (or the base record id) to equal the active or target policy's. A restore is compatible only on the same served base and runtime. Rejected and losing candidates stay in lineage, as they do today.
5. **`configs/model_dispatch.json`:** one local backend for the PEFT base.
   - `file` = the snapshot's `model.safetensors`, `sha256` = `base_sha256` (`f47f7117…874b`), `bytes`, a **fixed** loopback `endpoint` port (`make_server` currently binds port 0, which config cannot pin), `context` within the 2048 plumbing cap, and `approval_path` + `approval_sha256` (a non-default backend needs an active approval).
   - Do **not** store a static `adapter_binding` there: that would make config a second activation source. Store `adapter_slot: <requirement id>`. Then `m2_model.Model._adapter_binding` resolves the binding from `selection_pipeline.active(store)` for that requirement, with base-only (`adapter_id: null`) when nothing is active. That is a one-function change in the author's file.
   - `MD.loaded` returns None for the non-LM-Studio server (the 404 is swallowed), so the `/v1/models` listing stands. **Assumption:** not exercised.
6. **Physical-demand plan.**
   - **CPU now** (measured): training peaked at 4,223 MiB RSS against an estimate of 4,300 (a thin 77 MiB margin, so raise the 1.5× factor or measure on first load), and serving at 3,662 MiB, with 4 below-normal threads. It runs alongside LM Studio, which held 12.9 GB of the GPU.
   - **GPU later:** there was only 3,084 MiB free with LM Studio resident. GPU PEFT therefore needs the existing `model_dispatch.lifecycle` (unload/switch under the canonical GPU lease), not a new scheduler.
   - **Shared-base residency:** one PEFT process per base, holding every registered adapter (`PeftEngine` already loads several). It runs under one until-completion lease with a measured `physical_demand` and switches under the `Serving` lock, with no merged copies.
   - The LM Studio GGUF base and the HF PEFT base are different weights, so they cannot share residency. Sharing would need LM Studio adapter support (absent) or a GGUF-LoRA path, which is out of scope.

## Probes, failures, usage
- Scratch locations:
  - `C:/hive-work/p09-checks/adapter-review-20261206081337/` (P1–P3; result in `probe-result.json`).
  - `…/adapter-review-20261206081323/` (the first attempt).
- Both scratch directories are retained. No temp script files were written: the code ran inline via `-c`, under `adapter_runtime scratch-run`.
- **Retained failure:** the first attempt failed because the second fixture Operation was refused with `active_s remaining 300.0 is below the 600` (the fixture ceiling is 900). The refusal came from the budget, not from slot occupancy, which corroborates F1. It was rerun with 200 s timeouts.
- Canonical writes: only my own disk reservations. `dk-38836fc861a1` (op `p09-adapter-review-probe`) was RELEASED with `error`, from the failed attempt. `dk-1049e28fe14d` (`p09-adapter-review-probe2`) was RELEASED `ok`. Everything else was read through `ReadOnlyStore` and closed explicitly.
- Run-002 holds verified: `rl-fa05a443d6a0` SETTLED ok (113.3 s active, in/out 0), `dk-005f0852dc59` RELEASED ok. Run-001 holds: `rl-55105fe6efc9` SETTLED error, `dk-6e41816709f6` RELEASED error. No live or unknown leases were present.
- Usage: 0 model tokens, no torch env, no GPU, no downloads or spend, no `.pyc` (`-B`, `PYTHONDONTWRITEBYTECODE=1`). The base interpreter was Python 3.11.
- **Uncertain assumptions:**
  - The per-device slot count is my recommendation. If root prefers one global slot, the resident server must instead be time-boxed sessions holding the only slot, which blocks LM Studio while it serves.
  - Whether `MD.loaded` swallows the PEFT 404 was read in code, not run.
  - The Job Object behaviour was not tested here.
