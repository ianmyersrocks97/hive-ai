# P12 bounded consolidation diagnosis

Status: **one safe source consolidation evidenced; not implemented**. Read-only diagnosis on `C:/hive-work/cmp`, `build/prototype` at `561aa33f0887cd6b1d135939e04327a4ba83fd87`, preserving accepted dirty P08/P09 work. The active supervised CPU fixture's source and requirement freeze takes precedence over implementation.

The smallest useful change is to remove `ReadOnlyStore.read_artifact`'s duplicate validation body and bind it to the already-existing `Store.read_artifact`. This gives writable runtime/recovery consumers and read-only outcome/adapter consumers one artifact-validation implementation. It does not require another module, environment, daemon, wrapper body or API.

## Exact duplicate and patch boundary

- Canonical: `src/hive/storage.py:97-106`, `Store.read_artifact`, 10 physical lines / 523 bytes.
- Duplicate: `src/hive/executable_skills.py:83-92`, `ReadOnlyStore.read_artifact`, 10 physical lines / 517 bytes.
- Drop the canonical method's local `import re` only for comparison: the remaining AST bodies are structurally identical, SHA256 `bd3648c91e6b06c9dac348629e02a2c677aa0e902f5c0b9e3c3b15c9edfc844f`. No invocation of either method was used to establish this.
- Proposed edit is **only** replacement of the duplicate definition at lines 83-92 with this class-level binding:

```python
    read_artifact = Store.read_artifact
```

`Store` is already imported at executable_skills.py:25. Python's function descriptor binds the existing method to the ReadOnlyStore instance, which already provides the only required fields (`root`, `artifacts`). This removes a body rather than wrapping two bodies. All existing callers of the read-only class migrate through method lookup. Do not use Store inheritance: it would expose write/queue APIs. Do not change storage.py, schemas, serialization, callers, imports, requirements, config, histories or canonical records for this change.

## Consumers and reachability

The companion JSON records **all 268 static attribute-call sites in 43 unique src/hive files**, with exact function/line/receiver/expression, plus every ReadOnlyStore construction site. These are exhaustive for that symbol query and source boundary, not proof of dynamic receiver type or of external callers. Unknown execution frequency remains unknown.

The affected read-only artifact call sites and the delegated shared helpers reached by adapter resolution are:

| Source | Function |
| --- | --- |
| `src/hive/executable_skills.py:155` | `_visual_accepted` |
| `src/hive/executable_skills.py:165` | `_required_contract` |
| `src/hive/executable_skills.py:200` | `grounded_episode` |
| `src/hive/executable_skills.py:230` | `grounded_failure` |
| `src/hive/executable_skills.py:492` | `get_skill` |
| `src/hive/skill_specialist.py:123` | `decline_condition` |
| `src/hive/skill_specialist.py:431` | `load_ranker` |
| `src/hive/m2_model.py:550` | `Model._adapter_binding` |
| `src/hive/m2_model.py:565` | `Model._adapter_binding` |
| `src/hive/m2_model.py:607` | `Model._evaluation_binding` |
| `src/hive/selection_pipeline.py:55` | `_readable` |
| `src/hive/selection_pipeline.py:85` | `_pin_problems` |
| `src/hive/lineage.py:105` | `get` |
| `src/hive/lineage.py:68` | `metadata_of` |
| `src/hive/checkpoint_manager.py:19` | `Checkpoints._load` |

Two real runtime entry paths make this more than dead legacy cleanup:

1. `cli.py:49-50,326-327 -> selection_pipeline.cli:576 -> outcome_learning.collect:752/readiness_snapshot:797 -> executable_skills.grounded_episode/grounded_failure/get_skill(readonly=True)`, plus `skill_specialist.export_dataset/status/load_ranker(readonly=True)`. This preserves P08's source-receipt grounding and readiness labels. The direct ReadOnlyStore in readiness_snapshot only reads keys; its nested grounding/ranker calls consume the reader.
2. `m2_model.Model.body:507-514 -> _adapter_binding:523 -> ReadOnlyStore:548 -> read_artifact:550,565 -> selection_pipeline.active -> Checkpoints._load:19`. This is the ordinary adapter-slot request binding path, with no native-control or UI dependency. Candidate evaluation additionally reaches `_evaluation_binding:580-607 -> SP.frozen/_readable/_pin_problems -> lineage.get/metadata_of`. Its constructor also verifies evaluation binding at m2_model.py:475. Unbound ordinary requests return without opening a slot; hosted adapter bindings refuse. No claim is made that an approved slot is currently active or that native serving was observed here.

