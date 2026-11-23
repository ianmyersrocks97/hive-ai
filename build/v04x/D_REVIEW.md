# D_REVIEW — independent review of slice D (commit 1c23b74)

Reviewer: independent (did not author). Scope: `src/hive/experiment_driver.py`, `src/hive/experiment_verify.py`, `ooda.py`/`cli.py` diffs, tests, D_run evidence. Read-only on src/tests/configs/experiments. Zero model inference. One real network fetch (fresh scratch run).

## Commands run
| Command | Result |
|---|---|
| `python -m pytest -q --basetemp=D:/tmp/rvd tests/test_experiment_driver.py tests/test_ooda*.py` | **45 passed** (49.9 s) |
| `python -m hive --store build/v04x/D_run/store ooda verify --experiment-id exp-country-list-0c1a9b9` | `ok: true`, all 7 checks true; committed store unchanged (`git status` clean) |
| Fresh real run: `python -m hive --store D:/tmp/rvd-store ooda run --manifest experiments/v04x/country-list-pass.json --report-dir D:/tmp/rvd-store-report` | **ACCEPT**, net_calls 1, attempts 1, model_dispatches 0, consumption_unchanged true, run_state ACCEPTED, effects_unknown []; no `usage-ledger.jsonl` created. frozen_ref, observation/orientation/act/verification refs **identical** to the committed `build/v04x/D_run/pass/receipt.json` (preflight/decision differ only by timestamp and absolute store path). |
| Replay of the same command | ACCEPT, network_calls_this_invocation 0, evidence ok |
| Forgery probe on a copy of the store (`D:/tmp/rvd-forge`, script `D:/tmp/rvd-forge.py`) | see defect 1: forged ACCEPT **verifies ok** |
| Hard-kill probe (`D:/tmp/rvd-killtest/test_k.py`, reuses the worker's KILL_SCRIPT) | `REAL_FETCHES 1  RECEIPT_NET_CALLS 0  ATTEMPTS 2  VERIFY True` (defect 2) |
| Env-injection probe via `GitTransport._git(..., network=True)` | inherited `GIT_CONFIG_*` gives `http.sslverify false` and `url.https://evil.example/.insteadof https://github.com/` (defect 3) |

## A4 — PASS
Evidence: one operator command (`hive ooda run --manifest ...`) takes the real pinned source `https://github.com/datasets/country-list` @ `0c1a9b92…` `data.csv` through register/freeze → `ContextPolicy.preflight` → OBSERVE (`GitTransport` fetch, then `repo_intel.RepoTreeIndex`/`SelectiveFetcher`/`ContentCache`, blob-sha + sha256 + byte checks against the frozen manifest) → ORIENT → DECIDE (`DecisionGateway` TOOL_SELECT + PERMISSION_CHECK records) → ACT (`csv_profile_v1`) → VERIFY (`experiment_verify.check_csv_profile_v1`) → ACCEPT → CHECKPOINT → receipt + REPORT.md. I reproduced it independently in a fresh store with byte-identical observation/verification artifacts. Durable state lives in the existing Store SQLite (jobs via `enqueue_once`/`claim`/`finish`, `RunStates`, `ooda_steps`). There is no second DB or scheduler.
Caveats (not blocking A4): `Executor` itself is not used. The driver claims its own Store job and runs its own stage loop (see defect 4 for the shared-queue side effect). The fetch fetches every blob of 64 KiB or less in the tree, not only the one needed (defect 5). The failpath source (`02b3e31c`, REJECT) is a real earlier commit and is correctly *not* called seeded or unseen.

Verifier independence: **OK.** `experiment_verify` imports no driver code. It recomputes sha256/bytes against the frozen `expected`, header, rows, width, key regex, uniqueness, empty cells and forbidden style from raw bytes, and cross-checks the extractor's claimed profile. The verifier's source hash is frozen into `frozen_ref`, and a rerun under the same id refuses if it changes (`experiment_driver.py:262-264`). ACCEPT happens only in `_st_verify` after the verifier returns `pass` (`experiment_driver.py:527-533`), and `OODAController.advance` keeps ACCEPT reachable only from VERIFY. The new `→INCONCLUSIVE` edges (`ooda.py:39-42`) do not open a path to ACCEPT. Verifier missing → INCONCLUSIVE, never ACCEPT. Limit: the controller's ACCEPT guard is only a check on caller-supplied strings (`ooda.py:189-193`). Nothing downstream re-checks it, which is what defect 1 exploits.

## A5 — FAIL (two must-fix evidence defects; the behavior itself is good)
What holds: STOP → rerun under STOP → `hive resume` → restart → replay never repeats the fetch (worker tests plus my replay: 0 network, 0 model). Consumption is unchanged. Idempotency keys exist: `enqueue_once("exp:"+id)`, effect id `fetch:sha256(exp|url|commit|path)[:16]` with `effect_begin`/`effect_receipt`, attempts persisted before each call, and frozen-input hash pinned per id.
What fails is "checkable hash-linked evidence":
- `ooda verify` passes a forged verdict (defect 1).
- After a hard kill the durable receipt reports **0 network calls** for a run that made a real fetch (defect 2).

## Defects

1. **HIGH: `ooda verify` / replay accept a forged receipt (REJECT→ACCEPT).** `experiment_driver.py:629-656`.
   - **Counterexample:** on a copy of `build/v04x/D_run/store`, read the `exp-failpath-02b3e31` receipt. Set `verdict="ACCEPT"`, `failure_class=None`, `diagnosis=None`, and drop `diagnosis_ref`. Recompute `receipt_body_sha256` (an unkeyed sha256 that anyone can recompute), `put_artifact` it, and `store.set("exp:…:receipt", ref)`.
   - **Result:** `verify` → `ok: true` on all 7 checks. `hive ooda run` replay returns `status: ACCEPT` with `evidence.ok: true`.
   - **Cause:** verify checks only that the receipt hashes itself, that the artifacts exist, that the OODA chain is self-consistent, and that the tail digest matches. It never binds the receipt's `verdict`/`artifacts`/`frozen_ref` to the chain, and never re-runs the verifier.
   - **Minimal fix:** in `_verify_evidence`:
     - (a) Require `r["verdict"]` to equal the chain's terminal verdict (the last ACCEPT/REJECT/INCONCLUSIVE step) and `ooda.get(exp)["verdict"]`.
     - (b) Rebuild the refs from the chain payloads, exactly as `_build_receipt` does, and require equality with `r["artifacts"]`. Require `r["frozen_ref"] == store.get(f"exp:{exp}:frozen")` and the frozen_ref in the CREATED→OBSERVE payload.
     - (c) For any verdict that has a `verification_ref`, re-run `experiment_verify.VERIFIERS[frozen.manifest.verifier]` on the observation artifact's text with the frozen checks/expected (pure, zero network). Require the same verdict and that the observation sha256 equals the frozen `expected.sha256`.
     - Add a test that forges exactly this.

2. **MEDIUM: the durable `net_calls` undercounts after a hard kill, so the receipt misstates network effects.** `experiment_driver.py:436-448`. The count is written in a `finally` after `transport.fetch` returns, so `os._exit` mid-fetch never records it.
   - **Counterexample:** worker KILL_SCRIPT (kill after the objects land), then restart. The receipt says `net_calls 0, fetch_attempts 2` and verify is ok, while the call log shows 1 real fetch.
   - If the kill lands *during* transfer, the restart genuinely fetches again: 2 real requests, receipt `net_calls 1`. The worker's test asserts only the in-memory `t.calls`, never `receipt["net_calls"]`.
   - **Minimal fix:** split the transport into `has(commit)` + `fetch()`. In `_fetch`, when `has()` is false, `store.set(net_calls+1)` **before** calling `fetch()`. This gives an honest upper bound: an in-flight request counts as one. Assert `receipt["net_calls"] == call-log count` in the hard-kill test, and add a kill-during-transfer case where the second fetch is counted, not hidden.

3. **MEDIUM: `GitTransport` inherits the whole environment and global/system git config.** `experiment_driver.py:75` (`env = {**os.environ, ...}`); the `init` at `:90` uses no env/flags at all.
   - **Counterexample (run):** `GIT_CONFIG_COUNT/KEY/VALUE` gives `http.sslVerify=false` and `url.https://evil.example/.insteadOf=https://github.com/`, and both survive the `-c` flags. The fetch would go to a non-allowlisted https endpoint with TLS verification off.
   - `GIT_SSL_NO_VERIFY`, `HTTPS_PROXY`, `GIT_TRACE*`, `init.templateDir` (hooks installed by `init`, then run by fetch's `reference-transaction`), `http.extraHeader` from `~/.gitconfig` also leak.
   - Content integrity still holds (commit pin plus the frozen sha256). The endpoint allowlist and "no GIT_* leakage" do not.
   - Credential helpers are correctly reset: I verified `-c credential.helper=` suppresses the URL-scoped `gh auth git-credential` helper in `~/.gitconfig`. But `GIT_ASKPASS=echo` answers a 401 with the prompt text as the username.
   - **Minimal fix:** build env from scratch: PATH, SYSTEMROOT, HOME/USERPROFILE, plus `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `GIT_TERMINAL_PROMPT=0`, `GIT_NO_LAZY_FETCH=1`, and `GIT_ASKPASS`/`SSH_ASKPASS` set to a command that exits non-zero. Pass an explicit proxy only if the operator opts in. Also add `-c http.sslVerify=true -c core.hooksPath=NUL/devnull`, and use the same env for `init --bare` (`--template=` empty). Do the same for the repo_intel calls, which currently inherit `os.environ`; `GIT_NO_LAZY_FETCH` is the only thing stopping a promisor lazy fetch through the user's gh helper. The repo config does contain `promisor = true`.

4. **MEDIUM (PLAUSIBLE, not executed: running it could attempt dispatch): experiment jobs sit in the shared Executor queue with no kind filter.**
   - `Store.claim(owner)` with no `job_id` takes the first QUEUED job of any kind (`storage.py:84`). `hive resume` turns every RETRY_READY job into QUEUED (`cli.py:262-264`), and `store.recover()` requeues dead-pid RUNNING jobs.
   - **Counterexample:** STOP mid-experiment → `hive resume` → the operator runs the loop command that the resume note suggests. `Executor.run_one` claims the `{"kind":"ooda_experiment"}` job. `task=None` fails `validate_task`, and the Executor settles it in its own terms. Any later `hive ooda run` then hits `claim → None` → `RuntimeError("…already finished")`, and the experiment id is wedged.
   - **Minimal fix:** give `claim(job_id=None)` a kind filter, for example `json_extract(spec,'$.kind') IS NULL`. Alternatively have `Executor._run_claimed` return RETRY_READY untouched for foreign kinds. Coordinate with the orchestrator worker.

5. **LOW-MEDIUM: fetched bytes/files/endpoints are not bounded as the directive asks.** `experiment_driver.py:93`. `--filter=blob:limit=N` downloads **every** blob of N bytes or less in the commit plus all trees. `max_files` is checked only after download (`:455-457`), and nothing caps total transfer except the 90 s timeout. It is harmless for this 6-object repo, which the allowlist pins, but it contradicts "fetch only the necessary allowed blob(s)". **Fix:** `--filter=blob:none` for the commit (trees only). Resolve the path's blob id locally, then make one explicit counted fetch of that blob oid. Cap the pack size after each fetch and fail closed if it is over.

6. **LOW: binary detection only checks the first 8000 bytes** (`repo_intel.py:257`), and UTF-8 decoding accepts NUL. A NUL at offset 9000 in a 60 KiB blob passes. **Fix:** add `if b"\0" in raw: SOURCE_POLICY` in `_read_blob` (`experiment_driver.py:465`).

7. **LOW: `experiment_id` regex allows `.` and `..`** (`experiment_driver.py:119`). `..` puts `repo_dir`/`cache_dir` at `<store>/repo` and `<store>/cache` (`:266`), outside `workdir` and the `GIT_CEILING_DIRECTORIES` boundary. Git init and the network fetch happen there before DECIDE's PERMISSION_CHECK blocks it (it does fail closed). **Fix:** `[A-Za-z0-9][A-Za-z0-9_.-]{0,79}`.

8. **LOW: the "frozen" allowlist is CLI-overridable, and verify never checks it.** `cli.py` `--allowlist`. `allowlist_sha256` is recorded in `frozen_ref`, but `verify` does not compare it to the canonical `configs/experiment_sources.allowlist.json`. **Fix:** have verify report and require `allowlist_sha256 == sha(canonical)`, or mark the receipt `allowlist: override`.

9. **LOW: the verifier freeze hashes only the function source** (`_src_sha`, `inspect.getsource(fn)`, `:174`), not the module, and no mutability manifest keeps `experiment_verify.py` outside candidate write scope (slice G). It is acceptable now because there is no candidate. Hash `experiment_verify.py` bytes before slice E.

10. **LOW: STOP is not checked between retry backoffs** (`_fetch` loop `:431-449`). A STOP raised during a transient-retry sequence still lets up to `max_attempts-1` further network calls run. **Fix:** call `_stop_check` before each attempt, after the attempt counter is persisted (`_Pause` already leaves the job retryable).

11. **NIT: repository hygiene.** The commit adds 3 bare git repos (packs, `.promisor`, hook samples), `hive.sqlite3` and a `worker.lock` with a pid under `build/v04x/D_run/store`. That is useful as evidence, but consider an archive or `.gitattributes` binary marking, and drop `worker.lock`.

## Must-fix before A5 can PASS
1 (verify binds verdict/refs to the chain and re-runs the frozen verifier), 2 (pre-count network calls), 3 (scrubbed git env/config). Then re-run the 45 tests, the hard-kill test with a `receipt.net_calls` assertion, a forge test, and `ooda verify` on the D_run store. Defect 4 should be fixed together with the orchestrator worker.
