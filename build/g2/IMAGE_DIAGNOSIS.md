# image.asset-match: real-data failure diagnosis (read-only; DIAGNOSTIC ONLY on the 20 real pictures)

## 1. Task, output, metric (as defined)
- Task: group files that are the same picture despite rename, resize 0.6-1.4x, JPEG q45-90, crop <=8%/border, brightness <=15%; mirrors and same-palette re-layouts must NOT match; transitive. capabilities/image.asset-match/suite/spec.md:5-6 and contract.json "purpose".
- Output: canonical manifest JSON (schema image-match-manifest-v1, groups with id gNNN, keeper = LARGEST file, ties smaller name, members sorted, singletons sorted). spec.md:8-12; oracle.render (suite/oracle.py:41-50).
- Metric: byte-exact equality of the whole manifest with oracle.expected(env), per case, criterion `pass_count == n` (contract.json "verification.criterion"). The "independent check" on real data is the same oracle, called by CC.verify in src/hive/goal_runner.py:~625-640 ("Independent check FAIL; output withheld"). So the real-data "truth" is the oracle's own output, not human labels.
- Oracle: central 84%, 24x24 grayscale (alpha dropped by convert("L")), per-image z-score, mean abs diff, union-find at THRESH 0.54 (oracle.py:14-15, 24-31).
- Preprocessing/inputs: 2-20 PNG/JPEG, base64, 256 KiB each (contract.json inputs.limits). Real set: 20 PNGs (+1 extra icon, see H3) in demo/o7/inputs/images.

## 2. Why synthetic passed, real failed
Admitted adapter: s8/discovery/d-6e64efe8d6321768beed/cand-42f71126...py (imha average_hash + dhash + dhash_vertical). Line 46: `THRESH = 8  # empirical, tuned to pass tests`; lines 54-56 union when ANY of the three 64-bit hashes is within 8 bits (an OR of three loose tests). Keeper key `(size, -ord(n[0]))` (line 72) only tie-breaks on the first character (latent bug; harmless on this set by luck).
Mechanism, measured with my own aHash/dHash stand-ins (imha is not installed; the real adapter was NOT re-run, so the adapter-level claim is inferred):
- False merge: apps-alarm-icon-192/512 vs apps-misinformation-icon-192/512. aHash distance <=8 merges them (oracle distance 0.955 = clearly different). Expected: 2 separate groups; got: one 4-file group. OR of three hashes at 8 bits is far looser than the synthetic gap needs.
- Missed merge (oracle-defined): apps-coach-models-previews-pause-squat vs high-incline-pushup. Oracle distance 0.502 < 0.54 so the oracle puts all four previews in one group; hashes keep two pairs. 
- Real-image properties absent from the synthetic set: RGBA PNGs where only 3-4% of pixels are opaque (alpha 0..255) on a transparent background, flat-colour icons, 180/192/512 px sizes, byte-identical pixel duplicates under different names.
- Honest caveat: the oracle is itself questionable on real data. Previews high-incline/low-incline are pixel-identical (same RGBA sha), pause/slow-squat too; pause vs high-incline is a different picture by any human reading, yet only 0.502 vs THRESH 0.54 (ratio 1.07; the generator demands 1.25). The oracle discards alpha, so near-empty transparent silhouettes look alike. So the "fail" mixes an adapter defect (alarm/misinformation false merge) with an oracle defect (alpha-blind, no gap guarantee on real data).

## 3. Baselines, same semantics (stdlib + Pillow 12.3; hash size 8; union-find; whole-manifest exact match)
Synthetic = the 6 public dev cases (gen_public.cases); real = 20 PNGs vs oracle output. Real pair scores: TP/FN/FP over the oracle's 23 same-pairs. REAL = DIAGNOSTIC ONLY.

| method | public dev 6 (manifest exact) | real 20: manifest exact | real TP/FN/FP |
|---|---|---|---|
| sha256 bytes | 0/6 | no | 4/19/0 |
| decoded RGBA pixel hash | 0/6 | no | 4/19/0 |
| aHash <=5 | 4/6 | no | 19/4/0 |
| dHash <=5 | 2/6 | no | 19/4/0 |
| aHash <=8 | 6/6 | no | 19/4/4 |
| dHash <=8 | 4/6 | no | 19/4/0 |
| aHash <=10 | 6/6 | no | 19/4/4 |
| dHash <=10 | 5/6 | no | 19/4/0 |
| imha-like OR(aHash,dHash) <=8 | 6/6 | no | 19/4/4 |

Reading: aHash<=8 passes public 6/6 but injects the same 4 false pairs on real data, reproducing the adapter failure. No simple hash reproduces the oracle's pause-squat/high-incline merge (hence 4 FN everywhere). Exact hashes find only the 4 true byte duplicates. The sealed 24-case hidden set was not read or run.

## 4. Does the hidden generator misrepresent real data? Yes.
gen_public.scene (112x84 RGB smooth colour field + 3 shapes) and gen_private: all RGB or JPEG, one aspect ratio, high-entropy random colours; every case is rejected unless worst same-distance < THRESH/1.25 and best different-distance > THRESH*1.25. Hidden set measured min inter-distance 0.78 and max intra 0.40 (seed 7 run). Real data has a pair at 0.502 and distinct-picture pairs that hash close. Missing families: RGBA/transparent with sparse content, flat or two-colour icons, square 180/192/512 scale families, byte-identical pixel copies under new names, near-identical sibling pictures (poses/variants of one design, palette-shared icons), low-entropy images, PNG-to-PNG only (no JPEG), and cross-folder duplicates with different names.

## 5. Smallest fix (task and metric unchanged)
- Do not change oracle semantics after seeing results. Fix the missing evidence, not the threshold.
- Three splits: (1) Development: public generator plus a new "real-like" family set (RGBA sparse, flat icons, 180/192/512 scale families, sibling near-duplicates) built by the fixture author; the proposer/adapter author may see it. (2) Representative qualification: hidden, regenerated per attempt, same real-like families, owned by the conductor/evaluator (never shown to adapter or acquirer); must hold the 1.25 gap rule. (3) Sealed final real: fresh real site pictures NOT in the 20 (the revealed 20 are now dev material only), human-labelled ground truth by Ian or an independent labeller, opened once, owner Ian; the labels, not the oracle, decide.
- Before that: decide whether alpha counts (oracle drops it); pre-register that in the contract, then label the 4 previews by hand.
- Admission: quarantine, do not delete. Mark image.asset-match v1 (cand-42f71126) as admission-suspended for real inputs: it fails the independent check on real data and its THRESH was tuned to the tests. Revoke if it fails the new qualification split (2); the evidence record stays. The imha provenance (ericbn/imha @ b9f38904, BSD-2) is unaffected.
