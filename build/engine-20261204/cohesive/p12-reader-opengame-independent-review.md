# Independent P12 reader / OpenGame review

Target: C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Native root C:/hive-work/opengame-native-04d426f at official 04d426f094d2a77374c3f3307514343dc63d6c9b. Dirty P08/P09/P12 work preserved. Read-only review except these two owned reports. No nested workers or extra model spend.

## A: PASS scoped consolidation; qualify the evidence count

The actual diff replaces only the duplicate ReadOnlyStore.read_artifact body with Store.read_artifact. The original and canonical validation ASTs agree after excluding the canonical local re import. Independent alias identity, object-only base class, absence of write APIs and canonical query_only=1 checks pass. Construction, read-only SQLite/WAL/immutable behavior and explicit close are unchanged. No validation was lost; expected globals/traceback/function identity changes and existing symlink/race limitations remain.

Before source: 85,900 B, fbe771ba5b1c21b99216159babe305ff77a9a710cb11859632a8ff72616647bf.
After source: 85,423 B, 445152b146c0267da4c12f2bb8e45da479273de7b6393764ef64ad0b8dddd381.
storage.py: 17,550 B, 011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92.

Independent AST inventory: 268 read_artifact attribute calls in 43 unique src/hive files. Recomputed diagnosis path union: 1,766,872 B before -> 1,766,395 B now; only executable_skills.py differs. Owner union: 103,450 -> 102,973 B. This is 477 B of source removed, zero installed reclamation, with an 85,900 B backup retained. No installed transitive footprint, startup, memory or latency gain was measured.

Actual paths traced: CLI selection/outcome readiness -> ES readonly grounding and specialist ranker; ordinary Model.body -> adapter binding -> ReadOnlyStore base/adapter reads -> selection/checkpoints; evaluation binding -> frozen pins/lineage. Static callsites do not prove frequency or receiver type. get-only readers and the separate diagnostic outcome parser are not conflated with the shared artifact reader.

Retained author tests: before and after each 28 boundary PASS / 2 Windows symlink privilege SKIP; affected pytest log 33 PASS. I inspected the test implementation and reports but did not rerun them: no independent scratch/test write was admitted.

Qualification A-01: refs_checked=20 is an evidence-entry count. The retained readback has 18 ok entries and 2 protected logs deliberately unopened; 16 artifact-reference occurrences represent 14 unique artifacts. I independently read all 14 unique artifacts through explicitly closed ReadOnlyStore: 14 PASS, 0 failures. Do not describe this as 20 unique canonical artifacts verified or as verification of protected logs. The retained readiness still has 2 labels, 1 group and no qualified checkpoint.

## B: PASS frozen native acceptance only

Authentic package.json, lock v3, MCP entry and current relevant source/lock bindings match official pinned Git blobs: 276 checks pass (273 literal local closure files plus 3 package/runtime locks). Retained npm ci --ignore-scripts exits 0: 1,406 packages, npm message 33 s, supervised run 39.3 s. Nine relevant installed dependency versions match the lock, including MCP server 2.4.0/core 2.0.0, zod 4.6.7, hyperframes 0.9.7 and gsap 3.15.0. installed() prerequisite files are present. All packages were not independently rehashed; no dependency omission was identified for this observed path. Sparse sources and ignored install scripts do not qualify optional browser/media/managed-runtime features.

Retained build attempts 1-9 fail and attempt 10 passes in 42.9 s. Exact native entry: node --experimental-strip-types mcp.ts, stdio JSON-RPC; server opendesign/OpenDesign 0.0.1, protocol 2025-11-25, kernel v2, 15 advertised tools.

Project d0b4b198-f152-40bd-8e04-35a233ce1b39 is a native draft scaffold plus p09-acceptance.txt (79 B), not a finished game. Independent reconciliation checks exact project key set and all 28 values, complete native inventory, exact written text, fresh MCP and preview PID AND token, current three-file disk manifest and retained HTTP 200/hash evidence. All pass. The retained wholecheck's get(k) and nested all_pass limitations are covered by these independent comparisons.

Current disk and retained native/HTTP agreement:
- game.json: 846 B; b515a40de0bd65b9a6a3179ab8a5d90f630cd225256dc8f7a869d1528408308f
- index.html: 437 B; 43c5e306046414e7fe188baeb2845bd39dcab746ecbb150da44f4d065285081b
- p09-acceptance.txt: 79 B; 8525e2743efb1b7eafef8336b29a127e33db48bf1cd24c3269579fec7775461a

MCP create/write/reopen PIDs: 24120/36824/39860; preview PIDs: 37636/12620/32536. Retained token-supervised stops leave empty child sets. Fresh token queries return no token for all six PIDs, and fresh process/port probes at 2026-12-06T18:38:29.2281049Z find zero owned-root processes and zero listeners on 48731. No process was stopped or restarted during this review.

Four own disk holds are canonically RELEASED/ok: dk-6747b7feb271, dk-45c176051bc0, dk-45c9f072e682, dk-c21a94db919f. Canonical growth remains unknown/null, not zero. Tool timings are nested inside native sessions (~4.2 s each); do not add them to session totals. Retain the reported shared CPU tool-governor/PEFT gap.

No browser/rendering/interaction/playtest or visual proof, finished-game proof, generation, export, publication or independent live restart is established. These limits do not block the frozen source/dependency/discovery/native-edit/reopen acceptance.

## Integrity and verdict boundary

No blocker found for either scoped result. Neither full P09 nor full P12 completion is approved.

All 570 reviewed source/public/evidence files matched the captured per-file bytes/SHA256 at prewrite and at final post-report verification. The JSON includes the full manifest, exact relevant Git/lock bindings, retained test source identities, independent canonical reads and process/resource observations. No private evaluator/TV/brain, P10 outputs, Store mutation, test/temp write, build, serve, download, cleanup or model call was performed. Root hold dk-bb2e4055a3ec was checked RESERVED with pid21792/token134410452943140077 and matching fresh _start_token immediately before report writes; ReadOnlyStore was explicitly closed.

## Reviewed report SHA256

- p12-consolidation-diagnosis.json: fc3d9519793e87c7cf77071dabf45a55f8acc54faa1f5e3f680fb9140f38663f
- p12-consolidation-diagnosis.md: e56fb8a22b8343ad7f76d7c3e2a1bbd86a197a340de5fa22573ea4cba0436916
- p12-artifact-reader-integration.json: c0871befe0165ea120e205f5e7637b63b1deac1fd5e51c0cbef4eddaa85a7ec0
- p12-artifact-reader-canonical-readback.json: c3167af38dc6072178aafcbc7d722b0f46efd608f7a1a346d16c8cefd491132a
- p09-opengame-native-acceptance-report.md: 933b1707501d6f5e42eb5643bd55e17d79f227b94d11339b4e761a83e4fe0fec
- p09-opengame-acceptance-result.json: 14d9f6f386699294afa3d371cc89b9c3d1128f308eef88c3d1b997e648339de4
- p09-opengame-native-acceptance-freeze.json: aa64f2ca8492480f8a398dfbc26e30f33462844dc5ffdaa200d58c8d48f79cf4

Boundary before test report: de77a0d83b2ac3219e5258a7f3a84ee5239c8bf7fa783ba57f60840222e7fcd7.
Boundary after test report: 77aa7fe40c67f4767334bf143c7438b9d9befd6b0d01c32068961c3cf11078ab.
