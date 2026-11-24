# HIVE CHECKPOINT: M1 protocol frozen (packet M1-0, 23–24 Nov 2026)

- **Runtime:** `build/working-prototype`. Protocol commit `af4b8d62b9b98d5f8d45742d248e23bb5db48598`; parent `c31fb698eb6838b049ba35d0a384ba441ccb8038` (M0). The pre-existing untracked `build/prototype-v04/*`, `integrations/*`, `build/m0/restart_result.json` and `build/m0/state.json` are preserved and unstaged.
- **Discrepancy recorded:** `BUILD_CHECKPOINT_M0.md` lists the M0 commit's parents as "fe06e4e and 6127776". Git shows one parent, `fe06e4eb87dfb01047edb590f8df4cceaad194af`. `6127776` is the parent of fe06e4e, not of the M0 commit, and is not a second parent. No other step is affected.
- **Publication:** unchanged. PR #58 / `e3fcce6`. M0 and M1-0 are not published.
- **Master / D vector:** unchanged (`HIVE_Master_Evolution_Build_Path_FINAL_Claude_Nemotron_2026-11-23.md` v0, 85,231 B, not on disk). Vector `D1=D D2=C D3=C D4=E D5=A D6=B D7=B D8=C D9=C D10=C D11=C`. Execution supplement imported as `docs/HIVE_POST_M0_BUILD_PATH_20261123.md`.
- **Gate D: frozen.** Protocol `m1-row-reconcile-v1`:
  - `docs/M1_PROTOCOL.md`: sha256 of the committed blob `6517f2e66615976ac2057faa3f44492ec543e638db9a9d63b9a97adec0106a26` (21,446 B); the working file matches.
  - `configs/m1_campaign_policy.json`: committed blob sha256 `4e3370d71f1f6de34782da687dc74b4e9ea325aaaaf8de45d857b1a3e8dc2215`. The working copy differs only by a trailing CRLF; the blob is authoritative.
- **§1 route:** thin views (`identity`, `parse_whole`, `split_rows`, `aggregate`) plus a generic `each(p)` combinator.
  - `normalize_header` and `dedupe_conflicts` would be new logic, so they are dropped. CSV header variance and duplicate ids are out of the family and registered for later.
  - The only claimed discovery is per-row isolation, found by type-directed enumeration over 3 legal workflows. `each` and the error channel are declared preparation, not discovery.
- **Review:** two independent Opus reviewer sessions, read-only.
  - Round 1: **BLOCKING**. The proposed `check_rows` view itself supplied the effect. It was redesigned, and the 8 minor items were fixed.
  - Round 2: **NON-BLOCKING**. Its 4 minor items were applied before commit.
- **Tests run:** none. This was a document/policy-only packet. The M0 evidence (865/3/0) still belongs to c31fb69.
- **Cost (measured from transcripts, list price, Opus 5.5):** conductor $2.40 + reviewer 1 $0.86 + reviewer 2 $0.76 = **$4.02** of the $5 M1-0 reservation. Runtime: 0 model calls, 0 network calls, $0. Cumulative is about **$58.6 of $120**. Reservation M1-0 is reconciled; the unused ~$1 is released. No other reservations are outstanding.
- **Context-ceiling overrun (recorded, not excluded):** reviewer packets read about 225–325k cached tokens against the master's 1,500-token reviewer input ceiling. The mandatory system context alone exceeds that ceiling. Later packets should hand reviewers excerpts, not whole files.
- **Open findings:** unchanged from M0 (SQ-1..5, SQ-7, SQ-8, BC-4..6, BC-8a/b/c, FR-3..7; A1 flake not root-caused). Trust limit unchanged: an unkeyed store writer can forge records (SQ-1). M1 runs as a trusted-local experiment.
- **Next single action:** packet M1-1E. A separate evaluator worker authors the F-final/F-reuse generators (G4–G6) and the independent oracle and validation fixtures, per protocol §4 and §6, in a private area. M1-1A (the views module, `each` and pins) can run concurrently on disjoint files. Search stays gated until both are pinned in `build/m1/evaluation_manifest.json`.
