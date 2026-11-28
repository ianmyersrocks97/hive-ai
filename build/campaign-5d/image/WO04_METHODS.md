# WO-04 methods (EXTERNAL_DEVELOPER, operator-authored body; product infrastructure, not HIVE learning)

Dev data only: the 11 `gen_public` cases, plus my own synthetic cases from the public builders (`gen_public.case` / `real_case`, different seeds; 30-60 cases per seed), never gen_private / oracle / holdout / fresh images. Lab scripts: `wo04_lab/`. Pillow 12.3 locally, 13.0.0 in the staged image.

## Methods compared (best single threshold per method, picked on dev+synthetic seed 200, 50 synthetic cases)
| method | dev /11 | synthetic /50 |
|---|---|---|
| B  dHash 16x16 Hamming, white+black composites | 8 | 29 |
| C  16x16 colour grid, outlier fraction, +-1 cell shift, no crop search | 7 | 32 |
| A  8x8 colour block signature, Pearson, white+black (worse of two) | 11 | 47 |
| D  A-style grid at 16x16 with crop-alignment search (coordinate descent over relative margins +-8%) | 11 | 47 |
Misses of A and D: thin-line (sparse transparent) siblings and mirrors, and low-contrast glyph siblings on a flat plate: a global layout score cannot see them, and a crop search can absorb a shifted hairline.

## Chosen: E = coarse gate (A) + regime split (candidate.py)
1. byte-identical -> match. Coarse 8x8 Pearson on both composites: > 0.4 -> different; <= 0.2 normal, 0.2-0.4 only if the detail checks agree almost exactly.
2. Thin-line pictures (ink share < 15% on both composites; ink = cells unlike white/black): no crop search (the generator itself excludes crops there), 64x64 ink-mask comparison with 1-cell tolerance, cut-off 0.03 (dev positives 0.0, negatives >= 0.22), plus ink colour check.
3. Other pictures: crop-alignment search at 16x16, colour outlier share <= 0.17 and a 32x32 ink-structure mismatch <= 0.07 (ink = cells unlike the picture's own median plate colour; sees low-contrast glyph differences).
Result: dev 11/11; synthetic 360/360 over seeds 200,1700,2500,3000,3500,4000 (60 each; seed 200 was used for tuning, 1700-4000 were not); boundary checks: 2 files, 20 files (0.8 s), 24 px, garbage bytes, L/LA/P/RGBA inputs.
Authored-route gate on the scratch store (existing staged image c3b522d2..., Pillow 13.0.0): dev 11/11, generated hidden 24/24, CANDIDATE_PASSED (exp d-8e14f9d5711983da1485, receipt 3c9a7bab...). Nothing admitted, real holdout never run.

candidate.py sha256: 0a3cf6a4ade8f9220899d22f07b9eebda410f7107a98d5aee28a4f9908ead345

## Spec gaps
- spec.md has no ERROR rules (undecodable image, empty/oversize input); the body treats an undecodable file as matching only a byte-identical file.
- Crops of thin-line pictures are allowed by the prose but cannot be handled; the generator excludes them. The body assumes none.
- Colour-only recolours: the spec says judge what a viewer sees but gives no brightness-vs-recolour limit; body allows about 20% relative.
