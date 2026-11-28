# A4 reproduction (development evidence, may be shown to the proposer)

Release fd6d09b, goal A4: `site.ref-extract` v1 (statement sha 04e4ff7d...) fails the independent check, output withheld.

## Reproduced
- Input: the s2 (`site.pack-pages`) artifact of goal g-48466403bbb633a9ea59, 80 pages, sha256 e6c5cbe0f31ff8ac1df3a745a60f09dd577361673c82c1ef4481586da7e09f39 (equals the sha recorded in `build/prototype-final/p5/A4.json`). Read from a copy of the store; the store was not opened for writing.
- Env: `{"files":[{"name":..,"format":"base64","data":b64(s2.json)}]}`.
- Incumbent body (read from the admitted statement) gives 677 refs; `oracle.expected` gives 674. The incumbent has exactly 3 extra rows and nothing missing:
  - `apps/corgi/app.css` css-url `%23f`
  - `apps/corgi/app.css` css-url `%23g`
  - `apps/jump/lab.css` css-url `%23p`
- Note: the rows are the percent-encoded form `%23x`, taken from `url(%23x)` inside an SVG filter reference.

## Where they come from
Each extra row sits inside the double-quoted value of an outer `url("data:image/svg+xml,...")` in a CSS page (`filter='url(%23f)'` inside the data URL). The oracle emits one row for the whole data URL; the incumbent emits that row and also one for the nested `url(%23x)`.

## Smallest repro
`repro_env.json`: two CSS pages holding only the three declarations (1780-byte env), the incumbent output, the oracle output and the 3 extra rows. It reproduces all 3 extras.

## Oracle check
The oracle follows spec.md on embedded payloads (see QUALIFICATION_SUMMARY.json). spec.md does not state that url() matches are non-overlapping and consume a matched quoted value, so a candidate can read it the other way; the oracle's reading is the one the evaluator enforces.
