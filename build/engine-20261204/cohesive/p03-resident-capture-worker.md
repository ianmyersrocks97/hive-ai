# P03 resident capture worker receipt (4 Dec 2026)

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` plus the authorized dirty P02/P03 tree.
Scope: `resource_leases._harness_snapshot` (+ two small helpers in the same file), the read-only `capture` extension of `scripts/lmstudio_lifecycle.mjs`,
`tests/test_harness_resident_capture.py`, this note. No model call, load, unload, server/daemon change, native OpenCode, canonical task or control.
No inference qualification claim.

## Cause
Installed LM Studio reports the resident as a LOGICAL bundle: `lms ps --json` -> `path`/`modelKey`/`identifier`/`indexedModelIdentifier` = `openai/gpt-oss-20b`,
`selectedVariant` `openai/gpt-oss-20b@mxfp4`, `sizeBytes` 12109664217. The registered physical GGUF
`D:/LMStudio/models/lmstudio-community/gpt-oss-20b-GGUF/gpt-oss-20b-MXFP4.gguf` is 12109565632 bytes (pinned sha256 `65d06d31...53ab`), and
`D:/LMStudio/models/openai/` does not exist. `_harness_snapshot` reused `_resident_snapshot`, whose raw-GGUF path/size equality can never hold for a bundle.
Supported interfaces searched: `lms ps/ls --json`, SDK 2.1.0 `getModelInfo`, `listLoaded`, `listDownloadedModels`, `listDownloadedModelVariants`: none maps a bundle to a physical file.
The size difference (98585 bytes) is recorded, never reconciled.

## Change
`_harness_snapshot(model_id, fixture, *, sdk_root, capture_dir)` now:
- requires a registered local model, an EXISTING `capture_dir` (admitted directory; previously `None` fell back to system temp), the pinned SDK bridge;
- reads `lms ps --json` before AND after the capture and requires exactly one resident row = `model_id` (identifier+modelKey), `type llm`, `gguf`, `idle`, `queued 0`, integer
  context/parallel/size, engine config file disabled; the two reads must agree on identity/context/parallel/size/path/variant;
- logical bundle: `path == indexedModelIdentifier == model_id` and `selectedVariant` starts `model_id@`; never compared to the registered GGUF;
  `identity_proof.physical_binding.status = "unverified"` with registered/reported byte counts and the pinned sha256 as data only;
- physical GGUF path (raw models): the previous strict registered-file + size equality is kept (`path-and-size-matched`);
- runs the bridge `capture` with new opt-in `include_info:true` (reply adds `info` = `getModelInfo()` minus `lastUsedTime`, incl. immutable `instanceReference`, and `loaded` = exact
  `llm.listLoaded()`); `loaded` must be exactly the one model, `info` must equal the ps row, `config` must be a complete dict with context/parallel equal to ps, no
  `engineConfigFileContents`, `engineCwd` or enabled `llamaCppArgumentsOverride`; the complete load config is returned unchanged;
- child temp: its own `TEMP/TMP/TMPDIR` and cwd are a `TemporaryDirectory` inside `capture_dir`; `subprocess.run(timeout=15)` kills it on timeout; the folder is removed after it exits;
- returns `modelKey, context_length, parallel, status, config, config_sha256` (same hash rule as before) plus `identity` (incl. `instanceReference`), `identity_sha256`,
  `identity_proof` with `scope`: "LM Studio API logical identity + full load config of the single resident instance ... NOT a GPU byte attestation and, for a logical bundle,
  NOT a physical-file binding".
Untouched: `_resident_snapshot` and the raw-GGUF trial, reserve/settle/accounting/lifecycle. The bridge `capture` without `include_info` returns the same `{config}` as before.
`reserve_harness` still stores only `resident_config_sha256`: the PARENT may also persist `snap["identity_sha256"]` (changes if LM Studio reloads the model) and compare it at settle/reconcile.
A fixture store still must inject the seam.

## Receipts
Source sha256 (after the last edit):
- `src/hive/resource_leases.py` `9463c98b876eea7f5b581450ad417218a7f5a0ff370de2a243b6c677ca1b281d`
- `scripts/lmstudio_lifecycle.mjs` `eca91e3f3d833e8751cdd8358e8b4954bb7bf03b6d4d009cf0fbefe82da817d0`
- `tests/test_harness_resident_capture.py` `6a60ae2caaa58c854c8bf09271e35a6b0590888835341ce6770eeb9de82fcf21`

Disk: every run reserved through `disk_admission` on canonical `C:/hive-work/demo/c5d` (32 MiB temp dir + 4 MiB store, `harness_adapter.disk_demands`), owned by the driver
until the child/pytest exited, released `RELEASED ok` (real capture `dk-ef048d30afb3`). pytest ran with `--basetemp` and `TEMP/TMP` inside that admitted dir. Driver scripts are in the session scratchpad, not the repo.

Tests: `tests/test_harness_resident_capture.py` 47 passed (fixtures only: ps rows/SDK reply faked; the bridge opt-in test runs node with a fake client). Also run with it earlier: `test_harness_proxy.py` passed;
`test_resident_trial.py` 26 passed, 2 FAILED and not caused by this change (they never reach `_harness_snapshot`; `m2_model.py` is unmodified):
`test_two_named_residents_share_but_every_other_heavy_work_stays_exclusive` (reserve answers "coding_harness leases are made only by reserve_harness" where the test expects "another lease is live" -> parent's category guard)
and `test_gateway_transport_timeout_preserves_uncertain_trial_occupancy` (`AttributeError: 'TimedOut' object has no attribute 'pol'`, m2_model.py:875). Parent owns both.

ONE native read-only capture (no model call/load; `lms ps` + SDK 2.1.0 via `C:/hive-tools`), model `openai/gpt-oss-20b`:
- contextLength 32768, parallel 4, status idle, queued 0, `instanceReference` `MMeDKMrj6o8UkqJyIyh4WuW8`, `loaded` exactly `[{openai/gpt-oss-20b}]`
- `physical_binding.status` `unverified` (registered 12109565632 B vs bundle 12109664217 B)
- `identity_sha256` `e39372b75535d0ac435e1ba29832e6fd6cd6bf5a380f0863256d4fe702751cda`
- `config_sha256` `8305818b6efb1c8435a9f03730e42e5182315aa7e6f29b7635dec51534f759db` (config: flashAttention, gpu ratio 1, keepModelInMemory, numExperts 4, physicalBatchSize 512, evalBatchSize 2048,
  useUnifiedKvCache, tryMmap, no override, no engine file; unchanged by the capture)
- temp leftover after return: none; full JSON (with promptTemplate) sha256 `aff64f2115934be3bfff136b7ed94fcc9957175e1b1bd6c7c8eae84819963958` at
  `C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/8b91b366-866d-42fa-b8fa-910e978a5e32/scratchpad/real-capture.json` (scratch, copy it if it is to be kept).
The capture ran just before one small edit (the `engineConfigFileEnabled` refusal moved earlier into the ps-row check); that flag is false in the capture, so its outcome is unaffected.
This captures API logical identity/config only; it is not evidence of what bytes are on the GPU and not a measurement of inference quality.
