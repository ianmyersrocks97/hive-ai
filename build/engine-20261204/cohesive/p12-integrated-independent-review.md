# P12 final integrated regression independent review

**PASS_SCOPED_EVIDENCE_RECONCILED. No concrete blocker found.** The retained affected-public-scope run reconciles to its freeze, exact 92-file inventory, log, JUnit and current file pins. This is not all tests, hidden/private/native qualification, useful-specialist qualification or full P12 acceptance.

Target proved: cwd and Git root C:/hive-work/cmp, branch build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Dirty overlay preserved. No rerun, collection, source/config/current-draft edit, extra scratch, or runtime/native/model/network action.

The result records exit 0. JUnit contains **1,785 cases = 1,779 passed + 6 skipped**, with zero failures/errors. The log independently reports **1,779 passed, 6 skipped, 8 deselected, 2 warnings in 748.15s**. Thus 1,793 cases existed before deselection. All JUnit cases bind to the frozen 92 files; all 92 are represented. Static test-definition counts are not collected case counts.

| Evidence | Recomputed SHA256 |
|---|---|
| Result | 54c9ac7553a6127474b05ee86cfa4086dc56305257a3e0f52e7d7b57a87fe395 |
| Freeze | d4bbea6124f0157daaf0a14665be10a218e73e4069a72aee88160d852bf509b8 |
| pytest.log | 593fdc28ab7e87df219dd1c57d7db6ccb8e18ddc7e42929f4f1f1c62e738dd47 |
| junit.xml | fd28665926ad7c9f02c156613081460cfcd9160987b07c05a232b2fdcf834741 |
| children.jsonl | 6a19c0953ea4a0e5b962b8c500488e23c4822d06f4abc074662567f07807ddce |

Result/freeze match the supplied hashes; result references the matching freeze/log/JUnit hashes. Freeze's scope hash matches p12-integrated-scope.json; its ordered file list and deselect list match that inventory exactly. All **224 frozen files** still match: 123 source, 92 tests, 2 configs, 6 public build dependencies and pyproject.toml. Current readiness also has 131 matching source pins. Later OBS wrapper/review/readiness metadata is outside this core freeze; no source/config drift is found. The companion JSON lists every file hash and per-file JUnit count.

Six `--deselect` selectors remove eight cases (**1+1+1+3+1+1**):

- `tests/test_adapter_lifecycle.py::test_identity_command_runs_in_the_pinned_env_without_torch_cuda_or_a_model` — 1 case. Launches pinned external training environment for metadata identity; no torch inference, but non-hermetic.
- `tests/test_engine_tools.py::test_registry_pins_script_native_script_and_executable` — 1 case. Reads/hashes installed Blender executable/registry rather than fixture-only.
- `tests/test_maintenance.py::test_an_old_format_experiment_record_never_aborts_the_cycle` — 1 case. Reads hardcoded historical build/c-series/c3-run/experiment-record.json. Preserve historical receipt; a portability repair would vendor identical public bytes/hash, without fixture requalification.
- `tests/test_speech_tools.py::test_real_native_recognizes_calibration_wavs_and_observer_reruns` — 3 cases. Host calibration WAV availability auto-enables native Windows recognizer without explicit live opt-in; native recognition/observer reruns excluded.
- `tests/test_speech_tools.py::test_real_native_rejects_silence_and_a_wav_outside_the_grammar_phrase` — 1 case. Same auto-enabled native Windows recognizer; real silence/out-of-grammar recognition excluded.
- `tests/test_p07_workflows.py::test_staged_app_probe_sample_identity` — 1 case. Optional build/p07 staged_app_probe.py sample dependency; omitted from donor-free automatic public scope.

The three recognition parameters are (0, “show the purple studio”), (1, “pause the scene”), (2, “resume the scene”). Expansion was checked statically from public decorators; no collection, recognizer or calibration-input inspection occurred. The broader MOM donor/provider, legacy Docker/M1/M2/G-series/security-native, private evaluator and opt-in live Qwen suites remain outside the 92-file scope.

All six skips concern unavailable symlink privileges/creation:

- `tests/test_learning_evidence.py::test_cleanup_never_follows_symlinks_or_leaves_the_store`: “symlinks not permitted here”.
- `tests/test_context_sources.py::test_instruction_file_linked_to_a_foreign_file_is_refused_as_unsafe`: “file symlink not permitted here”.
- `tests/test_context_sources.py::test_file_link_inside_the_root_is_allowed_and_dedupes`: “symlink not permitted here”.
- `tests/test_task_surface.py::test_manifest_cannot_escape_or_follow_links`: “symlinks unavailable”.
- `tests/test_speech_tools.py::test_symlinked_input_is_refused`: “symlink creation not permitted”.
- `tests/test_console.py::test_symlink_source_refused`: “symlinks require Windows developer privileges”.

Two warnings are both `PytestWarning: record_property is incompatible with junit_family 'xunit2' (use 'legacy' or 'xunit1')`, from tests/test_campaign_integration_review.py:254 on `test_local_dispatch_total_deadline_is_not_reset_by_response_chunks[body]` and `[headers]`. Both cases passed; the property compatibility warnings remain disclosed. Skips/deselections receive no pass credit.

Canonical readback through finally-closed ReadOnlyStore found **dk-0893935d57c9 RELEASED/ok**, byte-for-byte equal as a decoded record to the result receipt. Recorded owner pid11368/token134410691813614109 and assigned child pid38644/token134410691818271560 are both gone by start-token readback. The child receipt records assignment while suspended before resume. It contains no separate exit event; current identity readback plus the retained exit-0 result support closure of those recorded identities, without a global claim about unrecorded descendants.

Freeze controls and retained post-suite controls are equal: pause=true, maintenance_hold=true, maintenance_scope=null, stop=false. At readback time (1796596561.5014157 Unix), current controls also matched. The ordered 683-entry model lease index matched the freeze exactly (SHA256 44b51dd276a916b5353c3babb8680267192600e147a4f2b581f8a7665f77d497); the result records it unchanged. This proves index identity at those snapshots, not full lease-record invariance or absence of intermediate changes.

Both `observed_growth` values are **null/unknown**. Admission ceilings are not measured footprint, reclaimed space or zero growth. pytest 748.15s, JUnit 747.973s and wrapper 749.626618s use different boundaries and are not added.

The queued foreground OBS job sj-106ff9f84c6e is untouched and outside this review. Later authorized changes to controls/leases do not contradict the historical post-suite snapshot. No OBS wait or outcome claim is needed.

Only this Markdown and [the JSON review](/C:/hive-work/cmp/build/engine-20261204/cohesive/p12-integrated-independent-review.json) are written. Exact live root hold dk-bb2e4055a3ec, pid21792/token134410452943140077 is freshly verified through finally-closed ReadOnlyStore before each write. Tester .95 / Sonnet .840 are heuristic routing scores; reused authorized Sol high, no extra API spend, native usage unknown, no subagents.