Read-only class construction is also present in adapter_learning's resource qualification (get-only), outcome_learning._Ctx (its own independently diagnostic artifact parser), and specialist fixture/dataset readers (some get/SQL-only). These are **not all artifact-reader consumers**; the JSON distinguishes them.

Existing writable consumers already use Store.read_artifact. They include source_workflow, work_orders, body_jobs, supervisor, side_tasks, memory_store, compositions and checkpoint/lineage/selection paths. Historical orchestrator/integration/adaptive/discovery/video/code workflows also appear in the inventory. Their presence and supported documented entrypoints do not prove recent use; none is declared dead or deleted. Older integration and COOP maps are historical evidence, not grounds to retire those algorithms.

## Behavior and edge cases to preserve

Both readers full-match a string against `artifacts/[0-9a-f]{64}\\.json`; reject non-string, traversal, absolute and uppercase-digest references; reject a final file symlink or symlinked artifacts directory; read bytes; compare SHA256 to filename stem; then call json.loads. Invalid reference, symlink and digest failures keep exact ValueError messages. Missing/unreadable files retain OS exceptions. Correctly hashed invalid JSON retains JSONDecodeError; correctly hashed invalid UTF-8 retains decoding failure. The methods accept JSON scalar/list values; individual consumers perform object/schema checks. json.loads' default non-finite behavior is unchanged; the writer's separate _json(allow_nan=False) contract is untouched.

The actual differences are import placement (local re vs module re), whitespace/quotes and formatting. Direct binding changes function identity, tracebacks and which module's globals/monkeypatches are consulted. No general behavior improvement is claimed. Existing parent-directory link/race handling is preserved rather than silently expanded.

Preserve ReadOnlyStore's unique connection behavior: existing database check, sqlite mode=ro, immutable=1 only without WAL/SHM, query_only=ON, timeout=30, read-through of live WAL, no writable Store initialization, and explicit close. Retain its artifact_ref, get and keys APIs and absence of put_artifact/set.

Two nearby implementations are **excluded**: outcome_learning._Ctx.artifact intentionally emits independent evidence diagnostics and required-object checks; selection_pipeline.open_readonly has different connection and authority semantics. Consolidating either would require a separate contract analysis. Rankers, recipes, lineage groups, candidate selection, model algorithms and recovery are distinct responsibilities and remain intact.

## Same-capability scoped before footprint

Capability scope is content-addressed JSON artifact validation for the same current read-only and writable consumers.

| Baseline measure | Observed value |
| --- | --- |
| Implementation owners, deduplicated | 2 files; 103,450 bytes |
| Owner identities | storage.py SHA256 `011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92`; executable_skills.py `fbe771ba5b1c21b99216159babe305ff77a9a710cb11859632a8ff72616647bf` |
| Owners + every static src/hive callsite file, deduplicated | 43 unique files; 1,766,872 bytes |
| Unique validation bodies | 2 before; proposed 1; still 2 now |
| Validation dependencies | Python stdlib hashlib, json, pathlib, re, identified by the unchanged CPython installation |
| Interpreter | CPython 3.11.9 (tags/v3.11.9:de54cf5, Apr  2 2024, 10:12:12) [MSC v.1938 64 bit (AMD64)]; `C:\Users\ianmy\AppData\Local\Programs\Python\Python311\python.exe` |
| Third-party runtime dependencies declared by project | none (`pyproject.toml` SHA256 `8805c915170a8b1f0e71fc889c6cdc19aa999fa0892efd4465479c6e58e5602a`) |
| Existing build/test dependencies | setuptools>=68; pytest>=8; jsonschema>=4.26,<5 |
| Extra processes/environments/startup services for this responsibility | none; in-process methods, existing SQLite store |
| Installed equivalent-capability bytes, transitive native/model payloads | unmeasured/unknown; not removed by this proposal |
| Actually reclaimed bytes | 0 |

