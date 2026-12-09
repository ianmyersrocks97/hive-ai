# HIVE pressure runner handoff

Checkout: `C:/hive-work/cmp`, branch `build/prototype`, source `e6c19f1a42b60c3a7423d91f0c09c69f838139cf`.

The runner at `scripts/hive_pressure_campaign.py` prepares small isolated site
inputs and contracts. With `--source DIR`, it snapshots only that caller-named
site directory once, omitting hidden paths the site tools already ignore and
enforcing the same 128 MiB / 4096 file ceiling. It records `data_origin` as
`real source snapshot`, with per-file hashes. It does not copy sibling or other
directories. It has no execution default. Its live path invokes
the existing `python -m hive --store ... work submit`, `work run --job`,
`work inspect`, and `work status JOB` commands. Submit may cause the existing
supervisor to claim a job, so the runner treats `work run` as a request to enter
the normal path, then polls `work status JOB` every second until the observed
state is `VERIFIED` or `BLOCKED`. The per-job `--job-timeout-s` defaults to
1800 seconds; timeout receipts remain nonterminal and are not marked complete.
The `--refresh` action reads IDs from `submission.json` and uses status/inspect
only, writing to a new refresh subdirectory without resubmission or execution.
It does not start a supervisor, service, model, or second store. The ordinary and preview cases use existing
deterministic `site.audit` / `site.preview` actions and default to omitting `composition`, so
the prepared workload requests no model inference or additional paid service.

To get the first ordinary real HIVE job running promptly, from PowerShell:

```powershell
Set-Location C:/hive-work/cmp
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
python scripts/hive_pressure_campaign.py prepare --out build/engine-20261204/pressure-first --source D:/HIVE-operator-inputs/mom-site/0b3854a/coach-setup
python scripts/hive_pressure_campaign.py run --out build/engine-20261204/pressure-first --store C:/hive-work/demo/c5d --case ordinary --submit --execute
```

Only the supplied source root is snapshotted. If desired, pass
`--composition local-replay`: the real-source `ordinary` job uses local
composition, then the independent generated `preview` fixture uses replay with
the same ordered capability family. This exercises procedure reuse on a
different input; it requests local inference for the first job and must only be
selected when the parent intends that usage. `--composition local` opts both
valid cases into local inference; `replay` opts both into replay; `none` keeps
the default deterministic tools path.

The run command queues the ordinary job, submits its byte-identical duplicate
to check idempotence, and then drives that single job through the normal HIVE
CLI. The job audits local HTML/CSS references and packages a small public-file
ZIP. It should take well under ten minutes because these are local deterministic
tools; no model is needed. `evidence/ordinary.job.json` and
`evidence/events.jsonl` hold the observed result, attempts, verifier outcomes,
timestamps, hashes, and usage. The runner stores only selected job inspections
and does not dump the rest of the canonical store into its evidence.

For the mixed pressure batch, use a fresh `--out` directory, omit `--case`, and
run `--submit --execute`. All selected jobs are submitted before the wait loop.
The batch includes a one-step page-only audit over linked CSS; the genuine
independent observer should reject it because it lacks CSS URL coverage. That
is a real verifier rejection from an incomplete but plausible artifact, not a
fabricated model result. Invalid JSON and an unknown capability are also sent
through ordinary `work submit` and recorded as expected admission failures.

To create a queued batch and execute it later, call `run ... --submit` first,
then call the same command with `--execute` and the same output/store/case
selection. The runner records submitted IDs in `submission.json`. It refuses
input/output overlap with the canonical store. It does not set campaign token,
dispatch, or duration budgets; the parent controls when the finite run begins
and ends. Per-command timeout is a watchdog only and defaults to 1800 seconds.
Saved workflow names include the sanitized round ID so later campaigns cannot
collide with earlier verified definitions. The CLI command watchdog
`--timeout-s` also defaults to 1800 seconds; this is separate from total
per-job waiting time.

These commands were not run by the worker. The canonical `C:/hive-work/demo/c5d`
store, active supervisor, resident model, and published site were left untouched.
