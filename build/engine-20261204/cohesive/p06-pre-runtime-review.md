# Independent pre-runtime review

Fresh native Codex gpt-6.1-sol /root/p06_pre_runtime_review; first command proved C:/hive-work/cmp, build/prototype, HEAD561aa33f. Read-only, no tests/inference/control/Store writes; tokens/cache unknown. Reviewed released reader SHA a20c89fe45b2840e9f6db4507bf3426593e910949aa8e40e4e78ffd45b3ce2b1 and coordinator runtime/artifact check scripts. Opus's unfinished integration excluded.

P2: research_tools.py normalization checks only char_end-char_start == len(passage), not bounds against rendered_chars. Shifting both offsets by rendered_chars+1 preserves passage id/digest and is accepted despite lying outside the rendered source. Require 0 <= char_start < char_end <= rendered_chars and cover the mutation.

Otherwise PASS_SCOPED for genuine legacy handling, mirror grouping, structural-versus-semantic qualification, registered supervisor controls and independent exact dependency/ZIP checking. No ownership or resources retained. This is not final integrated/static/runtime acceptance.

Coordinator resolution after released reader ownership: validate rendered_chars as a positive integer and constrain both offsets to the rendered source; add the exact shifted-offset support-validation regression plus missing/boolean length checks. p06-reader-review-fix-2a7fbab6.json records 56 passing reader tests, stable source during test, 29,611 bytes under 32MiB demand, hold dk-4f6bca56dffc RELEASED. Final integration/review remains pending.
