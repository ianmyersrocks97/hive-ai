# P09 laneD — OpenGame native boundary (6 Dec 2026)

Machine-readable twin: `p09-opengame-native-result.json`. Frozen acceptance: `p09-opengame-native-acceptance-freeze.json`. Logs and transcripts: `p09-opengame-logs/`.

**Result: partial advance. Do not call this an OpenGame project result.**

| Claim | Status |
|---|---|
| A. Exact pinned source (04d426f0, official GitHub, owned root) | PASS (sparse, 315 files, HEAD verified) |
| B. Dependency closure from the authentic lockfile | NOT SUPPORTED OFFLINE: `npm ci --ignore-scripts --offline` → ENOTCACHED `zustand-5.0.11` (4.3 s); shared cache has 239/1,553 lock packages, not server@2.4.0 |
| C. Native tool initialization/discovery | PASS on the legacy path with no deps installed: `opendesign` 0.0.1, protocol 2025-11-25, 15 tools |
| D. One editable project operation | BLOCKED: preview service will not start without `studio/build/index.html` (needs `npm run build:studio` = full dev+prod closure) |
| E. Fresh-process reopen | NOT REACHED |

## What the evidence says
- The donor's `ERR_MODULE_NOT_FOUND` was an **incomplete working tree**, not TS build resolution: `shared/inline-video-result.js` and `package-lock.json` are in the pinned tree and in the donor object store (blobs identical upstream).
- `mcp.ts` has no static bare-package import. `@modelcontextprotocol/server` is loaded only dynamically for the modern 2026-07-28 envelope path, which was **not** exercised.
- The native entry also reads data files at import time (not caught by import analysis): `shared/template-config.json`, `scripts/runtime-lock.json`, `docs/readme/opendesign-symbol{,-dark}.svg`. Three real failed starts preserved (`native-discover1..3`), each fixed by materializing that file from the pinned commit.
- All 15 kernel tools funnel through `ensureService()` (mcp.ts:504) → `server.ts` → needs the built Studio. Both read-only calls tried returned `TOOL_FAILED` (`native-workspace1`).
- Deliberately not done: placeholder `index.html`, hand-rolled server, HTML/MP4 fallback.

## Counts, time, disk, spend
6 native sessions (0.4–2.1 s each), 14 JSON-RPC messages, `tools/list` 0.5 s; 1 filtered `git fetch` + 28 sparse-checkout rounds (blob-fetch count not logged = unknown); 1 npm attempt. 0 model/GPU calls, $0 added. Disk: stage-1 reservation `dk-6747b7feb271` (64 MiB root + 16 MiB store record), reserved before first write, RELEASED ok; observed growth in owned root 16.6 MB logical (final 9.8 MB on disk); root hold `dk-bb2e4055a3ec` RESERVED and live throughout. Growth outside the owned root was redirected but not independently measured (unknown). No processes left; donor, src/config/shared and canonical jobs untouched; no `.pyc`.

## Next (needs root's sized authorization)
Exact lock-pinned closure + `studio/` source + `npm run build:studio` under a measured admission (~1,300 uncached packages; installed size unmeasured), then the one native `opendesign_project_write create studio=game` → `file_write` → stop by PID/start token → fresh process → `project_read`/`file_read` → whole-result hash check. A small optional step (server@2.4.0 + core + zod only) tests the modern protocol path but does not unblock D.
