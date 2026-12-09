# P07 descriptors worker report

Worker: Sonnet implementation sub-agent. Requested claudeAgent/claude-sonnet-5-5 high; actual runtime model id claude-sonnet-5-5. Usage (tokens/cache/subscription) unknown. No new API spend, no nested delegates. Ruflo hooks done by coordinator (keyword fallback tester; heuristic Sonnet 45% complexity .76).

## Proof of target
First shell command set cwd explicitly: Get-Location `C:\hive-work\cmp`; git root `C:/hive-work/cmp`; branch `build/prototype`; HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Dirty P06 aggregate (a9a1bd7b…) never reset or touched. Admission `dk-e0c585c87318` / `p07-coordinator-admission.json`: owner pid 27980 live, `_start_token(27980)` = 134409873934074911 = file token, verified before writing. Parent D:/ unchanged; no rebind.

## Owned files written (only these)
- `src/hive/tool_descriptors.py` sha256 `aa90676eca8af44237754cd966d53d6647a572524fcadaf952da9ff8156ea2ba`
- `tests/test_tool_descriptors.py` sha256 `096889e622d35b857f5038a8caa8f2706b5864cd3bc4aadb3ccf24298234fac3`
- `build/engine-20261204/cohesive/p07-descriptors-worker.md` (this file)
No scratch directory was created; no deletions; no other source/test/config touched.

## Check
`python -X utf8 -B build/engine-20261204/cohesive/p07-check.py descriptors --mib 24 -- tests/test_tool_descriptors.py` → 12 passed, exit 0, same_source true, measured 5046 bytes, disk rid dk-d35f87cac17e RELEASED. Receipt `cohesive/p07-descriptors-8ac8cdca.json` (+ .xml). Nothing else was run: no other tests, runtime, model, device, app, canonical Store or network.

## Interface (matches shared contract)
- `snapshot(registry, builtin_specs)` → `{"schema":"hive-tool-descriptors-v1","revision","tools":{id: descriptor}}`. `registry` is work_orders-style `{"capabilities","pins",...}` (None = empty); `builtin_specs` is the merged `{**CAPABILITIES, **BUILTINS}` dict. Registry ids may not shadow built-ins (ValueError). `revision` = sha256 over canonical per-tool `descriptor_sha256`.
- Descriptor: `id, source(builtin|registry), spec` (canonical copy of the actual spec), `file, expectations, actions` (name → argv|null), `verify, timeout_s` (default 60 as work_orders), `repeat_safe, can_revise, persistent_body` (registry only; default `not repeat_safe`, as work_orders line 488), `source_pins` (pins for paths in this tool's argv/verify, plus pins no tool claims, e.g. the registry file), `parameters`, `semantics_sha256`, `descriptor_sha256`. Hashing uses the same canonical JSON as work_orders `_json/_sha`.
- `parameters` = `{"status":"unavailable","contract":"legacy-packet-v1","schema":null,...}`: explicit, no invented MCP schema, no negotiation.
- `project(snapshot, authorized_ids, wanted_ids)` → `{schema:"hive-tool-projection-v1", snapshot_revision, tool_ids, descriptors, expandable_ids, projection_sha256}`. Unauthorized wanted → ValueError; wanted removed from snapshot → DescriptorStale.
- `expand(snapshot, projection, requested_ids, authorized_ids)`: validates snapshot and projection hashes; projection revision ≠ snapshot revision → DescriptorStale; every prior descriptor re-asserted current (DescriptorStale); prior tools no longer authorized → ValueError; requested unauthorized or not in the projection's `expandable_ids` → ValueError; returns a fresh projection of prior ∪ requested.
- `assert_current(selected_descriptor, current_snapshot)`: forged/self-hash failure → ValueError; removed or changed → DescriptorStale; returns None when identical.
- `DescriptorStale(ValueError)`. Extras: `canonical()`, `sha256()`.
- Pure: no Store/file/launch/network/clock; inputs deep-copied via canonical JSON, never mutated (test-asserted); output deterministic.

## Notes / limits for Opus (interface choices, none blocking)
1. A projection is bound to one snapshot revision: ANY registry/built-in change (even an unrelated tool) makes `expand` on an old projection raise DescriptorStale. Recovery is re-`project` against the fresh snapshot; unchanged selected descriptors stay byte-identical so `assert_current` still passes for them. If per-tool-only staleness is wanted instead, relax the revision check in `expand` — say so and the coordinator can re-own this file.
2. `expand` refuses ids outside the projection's `expandable_ids` even if now authorized; pass the same authorized set used at `project`, or re-project.
3. Pins: `_registry()` pins are global; descriptors attach only pins whose path appears in that tool's argv/verify plus unclaimed pins. Unpinned argv entries (plain strings) carry no pin. The helper does not re-hash files; Opus must still call `work_orders._pins` at dispatch.
4. Authorization is never decided here; Opus must reload the authorized registry and built-ins fresh at dispatch and call `assert_current` inside the decision/dispatch transaction and immediately before native launch.
5. Frozen/historical registries snapshot fine, but a snapshot of a frozen registry is historical identity, not current — compare with a snapshot of the freshly reloaded one.

## Release
Source ownership of `src/hive/tool_descriptors.py` and `tests/test_tool_descriptors.py` RELEASED to coordinator; I will not touch them again. Report file also released.
