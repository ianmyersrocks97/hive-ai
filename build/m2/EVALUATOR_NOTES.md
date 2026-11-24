# M2-1E evaluator notes

Evaluator worker (read nothing under `src/hive/`; no model call; nothing committed). Base `build/working-prototype` @ dedba73.

## Built
- `evaluator/m2/oracle.py`: stdlib only (`csv`, `io`, `json`, `math`). One derivation per effect from the source bytes (`r_from_bytes`, `c_from_envelope`) and a separate one from the generator record (`r_from_record`, `c_from_record`). Also `check_source_rules`, `check_batch_rules` (section 2 guarantees), `is_canonical_json` and `json_forms`. A test asserts it imports nothing else and names none of the forbidden M1/M2 symbols.
- `evaluator/m2/gen_public.py`: generator core and G7 (F-dev, F-sel, both effects), plus `check_partition`, which recomputes every section 5 property from the bytes alone (cross-tab, sizes, first-failure categories, 10% share in F-final, 20% multi-category invalid files, 20% of defective batches with two invalid files of different first-failure categories, JSON non-canonical, rates).
- `evaluator/m2/gen_private.py`: G8 (F-final) and G9 (F-reuse), both effects. Writes `.hive/m2-private/` (gitignored, verified with `git check-ignore -v`: rule `.gitignore:6 .hive/`). Seeds are random on first run (3,000,000,000 + 32 bits each), stored only in `.hive/m2-private/seeds.json`, and not printed or recorded here.
- `evaluator/m2/fixtures.py`: 37 hand-checked R fixtures, 15 C fixtures, 16 wrong R outputs, 15 wrong C outputs.
- `tests/test_m2_evaluator.py`: 75 tests.
- Every case is admitted only after the generator record and the independent bytes derivation agree (`oracle.admit_r` / `admit_c` raise otherwise, and then `check_partition` recomputes again).

## Partitions (n = cases; cell = valid or clean / invalid or defective)
| Partition | Seed | n | CSV | JSON | Rows or files | Style |
|---|---:|---:|---|---|---|---|
| F-dev R (G7) | 720101 | 24 | 6 / 6 | 6 / 6 | files of 1-30 rows | public, `build/m2/data/` |
| F-sel R (G7) | 720102 | 20 | 5 / 5 | 5 / 5 | files of 1-30 rows | public |
| F-dev C (G7) | 720201 | 24 | 6 / 6 | 6 / 6 | 2-4 files of 3-15 rows | public |
| F-sel C (G7) | 720202 | 20 | 5 / 5 | 5 / 5 | 2-4 files of 3-15 rows | public |
| F-final R (G8) | private | 60 | 15 / 15 | 15 / 15 | files of 1-60 rows | private |
| F-reuse R (G9) | private | 20 | 5 / 5 | 5 / 5 | files of 40-60 rows, 20-50% defective rows, shuffled JSON key order | private |
| F-final C (G8) | private | 60 | 15 / 15 | 15 / 15 | 2-6 files of 3-30 rows | private |
| F-reuse C (G9) | private | 20 | 5 / 5 | 5 / 5 | 5-6 files of 20-30 rows, 20-50% defective rows, 33-50% invalid files per defective batch, shuffled keys | private |

Vocabularies and id formats: G7 `item/NNN` with hangar/pantry/garage/attic/loft/cellar/annex/jäger; G8 `kHEX#N` with kiln/forge/smelter/foundry/mill/quarry/dock/étain; G9 `Q.xx.N` with birch/cedar/maple/willow/ash/elm/fir/ørn. All disjoint from each other and from M1's three vocabularies (tested). Seeds are disjoint from M1's (710001-710002, 900000-17.7M).

## sha256 of every partition file (LF, one case per line, base64 `source`)
Public (`build/m2/data/`):
- `f_dev_R.jsonl` ebe5f7f5cb22951dfb1aefb958d049a508521b718db4ea3c0bc1543bbb898594
- `f_sel_R.jsonl` b761c264a5d39895b27d51df17de3c76f1fe299b2526ea2cb8500c2f720f66f7
- `f_dev_C.jsonl` 6854ac87c5a6794401a68ac7e08e68bbcb6b135adcd152f0c04628130777e17c
- `f_sel_C.jsonl` eaf6979c55e5fb9ee4483cebbcb5b9ede6d5a027e950c60ea81b4e35b2da9c03

Private (`.hive/m2-private/`, committed by hash only):
- `f_final_R.jsonl` 54f356f180484b6e041e5a6fc0ed4d4017eb7fdd83052dd7b4a1b07129632566
- `f_reuse_R.jsonl` 36d3515b776e77237045228e69bc599fc8bc08464e187cf65fe09b0900ef2827
- `f_final_C.jsonl` e12035b47a9cd4705559ee2c5d2aecc5c31b17ced1809ff92d8202e92eea70f8
- `f_reuse_C.jsonl` 78daab9503a646a67546eab1aab227bf5cc6d25c585395d0e0ae03f3d8ef1159

