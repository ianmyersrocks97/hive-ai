# M1-1E evaluator notes

## Failures
- Validation fixtures: 15 fixtures + 5 wrong outputs; no oracle failure caught on first run (all hand-expected strings matched; all wrong outputs rejected).
- Process failure: first attempt to write files via one bash heredoc failed to parse, nothing was created; files rewritten via the editor. No data affected.

## Fixes
- None needed to oracle semantics.

## Ambiguities
- None blocking. Interpretations made: id/group length counts characters (code points); CSV canonical check is exactly `0|[1-9][0-9]{0,9}`; CSV bytes >10^9 canonical (incl. 10 digits like 9999999999) is category 5; 11+ digit strings are category 4.
- Defect-share rule applied per partition over all defective rows; categories 1 (JSON) and 4 (CSV) are weighted up in the generator so mixed partitions stay >=10%.
