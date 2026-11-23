# FG worker report (slices F and G) — 2026-11-23

Written: `docs/LEVEL_A_SOURCE_APPROVAL.md`, `build/v04x/level_a_manifest.proposed.json` (SHA-256 `1125b032…5b06`, PROPOSED_NOT_APPROVED), `docs/COMPOUNDING_PROTOCOL.md`, this file. No src/tests edits, no commits, zero model inference, no subagents.

## Sources picked
- D01 fivethirtyeight/data `airline-safety/airline-safety.csv` @ 4c1ff5e (CC-BY-4.0)
- D02 plotly/datasets `2014_apple_stock.csv` @ 0c447c4 (MIT)
- D03 rfordatascience/tidytuesday `data/2019/2019-01-29/clean_cheese.csv` @ e3bf4a8 (CC0-1.0)
- D04 sindresorhus/cli-spinners `spinners.json` @ c5f18f6 (MIT)
- D05 github/choosealicense.com `_data/rules.yml` @ b851d0a (MIT)
- D06 jshttp/mime-db `src/nginx-types.json` @ ba120a7 (MIT)
- C01 Suor/funcy `funcy/strings.py` @ a876c7e (BSD-3-Clause)
- C02 keon/algorithms `algorithms/string/caesar_cipher.py` @ bd1d152 (MIT)
- C03 pallets/itsdangerous `src/itsdangerous/encoding.py` @ 672971d (BSD-3-Clause)
- C04 python-validators/validators `src/validators/mac_address.py` @ 22786cc (MIT)
- C05 python-humanize/humanize `src/humanize/filesize.py` @ a950045 (MIT)
- C06 TheAlgorithms/Python `conversions/roman_numerals.py` @ 30507bb (MIT)
(Full 40-char SHAs, blob SHAs, sizes, sha256 in the manifest.)

## How verified
- `git ls-remote` HEAD → SHA; then `git init` + `git fetch --depth 1 --filter=blob:none origin <SHA>` into `D:/tmp/fg-<ID>`; `git rev-parse` confirmed the fetched commit equals the SHA; blob SHA and bytes read with `git cat-file`.
- `gh api repos/OWNER/REPO/contents/PATH?ref=SHA` blob SHA and size equal the git values for all 22 files (script `D:/tmp/fg-work/verify.py`).
- License via `gh api repos/OWNER/REPO/license?ref=SHA` (SPDX, license path, blob SHA at that commit).
- Exclusion: repo/owner/SHA/blob/sha256 scan over 55,408 text files in hive-ai: 0 hits; 12 distinct owners, none from the used set.
- D01–D03 run through the real `csv_profile_v1` with proposed checks: all PASS (self-consistency only).

## Not verifiable / open
- Pretraining exposure of any public file is unknown (C02, C06 likely seen).
- D01–D03 checks derived from pinned bytes; evaluator must seal independent facts. D03 file uses CRLF natively.
- D04–D06 need new JSON/YAML verifiers; C01–C06 need `json_function_v1` adapters and private oracles (not built; src is out of scope). C04 uses a decorator returning ValidationError objects; C03 needs bytes-as-hex adapter.
- C05 humanize HEAD uses `__lazy_modules__` (harmless on older Python, unverified on the pinned image).
- Phase-two tasks (T/R/S) for the compounding study are not selected; the study cannot start on Level A alone.
- Upstream HEAD may move; only the pinned SHAs matter.
