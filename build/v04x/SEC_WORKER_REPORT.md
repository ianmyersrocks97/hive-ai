# SEC worker report: slice D verification / Git security pass

Base: build/working-prototype, uncommitted. Zero model inference, no subagents. Quarantine list: `docs/SECURITY_QUARANTINE.md`.
Fails-on-old: `tests/test_experiment_driver_security.py` (26 tests) was run against HEAD `experiment_driver.py`/`lab.py`/`adaptive.py`/`cli.py`: **22 failed, 4 passed**. The 4 are controls (plain jobs still guard; clean replay is 0/0; no proxy means no flag).

| item | result | test that fails on old |
|---|---|---|
| DF1 anchor (+D8) | **fixed**: `ooda verify --manifest`; `anchored` true/false; manifest == frozen and allowlist hash == canonical | 3 `test_verify_anchor*` |
| DF2 repo-local config | **fixed**: allowlist of keys checked before any network fetch (tighter than `core.*`; see SQ list) | 9 parametrized hostile-key cases (real git) plus 1 positive control |
| DF3 drain guards | **fixed**: `kind is None` filter in `lab.py`/`adaptive.py` | `test_lab_drain_guard…[True]`, `test_adaptive_drain_guard…[True]` |
| DF4 counters/proxy | **fixed**: replay counters are transport-call and ledger-line deltas; `proxy: true` recorded | `test_replay_counters_are_measured…`, `test_observation_records_proxy…[proxy]` |
| D5 blob-only | **fixed**: trees-only, then one counted fetch of the blob oid (must equal the frozen blob_sha), post-hoc pack cap. GitHub accepts the bare oid. | 3 transport tests |
| D9 module bytes | **fixed**: frozen `verifier_module_sha256` and `tool_module_sha256`; verify rechecks. The tool moved to `src/hive/experiment_tool.py` so its hash is stable. | 2 tests |
| D11 hygiene | **fixed**: `.gitignore` `/build/v04x/D_run*/store/`; D_run/D_run2 stay tracked (38 files) | n/a |
| BC 4-8, store-writer limit | **quarantined** (SQ-1..8, BC-4..8c) | n/a |

Narrow results: 68 passed (driver + hardening + security). Also 32 passed in `test_ooda.py`, `integration/test_campaign.py` and `adversarial/test_adaptive_integrity.py` (these exercise the lab/adaptive guard edits). The full suite was not run.
Existing tests changed: `test_git_transport_flags…` (new flags; fake `config` reply) and `exp_fakes.FakeTransport.fetch` (new kwargs). Nothing else.

## D_run3 (`build/v04x/D_run3/`, store git-ignored, on disk)
`a5_real_proof.py` / `.json`, `pass/`, `failpath/`. Real fetches: 2 requests per experiment. STOP → rerun → `hive resume` → restart → replay: 0 network, 0 model, same receipt, consumption unchanged. `ooda verify --manifest`: **ok true, anchored true** for both. A weakened manifest is **not anchored**. A hostile repo config is refused with 0 calls. A forged copy fails. The D_run2 store copy still verifies.
Real fetched bytes (pack files): country-list 5870 → **2751**, failpath 4346 → **2967**. Objects 6/5 → 3/3. Net calls 1 → 2.
Caveat: D_run3 `verify` fails if `experiment_verify.py` or `experiment_tool.py` bytes change (by design).

Est. tokens (not metered): cache-read ~5M, uncached input ~0.15M, output ~0.04M. Price unknown. One slip: `--basetemp` wiped a backup dir, so the edits were re-applied from a script; the final tests passed.
