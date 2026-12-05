# PREPARED ONLY. Root may execute AFTER the 85-minute run and queue drain,
# and after it has restored/verified Ornith through the normal lifecycle path.
# This file does not load/unload models, start services, or apply source patches.
$ErrorActionPreference = 'Stop'
$repo = 'C:/hive-work/cmp'
$python = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
$evidence = "$repo/build/engine-20261204/autonomous/maintenance-ornith-escalation"
$env:PYTHONPATH = "$repo/src"

# Evidence-only preflight: exact original job ID, single-field diff, current
# registered backend, and immutable checker/baseline hashes. No Store opens.
& $python "$evidence/prepare.py"
if ($LASTEXITCODE -ne 0) { throw 'Frozen contract/checker preflight failed' }

# Normal engine submission. This is the first canonical mutation in this file.
$raw = & $python -m hive --store C:/hive-work/demo/c5d work submit --contract "$evidence/ornith.contract.json"
if ($LASTEXITCODE -ne 0) { throw 'Source contract submission failed' }
$raw | Set-Content -Encoding utf8 "$evidence/ornith-submission.json"
$job = ($raw | ConvertFrom-Json).job_id
if (-not $job) { throw 'No job ID returned' }

# Let the existing supervisor process the job. Do not launch another service.
& $python -m hive --store C:/hive-work/demo/c5d work status $job
& $python -m hive --store C:/hive-work/demo/c5d work inspect $job

# If the supervisor is deliberately stopped, root can instead drive this exact
# job through the same normal engine (do not run concurrently with its owner):
# & $python -m hive --store C:/hive-work/demo/c5d work run --job $job
# After terminal outcome, retain status/inspect and all attempt/check receipts:
# & $python -m hive --store C:/hive-work/demo/c5d work status $job > "$evidence/ornith-terminal.json"
# & $python -m hive --store C:/hive-work/demo/c5d work inspect $job > "$evidence/ornith-inspect.json"
# Independently re-open the real final candidate with the SAME fixed checker:
# & $python "$repo/build/engine-20261204/autonomous/check_maintenance_history_source.py" "C:/hive-jobs/$job/work"
