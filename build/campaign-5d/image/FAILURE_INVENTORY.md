# Image workflow (C): why the previous image candidates failed

Campaign c5d-20261128, V-03. Source: saved records only (no reruns, no model calls).
Records read: `build/prototype-final/p3-acq/manifest.json`, `p3-acq2/manifest.json`, `P3_CONTRACT.md`, `PROTOTYPE_FINAL_REPORT.md`; `build/g-series/g2/run-*/manifest.json` and `gate-manifest.json`; the `operator/acq/*`, `operator/caphist/*` and `operator/capreg/*` keys in `C:/hive-work/demo/proto1-pinbroken/hive.sqlite3` (read-only).

## Headline
No candidate has ever passed contract 2.0.0. Nothing reached the 24-case hidden acceptance run, so the sealed real holdout was never touched.
The 2.0.0 campaigns (18 proposals over 10 attempts: 14 scored on the dev cases, 4 refused by the static check before any run) failed on four causes:
1. **Proposals scoring only 2 to 8 of 11 on the public dev cases (10 of the 14 scored).** A perceptual-hash threshold that separates the old scenes cannot also hold the new real-like families: it either under-merges size families and copies or over-merges look-alikes and mirrors. The best score ever reached under 2.0.0 was 8/11 (five proposals).
2. **Library API errors inside the container (4 proposals, 0/11 each).** The model called APIs that the pinned Pillow no longer has: `Image.ANTIALIAS` (photohash) and `PIL.ImageEnhance` used without importing the submodule (dhash, 3 proposals across 2 attempts).
3. **Static-check refusals before any run (4 proposals).** `open`, `__class__`, `grp` names and "import outside the allowed modules" (all 3 simhash-cluster proposals, 1 photohash proposal). These cost a call and give the model no dev feedback.
4. **Staging rejections (3 repos, refunded).** `WHEELHOUSE_TOO_LARGE` (face-match, imagededuper), `WHEEL_TOO_LARGE` (imago needs torch), `COMPILED_OR_SDIST_ONLY` (image-hash-tools).

## Which family or case failed
Dev cases that failed, counted over the 14 scored 2.0.0 proposals; crashes count as failing every case (feedback lines in the manifests):
| dev case | failures | what went wrong |
|---|---|---|
| three-pictures | 14 of 14 | expected 2 groups, got 1 or 0 (or crashed): under-merging of near copies |
| two-copies-and-one-other | 6 | copies not grouped, or only part of a family grouped |
| one-picture-and-lookalikes | 6 | lookalikes merged, or the real copy missed (got 0 groups) |
| mirror-is-not-a-match | 4 | one true copy (a JPEG copy) dropped from the expected 3-member group. No record shows the mirror itself merged. |
| real-flat-icons-size-families | 3 | the expected 4-member group came back different (photohash; the saved feedback is truncated before the returned members) |
| many-variants | 3 | one variant dropped from the group |
The sparse transparent family is the one that reproduces the real failure (P3_CONTRACT.md: before it existed both reference adapters passed 10/10 dev and 23/24 hidden; with it imha dropped to 9/11 dev and 22/24 hidden, dhash 10/11 and 24/24).

## Per attempt (2.0.0)
| run | repo | result |
|---|---|---|
| p3-acq (gpt-oss-20b, 16 calls) | photohash #1 | p1 static refusal, p2 0/11 (ANTIALIAS), p3 8/11 |
| | photohash #2 | 8/11, 5/11, 8/11 |
| | face-match | WHEELHOUSE_TOO_LARGE |
| | dhash #1 | 2/11, 4/11, 5/11 |
| | dhash #2 | 7/11, 8/11, 0/11 (ImageEnhance) |
| | dhash #3 | 0/11 (ImageEnhance), 8/11, 0/11 (ImageEnhance) |
| p3-acq2 (hosted Nemotron, 4 calls, $0.126) | imagededuper, imago, image-hash-tools | staging rejections |
| | simhash-cluster | 3 proposals, all refused by the static check |
The scripted hand-written baseline scored 0 to 4 of 24 hidden cases in every attempt.
Both runs ended `CANDIDATES_EXHAUSTED`. The report notes p3-acq used 16 calls, above the plan's 9 (the driver's 16-call budget was not capped).

## Earlier history that explains why 2.0.0 exists (contract 1.0.0, synthetic only)
- G2 gates 1 to 12 (`build/g-series/g2`): gates 4 and live1 died on GitHub 403 rate limits; gate 2 on `WHEEL_REFUSED` (script entry points); gate 6 on `SMOKE_FAILED` (sdhash); diag2 on `DOWNLOAD_FAILED`; the rest on static refusals and low dev scores. Gate 12 admitted benhoyt/dhash after 24/24 hidden cases.
- Real pictures broke it. On the 20 development pictures the admitted 1.0.0 adapters failed: `proto1-pinbroken` records `operator/caphist/image.asset-match` = FAILED `OUTPUT_REJECTED`, and acquisition `a-50fd79e8` (ericbn/imha, 24/24 hidden) ended `STEP_FAILED: VERIFICATION_FAILED - Independent check FAIL`. A sibling run `a-5572668d` ended `CANDIDATES_EXHAUSTED` (imha dev 1/6, 1/6, 1/6 then 1/6, 5/6, 6/6 with 20/24 hidden).
- Cause class: the synthetic suite had no transparent, sparse or size-family pictures, so a hash tuned on it passes the hidden suite and fails real icons. That is why 1.0.0 was revoked store-locally and 2.0.0 added transparency, size families, sparse glyphs and the sealed real holdout.

## What this means for fresh tasks CF1 to CF4
The fresh groups cover each failure class that was a picture property: real size families with transparent margins (CF1, CF2), real resizes and look-alike scenes (CF3), real byte copies, same-name different-picture traps and look-alike renders (CF4), and transparent cutout look-alikes with no duplicates at all (CF2). No labels appear here.
