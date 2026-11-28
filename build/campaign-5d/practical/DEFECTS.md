# DEFECTS (V-06, c5d-20261128)

Source: site `origin/main` fd6d09b (2026-11-26), read via git show only (D:/site-work/hive-c4g3-20261126). Static GitHub Pages site (CNAME mominc.online); no build step copies files, so source tree = served tree. HIVE reports: 5 goal outputs, 57-58 `missing` each (commits 0b3854a / 2633d9b).

## Classification of HIVE's 58 flagged refs (newest report g-510dc13d...)
- (a) provided/resolved by the page itself: 56 of 58. All 6 `play/{corgi,djscratch,fuel,girlfriend,goon,war-room}/index.html` carry `<base href="../../tv/">`. HIVE's checker ignores `<base>`. Every flagged asset exists at `tv/<name>` in source (atmosphere.css/js, channel-runtime.js, mbs-runtime.js, mbs-shim.js, mount.js, network-flow.css/js, play.css, dj-booth.css) and is 200 live (/tv/atmosphere.css, mbs-runtime.js, play.css, network-flow.js, dj-booth.css). `../games/fuel/` and `../games/girlfriend/` resolve (via base) to `/games/...`, present in source, 200 live. /play/corgi/ and /play/war-room/ 200 live. (The naive path /play/corgi/atmosphere.css is 404, but no browser requests it.)
- (b) live 200: covered by the above.
- (c) really broken: 0 of the 56. Remaining 2: see below.
- `apps/coach/index.html` -> `./signin.html?return_to=%2Fpose.html`: missing in source, 404 live (/apps/coach/signin.html, /signin.html, /pose.html all 404). But the link is `hidden`, and launch-runtime.mjs only unhides it when `GET /api/account` returns 401; live /api/account is 404, so it is never shown. Dead markup, not user-visible. Target in generated bundle (apps/coach/source.json rewrites it); no unique correct target.

## Own check (436 html pages, base-aware; 16 sitemap URLs; llms.txt/robots URLs; 63 css url())
- tv/channels/*.html (about 70 refs) look missing relative to their own dir but are fragments fetched into tv/ (`fetch("channels/<name>.html")` in tv/channel-runtime.js, mount.js); all resolve under tv/. 0 broken.
- Sitemap, llms.txt, robots, wrong-case paths: 0 broken, 0 case mismatches.
- Dev-source pages (not user-facing, root-absolute refs served by a local server): handborne/source/hand-entry.html `/app/browser-entry.tsx` (404 live, no file); hive/implementation/*/src/hive/console.html `/console.css`,`/console.js` (404 live; files not in these dirs). Not real site defects.

## Candidate defects
1. tv/games/goon/assets/index-vg_3atLR.css: `@font-face` urls `/assets/fronts/retro-pixel-arcade.otf.woff2` and `/assets/fronts/supercell-magic_0.ttf`. Absent in the whole source tree (no such font file anywhere; only handborne geist fonts exist), 404 live (also with `fonts` spelling). Same CSS copied in tv/games/_goon-quarantined. Effect: Goon game falls back to Courier New. Real and observed, but the directory name `fronts` looks like a typo and the font files do not exist in the repo, so there is NO evidence-based correct target; a fix would mean sourcing/adding fonts (licence) in a minified Vite bundle. Not suitable.
2. apps/coach signin link (above): real 404 but dead code, ambiguous target.
3. dev-source console/hand-entry refs (above): not deployed paths.

## Recommendation
NONE FOUND. No real, user-visible broken internal link or asset ref with a unique correct target exists on origin/main. HIVE's 57-58 are all false positives (`<base>` ignored). Suggest instead: the practical job is "fix HIVE's own checker to honour `<base href>`" (verifiable: report drops to 1-2), or the goon font case if Ian supplies the fonts. Do NOT inject a fake bug.

Requests used: 28 GETs to mominc.online (<=1/sec). No local build run (none exists); no tmp export made.
