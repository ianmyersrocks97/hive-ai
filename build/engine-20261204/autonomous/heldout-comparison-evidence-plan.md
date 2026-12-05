# HIVE pressure and held-out comparison evidence plan

This plan describes how to read existing receipts and prepare a controlled
comparison. The report and comparison generator are offline tools. Contract
generation does not submit work or make model calls. A person controlling the
canonical campaign store must choose any later execution window.

## Refresh mixed-01

The original `mixed-01/evidence/` files are preserved as raw evidence. Its
ordinary job snapshot was captured while `RUNNING`, so `execution-complete.json`
must not be treated as proof that all selected jobs terminated. Once the parent
supervisor has completed those jobs, refresh the same IDs without resubmission:

```powershell
Set-Location C:/hive-work/cmp
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
python scripts/hive_pressure_campaign.py run --out build/engine-20261204/autonomous/mixed-01 --store C:/hive-work/demo/c5d --refresh
```

Refresh writes `evidence/refresh-<UTC timestamp>/` and runs `work status` and
`work inspect` only. A job still outside `VERIFIED` or `BLOCKED` at the 1800
second per-job timeout remains explicitly nonterminal.

## Read-only telemetry report

Aggregate saved snapshots only; no canonical SQLite store is opened:

```powershell
python scripts/hive_campaign_report.py --root build/engine-20261204/autonomous --out build/engine-20261204/autonomous/campaign-report.json
```

The JSON contains counts, observed durations and queue waits where start/end
timestamps support them, usage totals with cache reads/writes separate, and
memory telemetry samples. The sibling JSONL has one row per observed job.
Unknown fields stay null. Duration falls back to an observed run-command elapsed
time only when history timestamps are unavailable; active model time remains a
separate field. Nearest-rank p95 is labeled descriptive and unstable for fewer
than 20 jobs. Results combine only evidence under the selected root and should
be scoped to their listed input paths.

## Held-out memory comparison

First retain a training campaign with a real source snapshot and an ordinary
`VERIFIED` job. Prepare a second harness campaign from a different owned real
site snapshot with the same `site.audit` and `site.preview` capabilities. The
comparison generator removes fixed actions from both arms so the retained
route or ordinary action choice remains observable. It checks the family,
source hashes, and training receipt, then emits two contracts over the
held-out input:

```powershell
python scripts/hive_model_comparison.py --train-campaign build/engine-20261204/autonomous/train-01 --heldout-campaign build/engine-20261204/autonomous/heldout-01 --out build/engine-20261204/autonomous/comparison-01 --round-id comparison-01 --backend openai/gpt-oss-20b
```

The first arm enables memory and the second disables it; both use the same
registered local backend, held-out input, goal, action-free capabilities and
deterministic verifiers. Generated local contracts request `collect_stats`
so the normal local stats route can report provider usage. Run the memory arm
first, confirm it actually retrieved and used a verified same-family
procedure, and then run the no-memory arm. Keep each contract's
ordinary HIVE submission, inspect, event, verifier and usage receipts. Do not
claim transfer unless the runtime receipts show the memory retrieval and both
independent observers' outcomes. Submission-time model approval, resource
admission, and an active verified training recipe remain runtime requirements.

## Evidence interpretation

Preserve raw receipts. Compare only jobs with observed terminal states, record
source snapshot hashes and backend identity, and keep wall time, active time,
provider calls, input/output tokens, cache reads/writes, and sampled resource
peaks as distinct measures. A missing cache or memory sample is unknown, not
zero. Small samples can expose blockers and verify the path, but do not support
stable tail-latency or broad model-quality claims.
