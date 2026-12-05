# Independent source-delivery verification

`sj-81174d119a2f` (Ornith) is DELIVERED / VERIFIED in a read-only query of the canonical store. The delivered patch SHA-256 matches the recorded delivery receipt. Applied `change.patch` to a temporary copy of `orig/src/hive/local_profile.py` with `git -c core.autocrlf=false apply`; the result matched the staged final bytes exactly. Applied `rollback.patch` and recovered the original bytes exactly. A fresh temporary copy of delivered final passed `build/engine-20261204/autonomous/check_gpu_profile_source.py` (exit 0); it was byte-identical to the staged work file. Original job directories and canonical store were not changed.

`sj-ad3bd7534f9a` (Qwen) was RUNNING when first checked, and subsequently FAILED: no verified change after three attempts; the last diagnostic reports output truncation before JSON closed. There is no verified Qwen deliverable to check.
