# P09 laneD — OpenGame closure sizing and plan (6 Dec 2026, metadata only)

Nothing was installed, built or downloaded as a tarball. Evidence: `p09-opengame-sizing-{rows,scenarios,bounds,tree}.json`, scripts `p09-opengame-sizing*.py`, `p09-opengame-source-sizing.py`.
Basis: exact pinned lockfile (git blob `090fcae7…`, verified by hash), official registry per-version manifests (`dist.unpackedSize/fileCount`), 1-byte `Range` probe of each tarball URL (`Content-Range` total = compressed bytes; **no tarball body**), GitHub tree API sizes for the pinned commit, local npm cache index (read-only). Platform: win32-x64, Node 24.19.

## 1. What `npm ci` really means here
| | packages | files | compressed (exact) | unpacked | allocated on NTFS* |
|---|---|---|---|---|---|
| Lock entries | 1,560 (1,553 with tarball) | | | | |
| Skipped by os/cpu (linux/darwin/arm/… binaries) | 145 | | | | |
| **S1 full `npm ci` (needed for build:studio)** | **1,408** | 55,069 measured (~58.9–65.3k est.) | **254,972,653 B (255.0 MB)** | 869.7 MB measured; 883.6–907.3 MB central; **≤ 936.8 MB** hard-ish bound | 1.00–1.16 GB central; **≤ 1.20 GB** |
| S2 `--omit=dev` (runtime only) | 1,208 | 31,663 | 205.3 MB | 647.9 MB (≤ 715 MB) | 0.73–0.86 GB |
| S3 `--omit=dev --omit=optional` | 1,190 | 31,379 | 98.3 MB | 353.3 MB (≤ 420 MB) | 0.44–0.56 GB — **breaks the build** (esbuild/rollup/tailwind/swc/lightningcss natives are optional deps) |
| Dev-only part of S1 | 200 | 23,406 | 49.7 MB | 221.8 MB | |
| Modern-protocol subset (server 2.4.0 + core + zod, 5 pkgs) | 5 | 1,052 | 3.3 MB | 17.2 MB | ~20 MB |
*allocated = unpacked + files × 2–4 KiB (cluster slack). Heuristic, not measured.

- **Uncertainty (explicit):** compressed bytes are exact for all 1,408. For 324 packages (4.06 MB compressed, 0.5 % of S1) the registry has no `unpackedSize/fileCount`. They are bounded with the observed unpacked/compressed ratio (p50 3.4, p90 5.2, p99 9.3, max 16.5) → worst extra 66.9 MB / ~10k files. That gives the S1 bound above; it is conservative, not a theorem.
- **Platform-specific installable (10 pkgs, 310.5 MB unpacked):** `@powerformer/vela-cli-win32-x64` is 197.1 MB unpacked / 72.3 MB compressed (22 % of S1, a **prod optional** dep not needed for the studio build or MCP); also `@swc/core-win32-x64-msvc` 53 MB, `@img/sharp-win32-x64` 20 MB, two `@esbuild/win32-x64` (11.7 + 10.6 MB), rollup (msvc+gnu), `@tailwindcss/oxide`, `lightningcss`, `@parcel/watcher`. npm cannot drop one optional dep without `package.json` edits (not allowed); optional post-install delete of the vela directory in the owned root frees ~197 MB but does not lower the peak.
- **7 install-script packages** are skipped by `--ignore-scripts`: `@parcel/watcher`, `@swc/core`, `core-js@2`, `esbuild` (×2), `less`, `protobufjs@6`. Their binaries come from the prebuilt platform packages, so the build should still work, but that is **unproven** until the build runs.
- Cache: the shared `D:/Caches/npm` index covers 239 of 1,553 lock packages (only 12.7 MB), and D: has ~6.3 GB free. Use an isolated cache in the owned root; hits there are zero, so the full 255 MB is downloaded (≈1,408 tarball requests, no packuments).

## 2. Source needed
- Full pinned tree (GitHub API): **15,623 blobs, 271,970,579 B**. By dir: library 104.8 MB (9,049 files), templates 56.7, **studio 55.25 (3,260 files; src 54.3, of which 16.8 MB webp/jpg/audio)**, docs 14.0, web 7.4, template-library 6.2, examples 5.7, tests 5.7, packages 3.7, shared 3.2, gateway 2.5, root 2.4, mcp-ui 1.1, skills 0.9, scripts 0.7, tracking 0.4.
- The upstream recipe (`deploy/Dockerfile`, build stage) is `npm ci` + `COPY . .` + `npm run build:studio`, i.e. it does not prove a smaller source set. Build outputs it keeps: `studio/build`, `web/inline-video.html`, `mcp-ui/template-recommendations/build`.
- **Planned subset** = studio/, mcp-ui/, web/, packages/, scripts/, shared/, gateway/, tracking/, skills/, root files: **4,665 files, 77.5 MB** (9.3 MB already on disk). `studio/vite.config.ts` imports `../packages/design-system`, `../shared/product-identity.ts`; `build-inline-ui.mjs` needs `web/*` and `packages/design-system/tokens.css`. Unverified whether library/ or templates/ are read by the build scripts (`build:template-cards`, `build-template-guide`): if so, add them (up to the full 272 MB tree). Plan = sparse-checkout the subset, run the build, add directories only when a real error names them (each failure kept).