Evaluator code: `oracle.py` 0c580b0eb1f541cf0ab99daac869c589503aa18fff84e32c2372cff09c377c7c, `gen_public.py` 9d0645eadbf19efc287b9efdc07d5c6db57a4081f5ef82f16da1025bd4567af0, `gen_private.py` 4cfab3663027728e85653b1e8f443d55b907176fc2839bdf99c777d637ae227b, `fixtures.py` 539593446143d0233e482d68c2385163bec574f6bdeeceba2a4454521f4f6f4b.

## First-failure categories (invalid units; CSV 4/2/3/5, JSON 1/2/3/5)
- F-dev R: CSV 2:2 3:1 4:2 5:1, JSON 1:2 2:2 3:1 5:1. F-sel R: CSV 2:1 3:1 4:2 5:1, JSON 1:2 2:1 3:1 5:1.
- F-dev C (18 invalid files in 12 defective batches, 6 of them with two or more invalid files of different first categories): CSV 2:2 3:2 4:3 5:2, JSON 1:3 2:2 3:2 5:2. F-sel C (14 files, 10 batches, 4): CSV 2:2 3:2 4:2 5:1, JSON 1:2 2:2 3:2 5:1.
- F-final R: CSV 2:4 3:4 4:4 5:3, JSON 1:4 2:4 3:4 5:3 (17 of 30 invalid files have two or more categories). F-reuse R: CSV 2:1 3:1 4:2 5:1, JSON 1:2 2:1 3:1 5:1 (10 of 10).
- F-final C (47 invalid files, 30 defective batches, 14 with two or more invalid files of different first categories): CSV 2:6 3:6 4:7 5:6, JSON 1:6 2:6 3:5 5:5 (26 of 47 files multi-category). F-reuse C (22 files, 10 batches, 10): CSV 2:3 3:3 4:3 5:2, JSON 1:3 2:3 3:3 5:2.
- Each applicable category is at least 10% of invalid files in F-final overall and per format (asserted in `check_partition`).
- Non-canonical JSON: every JSON file in every partition (R cases and every file inside every C envelope) differs from `json.dumps(own array, sort_keys, compact, ensure_ascii=True)`; asserted at generation and again in tests. R lines record `forms`; `counts.form` is the planned form, cycled whitespace / unsorted / nonascii, and each form occurs in every JSON-bearing partition. Forms can overlap (a whitespace file with literal `é` also shows `nonascii`, G9 shuffled keys also show `unsorted`); the recorded `forms` are all detected forms and always contain the planned one.

## Failures found while building (recorded before fixing)
- Oracle vs fixtures: 52 hand-written expectations matched the oracle on the first run; all 31 wrong outputs rejected. No oracle semantic fix needed.
- One test bug: the first test run failed `test_oracle_source_is_independent` because the oracle docstring contains the word "hive" (the string search was too broad). Fixed in the test by dropping that token (the import check already covers it). No data affected.
- Process: a single bash heredoc for the oracle failed to parse (as in M1), nothing was created; files were rewritten with the editor.

## Ambiguities and interpretations (flagged, not resolved silently)
1. **C reason = first failing row in row order**, not the lowest category number in the file. Protocol §2 says "that file's first failing row"; M1's precedence applies within a row only. Fixture `c_first_failing_row_order` pins it. If the harness reports the file's lowest category, it will disagree on files where an earlier row has a higher-numbered category.
2. **C envelope serialization** is not specified. Used `json.dumps({"files":[{"format","text"}...]}, ensure_ascii=False, separators=(",",":"))` UTF-8 (literal non-ASCII). The oracle decodes with `json.loads`, so any valid JSON envelope works, but the harness must decode, not match bytes.
3. **C JSON files must be non-canonical**: §2 says it only for R ("every JSON file ... in every partition") while §5 says "(R and C)". Applied to both.
4. **Row-count ranges**: §2 gives 1-30 rows per C file, §5 gives 3-15/3-30/20-30; §5 used. R files of 1 row exist (valid only), per §2/§5.
5. **"≥10% of invalid files in F-final"** read both overall and per format; category 1 is JSON-only and category 4 is CSV-only, so overall shares are checked as a share of all invalid units (30 for R, 47 for C).
6. **"≥20% of invalid files have two or more defective rows of different categories"** checked over all invalid units of the partition (R files; C files).
7. **Empty-string id** counts as a string for the "no duplicate ids" rule, so at most one empty id per file; other bad ids are padded to 129 or more characters (unique) or non-strings.
8. **Length limits** count characters (code points), as in M1. A 10-digit canonical CSV value above 10^9 (e.g. `9999999999`) is category 5, an 11-digit value is category 4 (carried from M1's note).
9. **"clean batch"** is read as no invalid file. A defective C batch has at most floor(files/2) invalid files and at least one valid file; for G9, 33-50% of files is read as ceil(0.33*n) to floor(0.5*n) (5 files: 2; 6 files: 2-3).
10. **Exposure log not written.** `build/m2/exposure.jsonl` is not in this packet's owned paths, so the evaluator's eight partition writes are not logged there (M1 logged them). The conductor should append them or assign the file.
11. The oracle does not implement the harness projection or the wrong-type rule (those belong to M2-1A); it checks only `row_convert_v1` and `batch_merge_v1` outputs as byte-for-byte strings.
