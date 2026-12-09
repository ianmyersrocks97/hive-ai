# Operator workflow takeover — 2026-11-30

Target confirmed: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `63a32e28c14bfa0cb221628ed063bb8d8a8ec08f`.

Changed only `scripts/Register-HiveSupervisor.ps1`: dry run now clearly says NOT REGISTERED and names the exact LM Studio/model prerequisite; canonical launcher/store validation fails closed; registration binds the interactive user, uses logon plus daily 10-minute retries (avoiding the prior five-day expiry), ignores overlapping triggers, and removes idempotently. It does not start the task. Existing launcher remains unchanged and targets canonical `C:/hive-work/demo/c5d`.

Checks: PowerShell parser passed; dry-run output verified; invalid launcher rejected; `git diff --check` passed. Read-only `PYTHONPATH=src python -m hive --store C:/hive-work/demo/c5d work status/resources` confirmed durable queued jobs `sj-10b4b5a5cc5b` and `sj-206f16fc3b21` are `AWAITING_CHECK` / `PROVISIONAL`, both blocked on parent emulator/device visual receipts; 0 live/unknown leases; remaining calibration 425.811 active seconds and 10,128 combined new tokens.

Caveat: no task was registered/started and no model call made. The model prerequisite (LM Studio `openai/gpt-oss-20b` on `127.0.0.1:1234`) still needs live verification. Scheduler task execution/recovery remains for parent integration.