## 3. Hidden demands found (avoid, or they double the cost)
1. **`ensureRuntime()`**: if `node_modules/hyperframes/dist/studio/index.html` and `gsap` are not present in the plugin root, the server runs another `npm ci --omit=dev` **into the data dir** (S2: 0.73–0.86 GB). Mitigation: verify `installed()` conditions in R before any native call.
2. **Native runtime download** (`startNativePreparation`): only runs when `.npm-install.json` exists or `OPENMOTION_MANAGED_RUNTIME=1` / `MOTION_DESKTOP_APP=1`. Win-x64 components if triggered: node 41.8 MB, chrome-headless-shell 126.1 MB, ffmpeg 114.8 MB, python 48.5 MB, numpy 12.6 MB, opencv 38.9 MB = **382.6 MB compressed (~0.8–1.1 GB unpacked, estimate)**. Excluded: keep those env vars unset and never create `.npm-install.json`; not needed for project create/file write/read.
3. `runtime-lock.json` pins Node 26.11.1; local Node 24.19 satisfies `engines >=22.18` and is what the native entry already ran on.

## 4. Demand table (all on C:, owned root; D: not used)
| Item | Measured now | Central estimate | Conservative ceiling | Basis |
|---|---|---|---|---|
| Source worktree + `.git` (subset) | 9.3 MB + 5.4 MB | +68 MB tree, +14 MB slack, +40 MB packs ≈ 125 MB total | ~535 MB (full 272 MB tree + 62 MB slack + ~200 MB packs) | tree API sizes; packs assume code 4:1, media 1:1 |
| node_modules (S1) | 0 | 1.00–1.16 GB | 1.20 GB | registry unpackedSize + file slack |
| npm cache (isolated) + tmp + logs | 3.2 MB logs | 262 MB (all tarballs, new empty cache) + ~150 MB extraction temp | ~420 MB | exact compressed + largest 2 tarballs |
| Build output + caches (`studio/build`, `.vite`, tsc, inline UI, template cards) | 0 | ~100 MB (output ~50) | ~250 MB | **No measurement possible without building.** Basis: studio non-code assets 16.8 MB pass through; upstream's whole-package budget is 149 MiB compressed (incl. library/templates), so 160 MB output is a ceiling heuristic, not a bound |
| Native project data, preview.log, reports | 0 | < 5 MB | 20 MB | small JSON/text |
| Contingent: duplicate runtime install (item 3.1) | — | 0 | 0.86 GB | avoid by check |
| Contingent: native runtime (item 3.2) | — | 0 | ~1.1 GB | avoid by env |
| Canonical store growth | store 375.9 MB (db 7.6 MB + WAL 4.2 MB); each reservation record ≈ 1 KB (2 reservations written so far, ≈2–3 KB) | ≤ 0.1 MB | 16 MiB reserved per reservation (`observe_growth=false`) | other writers share it: unknown, not separable |
| **Total, sequential** | | **≈ 1.6–1.8 GB** | **≈ 2.5 GB** (3.4 GB with the 0.86 GB duplicate-install contingent) | |

Free-floor accounting (live at 10:15): C: free ≈ 24.6 GB; floor 512 MiB; other unsettled holds on C: root `dk-bb2e4055a3ec` ≈ 398 MB + `dk-6638966f83c6` ≈ 151 MB (+ my sizing hold 33.6 MB until release). Available ≈ 24.6 − 0.55 − 0.54 = **≈ 23.5 GB**, so even the 3.4 GB contingent total leaves ≈ 20 GB. C: free fell/rose by gigabytes within this session (20.9 → 24.6 GB) from other writers, so re-read at admission time. D: untouched.

## 5. Concrete closure plan (not executed; waits for root's release message)
All steps in `C:/hive-work/opengame-native-04d426f`, env redirected as before (HOME/APPDATA/LOCALAPPDATA/TEMP/`npm_config_cache` under `_scratch`), `OPENMOTION_TELEMETRY=0`, no managed-runtime vars.
1. **Admission A** (op `p09-opengame-native-closure-a`): R **2.0 GiB** observed (central 1.6 GB, S1 ceiling 1.2 GB + cache 0.42 GB + source 0.14 GB), store 16 MiB. Re-read free space and holds.
2. Source: sparse-checkout the §2 subset from the existing pinned fetch (one batched blob fetch per directory; ~80 MB download).
3. `npm ci --ignore-scripts` (online, isolated cache) → expect 1,408 packages, ≈255 MB down; verify integrity from the lock (npm does), count `node_modules` dirs, check `installed()` conditions (hyperframes + gsap files) and that vela-cli/esbuild/rollup natives exist. Record duration, bytes grown, failures.
4. **Admission B** (op `p09-opengame-native-closure-b`, after A is settled): R **0.5 GiB** for `npm run build:studio` (output + caches), keep any build error (add the named missing source directory, retry; each retry kept).
5. Native: start `node --experimental-strip-types mcp.ts`; `opendesign_project_write create studio=game`, one `opendesign_file_write`, `project_read` + `file_read`; stop by recorded PID+start token; fresh process; whole-result hash check vs receipt. Allow ≈ 20 MB for data. Stop on any model/network request.
6. Time estimate (unmeasured): download 2–10 min (2,800 small metadata calls took 61 s total), NTFS extraction of 55–65k files 3–15 min (Defender), vite build 1–5 min.
7. Optional after success: delete `_scratch/npm-cache` (−262 MB) and the vela binary (−197 MB) only inside the owned root.

## 6. What this follow-up used
~2,850 HTTP requests: 1,408 registry manifests + 1,408 range probes + 6 native-artifact range probes + 1 GitHub tree API + ~10 raw source files + ~6 smoke probes; 61 s for the package pass; ≈15 min total. Only small JSON metadata was kept (rows 0.78 MB, tree 1.2 MB). No tarball, no install, no build, no npm cache write, no model/GPU, $0. The 1-byte range probes are the closest this came to a tarball request; no body bytes beyond one per URL were read.
