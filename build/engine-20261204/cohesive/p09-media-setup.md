# P09 lane D media evaluator — public setup (frozen before any p09 candidate outcome)

Independent evaluator for the staged seekable-media comparison. Same-source mechanism retention only: one clip/recipe family, no independent dataset holdout, no phone, speed, streaming or large-file claim. Controlled fixture; no activation or promotion authority.

## What changed from P08 v4 (and what did not)

All P08 v4 source, cases, requirements, original candidate stages/bindings and every earlier outcome are retained unchanged and referenced by hash; nothing under `src/hive` or P08 artifacts was modified.

1. **Non-finite snapshot serialization.** Blob's original oversized-input check (P08-CAP-01) correctly showed the size refusal, then the evaluator's own `browser.evaluate(snapshot)` returned `video.duration`, which is `NaN` while no media is loaded. The installed runner refuses non-finite evaluate results (`INVALID_ARGUMENT`), so the check ended as infrastructure, not as an assertion. p09 reports duration as an explicit state: `duration_state` is `finite`, `nonfinite:NaN`, `nonfinite:+Infinity` or `nonfinite:-Infinity`, and `duration` is `null` unless finite. A non-finite state is recorded as unknown media bounds. The exporter never accepts it as bounds: every snapshot inside a passing journey must be `finite` with a duration inside 5.9–6.1 s, and the cap observation must carry a self-consistent state.
2. **Capture producer binding.** The runner's own failure capture is bound by `attempt.failure.screenshot` with producer kind `attempt`, not by an `app.screenshot` step. v4 treated that as unbound and aborted packaging for the whole run, which erased the completed Range-journey receipts beside one failed case. p09 binds every screenshot: step producers must be passed `app.screenshot` steps (the only kind counted for a passing case); attempt producers are accepted only on a non-passed attempt for exactly the id named by `attempt.failure.screenshot`, and are recorded as `failure_capture`. Every refusal carries a coded reason.
3. **Per-case outcomes and receipt export.** `finalize_p09.py` records each assigned case outcome before the whole-result decision. `export_public_p09.py` emits the existing structured receipt fields (candidate, case_id, output_sha256/output_ref, evaluator_sha256, evaluator_manifest_sha256, verdict, status, whole_result scope, run receipt hash), omits `comparison` (the existing pipeline accepts an absent comparison; the parent binds a NEW comparison to this descriptor), and lists retained P08 attempts by reference only.

Unchanged: every case ID, `cases.json` and `requirements.json` bytes, all thresholds, pixel grids, seek orders, the 8 MiB cap fixture, and every assertion line in the viewer test (only the snapshot function differs).

## Use

Descriptor: `p09-evaluator-public-v1.json` (pipeline evaluator.path; its file SHA-256 is evaluator.sha256; identity and version are inside; `frozen_dependencies` verbatim as evaluator.dependencies; the pipeline derives manifest_sha256). Mapping: `p09-media-export-map.json` (schema p09-media-export-map-v1). Attempts: `p09-evaluator-attempts-v1` documents. Receipts: `p09-evaluator-public-receipts/<export-id>/`.

Per candidate, from `C:/hive-work/cmp` with explicit Python311 `-B -X utf8`, `PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP/TMPDIR/npm cache/E2E cache under `C:/hive-work/p09-media-apps` or the private `.e2e/cache`: `prepare_p09.py`, then `npx --no-install e2e run --config e2e_p09.config.mts --no-cache --workers 1 --retries 0` from `p09-evaluator-private`, then `finalize_p09.py`, then one `export_public_p09.py` over all attempts. Native work runs only under a live canonical disk reservation (recorded in `p09-native-admission.json`); hosts serve only the bound candidate stages on their bound loopback ports.

Private cases, oracles, observations and traces stay evaluator-owned. Native tokens, cache and subscription usage and peak memory remain unknown.
