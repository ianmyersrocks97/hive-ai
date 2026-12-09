# P09 laneD — OpenGame native acceptance (6 Dec 2026) — PASS against the frozen acceptance

Evidence: `p09-opengame-acceptance-result.json`, `p09-opengame-logs/` (run-*.json/stdout/stderr/samples, native-*.json transcripts with pids/start tokens, 09/10 resource checks, 12 manifest, 13 inventory), frozen criteria `p09-opengame-native-acceptance-freeze.json`. Earlier reports (`p09-opengame-report.md`, `-closure-plan.md`, `-native-result.json`) are kept unchanged as history.

## Claims, separately
| Tier | Result |
|---|---|
| A source | PASS: owned root `C:/hive-work/opengame-native-04d426f`, HEAD `04d426f0…`, lock blob `090fcae7`, package.json `9dfb433d`. Sparse subset only (see below). |
| B dependency closure | PASS: `npm ci --ignore-scripts` against the authentic lock, exit 0, 33 s, **1,406 packages** installed, 57,434 files, 872.7 MB logical. Real `installed()` conditions verified before any native start (hyperframes 0.9.7, gsap.min.js, hyperframes studio index.html; `@modelcontextprotocol/server` 2.4.0 present), so no second runtime install. Lock/npm cache untouched except the isolated cache. |
| Build | PASS on attempt 10 of `npm run build:studio` (42.9 s): `studio/build` 1,026 files 95.7 MB, `web/inline-video.html` 1.25 MB, `mcp-ui/template-recommendations/build` 0.64 MB. |
| C tool discovery | PASS (earlier, accepted): `opendesign` 0.0.1, protocol 2025-11-25, 15 tools. |
| D native project operation | PASS: `opendesign_project_write create studio=game` → project `d0b4b198-f152-40bd-8e04-35a233ce1b39`; `opendesign_file_write` wrote `p09-acceptance.txt` (79 B); native reads returned it exactly. |
| E fresh-process reopen | PASS: new MCP process (pid 39860 vs 36824) and new preview service (32536 vs 12620); project record equal to the write-time receipt on every field; inventory equal; text exact; sha256 of native-read text, `index.html` and the file served by the owned preview service over loopback all equal the on-disk hashes. |

**Editable project path:** `C:/hive-work/opengame-native-04d426f/_scratch/data/games/d0b4b198-f152-40bd-8e04-35a233ce1b39/` (`game.json` 846 B, `index.html` 437 B scaffold, `p09-acceptance.txt` 79 B). Workspace data dir `_scratch/data`, dedicated loopback port 48731 (no listener now).

## Native protocol actually used
`node --experimental-strip-types mcp.ts` (stdio JSON-RPC, `initialize` 2025-11-25, `notifications/initialized`, `tools/call`). Calls: `opendesign_discover` (workspace, counts games 0, gameTemplates 4), `opendesign_project_write` create (0.07 s, no model/network generation; status `draft`), `opendesign_project_read` list/get, `opendesign_file_read` list/path, `opendesign_file_write` write (requestId `p09-write-1`, `postWriteHook mark_building` per filePolicy). The first tool call spawns the product's own detached `server.ts` preview service; each session ended it by fresh PID + start token.
Not claimed: no browser/visual check was run (the HTTP fetch proves served bytes, not rendering); the project is the product's scaffold plus one text file, not a finished game.

## Retained failures (all kept in logs)
- 3 starts before discovery (data files `template-config.json`, `runtime-lock.json`, `opendesign-symbol.svg` missing) and 1 preview failure (studio not built) — earlier turns.
- `build:studio` attempts 1–9 each failed on a missing pinned path named by the error; only that directory was added from the pinned commit: `template-library/`, 4 `library/templates/catalog/motion-*` dirs (derived from the manifest's `sourceFiles`, not all 59 MB of `library/`), `examples/motion-studies/assets`, `examples/wing-construction/assets`, `templates/games/{ball-match,catch-fish,catch-piggy,snow-dash-runner}`. Attempt 10 succeeded. The sparse source is therefore not the full tree.
- No supervisor yields: OBS never started and measured idle cores stayed 10.9–14 during the runs.

## Disk (logical bytes unless noted)
Reservations all on C:, owned root: `closure-a` 3 GiB `dk-45c9f072e682` (RELEASED ok), `build-b` 0.5 GiB `dk-c21a94db919f` (`observe_growth=false` because a 57k-file walk could not be measured by the canonical release; RELEASED ok after all writers ended), each +16 MiB canonical record demand; free-floor 512 MiB; at admission C: free 24.58 GB, only the root hold was other. Canonical releases report `observed_growth: None` (not measured), so these figures are from my runner's own measurement:
| Item | Measured | Earlier estimate |
|---|---|---|
| Source subset checkout | +119.0 MB (10.4 s) | ~125 MB |
| node_modules | 872.7 MB, 57,434 files | 869.7 MB measured + ≤67 MB unknown |
| npm cache (isolated) | 248.1 MB, 2,627 files | ~262 MB |
| npm ci total growth | +1,121 MB (39 s) | 1.3–1.4 GB incl. temp (allocated) |
| `.git` | 51.3 MB | ~45 MB |
| Build outputs | 95.7 + 1.25 + 0.64 MB; build-10 growth +96.4 MB | ~50–160 MB (heuristic) |
| Native project/data/logs | `_scratch/data` 2.9 KB + logs | <5 MB |
| Root total | 1,376 MB logical (67,115 files) | central 1.6–1.8 GB allocated |
| C: free | 24.58 GB → 22.70 GB (−1.9 GB allocated, includes any unknown other writers) | |
Canonical store: four new reservation records (~1 KB each); actual growth unknown. No cache or vela binary was deleted (`vela-cli-win32-x64` present).

## Timing and counts
npm ci 39.3 s; source steps ~10.7 s each (1 + 3 + 5 sparse/lazy-fetch rounds); build attempts 10–17 s (failed) / 42.9 s (ok); native sessions create 4.2 s, write 4.2 s, reopen 4.2 s (tool calls 0.03–0.9 s). Network: 1,406 npm tarballs (≈248 MB compressed) plus ~9 batched GitHub blob fetches. Resource checks: `local_profile.check` category `native_build`, CPU 4 threads / 4096 MiB, OBS false, idle cores 11.6–12.6/16, RAM 16.2 GiB, run before install and before build. Runner ran children BELOW_NORMAL with yield-on-OBS/CPU (never triggered).
Shared-tool-governor gap recorded: the current RL CPU contract is PEFT-only; I did not use a peft identity or book this as model training — only `local_profile.check` plus owned pid/token supervision.

## Writers' final state
All npm/git/build/native children exited 0 or were stopped by fresh token (3 preview services, none left; `children_after_stop` empty each time). Final scan: 0 processes referencing the owned root, 0 listeners on 48731. All four of my disk holds RELEASED ok; root hold `dk-bb2e4055a3ec` still RESERVED with a live token. `cmp` HEAD still `561aa33f`; no `src/hive`, config or requirements edits by this lane (the existing `M` files there are root's); no `.pyc`; $0 spend; no model/GPU/API/managed-runtime/native-runtime downloads (`.npm-install.json` absent, managed env unset, telemetry off).