The JSON contains unique path/size/SHA256 identities for all 43 files and top-level dependency imports of both owners. The 1,766,872-byte union is a scoped source inventory, **not removable bytes or a transitive installed package closure**. Both owner files remain required after migration. No dependency, process or environment removal is evidenced, and no latency/memory saving is claimed. Models/native executables are not counted as reclaimed or made optional. The before baseline can be recomputed for the identical path union after implementation, keeping removed paths explicit.

## Necessary check and concrete continuation

**Root must first finish/settle the current fixture, lift the source freeze, and admit any test-output/scratch path.** This diagnosis does not grant that admission. Once that boundary is clear, give one implementation worker ownership only of executable_skills.py's read_artifact definition and one public targeted test in a separately owned test file. Apply the class binding above, then assert `ReadOnlyStore.read_artifact is Store.read_artifact`.

Add a public, isolated parameterized artifact-read check through both interfaces: object/list/scalar, non-string/traversal/absolute/uppercase refs, absent file, tamper, digest-correct invalid JSON/UTF-8, file/directory symlinks when supported. Compare values, exception classes/messages, and filesystem snapshots. Exercise both closed-store immutable and live-WAL read-only construction, no write methods, no new schema/artifacts. Symlink support unavailable on Windows must remain a recorded skip. This checks a real security/evidence boundary rather than only restating the alias.

The first runnable post-patch check needs no scratch files or model call:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='C:/hive-work/cmp/src'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -X utf8 -c "from hive.executable_skills import ReadOnlyStore; from hive.storage import Store; assert ReadOnlyStore.read_artifact is Store.read_artifact; assert not hasattr(ReadOnlyStore, 'put_artifact'); assert not hasattr(ReadOnlyStore, 'set'); print('shared artifact reader bound; read-only API retained')"
```

Then run these existing public checks, using a **new independently admitted empty basetemp** (placeholder intentionally not executable as-is):

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='C:/hive-work/cmp/src'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -X utf8 -m pytest -q -p no:cacheprovider --basetemp <separately-admitted-empty-path> tests/unit/test_storage.py::test_artifacts_and_checkpoints tests/test_outcome_learning.py tests/test_adapter_selection.py::test_shared_checkpoint_controls_the_next_request_and_restores_the_real_predecessor tests/test_adapter_selection.py::test_slot_rejects_incompatible_runtime_foreign_checkpoint_and_fixture_scope
```

These selected adapter tests use tiny physical fixture bytes and stub clients, not a real model load. Do not execute the whole native adapter suite for this change. Verify tampered frozen pins and retained predecessor restoration with public fixtures if the targeted checks expose any changed behavior. Re-hash source/requirements and inspect the one-file diff before acceptance. The P12 root still owns exact-final-candidate broad regression, clean staging without hidden donors, ordinary useful work and representative mixed workload; this tiny consolidation alone cannot close P12.

## Integrity, authority and limitations

The first shell command printed cwd, Git root, branch and required HEAD. Source identity covers all 250 files present under src/hive plus pyproject.toml; initial and prewrite manifest SHA256 are `c8ce19967dd70c7c2c000cfaa9589070b7360c7baf2c2aa00167902e0303a04d`. Public gated requirements SHA256 `df861edad61aba1dc24e97e9368dab6d2564dece8ff6f896f96713f176eb2b26` remains unchanged. Three private requirement paths were excluded from hashing/inspection; no writes touched them, and root retains their custody.

Before report writes, verify the canonical disk record `resources/disk/dk-bb2e4055a3ec` through executable_skills.ReadOnlyStore and the process creation token through storage._start_token. Expected RESERVED, fixture=false, owner pid21792/token134410452943140077 and a demand covering this output directory. Explicitly close ReadOnlyStore. The report writer fails closed on any mismatch; source/public-requirement hashes are checked before and after the report write.

Only this Markdown and the companion JSON are writable here. No source/config/test/requirement edits, scratch fixture, canonical mutation, native test, model/GPU call, download, app control, nested worker or held source evaluator/reserved TV/P08 private input inspection was performed. The read-only hold lookup is not native adapter execution. Actual native usage, deployed slot configuration, runtime throughput and installed footprint remain unknown. No implementation, P12 completion, runtime success or reclaimed-byte claim is made.

