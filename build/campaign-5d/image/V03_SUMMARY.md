# V-03 summary: image workflow (C) audit and fresh acceptance tasks

Campaign c5d-20261128, independent verifier. No matcher code written or proposed, no model calls, no commits. Labels are not in this note.

## 1. Contract integrity
- `capabilities/image.asset-match/contract.json` at HEAD `e01e4d8` (committed in 17602de and fa1c88f, working tree clean): version **2.0.0**.
- `verification.real_holdout.approval_sha256` = `1cb5a483c7e07bd74be9e8a0472f3d8829b784b96eb8d12ffee50f4ff5de089f`.
- sha256 of the bytes of `C:/hive-work/eval-private/p3-real/APPROVAL.json` = `1cb5a483c7e07bd74be9e8a0472f3d8829b784b96eb8d12ffee50f4ff5de089f`. **Match.**
- APPROVAL.json lists 52 files: 47 pictures in case1/case2/case3 (42 distinct sha256, because some are byte copies of each other), plus LABELS.md, SOURCES.json and three labels.json. Only the file list was read. No labels or answers were opened.

## 2. Holdout never opened
- Scanned every `hive.sqlite3` under `C:/hive-work/demo` (read-only mode, no copies written): 100 sqlite files, 91 have a `kv` table (the other 9 are the starter-catalog databases inside site snapshots, no `kv`).
- Keys matching `real_holdout%`: **0**. No `real_holdout/open/...` and no `real_holdout/receipt/...` key in any store. The gate burns the open key before running, so an absent key means no run ever started.
- Consistent with the prototype report: no candidate reached the holdout.

## 3. Failure inventory
`build/campaign-5d/image/FAILURE_INVENTORY.md`. Headline: no candidate ever passed 2.0.0 (18 proposals over 10 attempts, best 8 of 11 on dev). Causes: hash thresholds that cannot hold the real-like families (10 proposals), Pillow API errors in the container (4), static-check refusals (4), staging rejections (3 repos). The 1.0.0 adapter that passed 24/24 synthetic hidden cases failed on the real development pictures.

## 4. Fresh C tasks (CF1 to CF4)
Inputs: `C:/hive-work/demo/c5d-fresh-inputs/images/CF<n>/`. Source: the MOM site git history read with `git show` and `git cat-file` only (repos under `D:/site-work`). Every file is sha256-disjoint from the sealed 47 and the o7 development 20 (checked). Every file is at most 256 KiB and each group at most 2 MiB (the contract limits).
| id | files | bytes | what it contains |
|---|---|---|---|
| CF1 | 12 | 712,815 | size families with transparent margins (2 families), a real byte copy, look-alike maskable icons |
| CF2 | 15 | 1,748,388 | transparent cutouts and logos (look-alikes), one size family |
| CF3 | 13 | 1,737,217 | two real resizes (800 and 1024 wide JPEG), cozy/horror look-alike scenes |
| CF4 | 11 | 1,995,398 | real byte copies, same-file-name-different-picture traps, look-alike renders |
Labels were made by viewing the pictures (white and black composites), not with oracle.py or any matcher. They are in `C:/hive-work/eval-private/c5d-fresh/CF<n>/labels.json` (format `p3-real-labels-v1`, read from real_holdout.py) with a private RATIONALE.md each. Manifest: `build/campaign-5d/FRESH_ACCEPTANCE_MANIFEST.json` (CF entries now carry goal text, paths, counts, label sha256 and `label_author: "independent verifier agent (V-03), owner approval pending"`).
Limits to state plainly:
- The site holds few real recompressions. The only real resizes found are the two testimonial photos; the rest of the positives are size families and byte copies. No transparent-versus-opaque variant of one picture exists in the site.
- Two families (older 2048 alarm icon, older city-scene Lil Boyfriend icon) are earlier revisions of apps whose newer icons sit in the development set. They are different files and different pictures by sha.
- Padded maskable variants of an icon (safe-zone padding) were left out on purpose: the spec's crop and resize rules do not settle them.
- CF1 to CF3 label size-family files as matches under the spec's family rule even where the small size has a transparent margin and the 512 is full-bleed. That is the judgement an owner should confirm when approving.
