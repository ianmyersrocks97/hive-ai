# G2 security review (b20343e, 747bca4, fd00eb8)

**Verdict: ACCEPT WITH FIXES.** Nothing lets repo, wheel or model content reach host execution, the admission key, the oracle or the limits. Images are bound by content ID. The tar hash is checked before `docker load`, and recheck fails closed. The token goes in a header only: it is never logged, cached or put in a manifest, and redirects are refused.

## Findings (ranked)

1. **One hostile repo wedges acquisition for good.** `acq_card.py:60,97`, `acquire.py:194,295`. A 120 KB `pyproject.toml` of nested `[` (under `max_file_bytes`), or a deep default argument in a package `.py`, raises `RecursionError`. I checked this on 3.11.9. Neither `_inspect` nor `run` catches it, so the run stays RUNNING and no row is recorded. Every resume re-inspects the same repo first and crashes again. **Fix:** catch `RecursionError`/`MemoryError` (or `Exception`) in `_deps`/`_signatures` and in `_inspect`.

2. **The static check can be bypassed, and repo content widens the import list.** `harness.py:19-26`, `acq_stage.py:272`. With only `json` allowed, `json.codecs.open(...)`, `getattr(json,"_"+"_builtins__")` and `pkg.os.popen` all pass (I ran these). A repo package or wheel top-level named `ctypes`, `importlib`, `builtins` or `shutil` lands in `packages` and becomes an allowed import of the real stdlib module. The container is still the boundary. **Fix:** drop `sys.stdlib_module_names` from `packages`. Forbid `getattr`/`setattr`/`delattr`/`type`. Reject attributes whose name is in FORBID or names a module.

3. **The wheel licence gate takes the first allowed match.** `acq_stage.py:150-151`. `License-Expression: GPL-3.0` plus an MIT classifier is accepted, and so is any GPL+MIT classifier list. **Fix:** if `License-Expression` is present it alone decides; otherwise every `License ::` classifier must map to the allowlist.

4. **Wheels can write outside site-packages.** `acq_stage.py:132-145`. `*.data/data|scripts|headers` install as root under `/usr/local`, so they can overwrite the stdlib or `bin/python`. So can `console_scripts` named `python*`, a top-level `sitecustomize.py`, or a vendored package `sitecustomize`. The damage stays inside the sandbox, and the verdict holds because the oracle runs on the host. But the smoke test and the runner's meaning are not guaranteed. **Fix:** refuse `.data/` entries other than purelib/platlib, `sitecustomize`/`usercustomize` top-levels, and script entry points.

5. **Resource caps are missing.** `repo_intel.py:25-31`: `_run` (ls-tree, cat-file) has no timeout. `acquire.py:173,188`: `size_kb` only sorts, with no cap before the clone. `acq_stage.py:100-104,138`: `pip download` fills the host temp dir with no limit before the 150 MB check, and each wheel may expand to 600 MB. **Fix:** add a timeout to `_run`, cap `size_kb` before cloning, and check sizes from the PyPI JSON before downloading.

6. **Admission does not verify the tar when the image is already present.** `acq_stage.py:228`, `hive_admission.py:122`. The signed `image_tar_sha256` may never have been checked. Reuse after a prune then fails closed with no fallback. **Fix:** hash the tar at admission every time.

## Checked and fine

- clone: bare, depth 1, hooks off, protocol allowlist.
- Fetch paths: no `..`, backslash or absolute paths.
- Dockerfile: fixed text.
- Dependency spec regexes: no URLs and no option injection.
- Download container: read-only, cap-drop, non-root, no secrets.
- Image ID is checked against the receipt.
- `tar_name` regex blocks path traversal.
- Excerpt fence holds.
