# Frozen independent acceptance protocol — not executed

Use `C:/hive-work/cmp` at the accepted freeze and canonical `C:/hive-work/demo/c5d`. The four contracts, independent verifier, and each public source file are bound by `freeze.json` SHA-256 `3bf36a076e877d740166ed57f475be6abf8996a3f52ff767b3b9f508b3eaf93f`. Recompute this exact hash independently and run the verifier's `--check-freeze` immediately before submission; stop on drift. No source contents were sent to a model during preparation. Prior exact-path record search found no hits, but held-out independence is not proven by that bounded search.

Cases: A (architecture, no-memory, creates a verified local procedure), B-memory and B-control (same mechanics source and objective, identical local Ornith backend, only `use_memory` differs), and C (unrelated Tub Flight preview, including `engine.mjs`). Use the existing work-order queue, observer, canonical store and resource gate. A must finish VERIFIED and have a retained update before pairing. After A, stop the existing supervisor cleanly; submit B-memory, C and B-control while stopped, then start a fresh supervisor and capture old/new PID+start identity and all job states. This exercises a real supervisor-process restart and a mixed queue; it is not a host reboot. C is tools-only; A and both B jobs use the actual local model, so these are not fixture or replay substitutions. Do not alter the live MOM site.

Commands for the coordinator after model admission and deliberate freeze (PowerShell; capture full stdout/logs in this folder, and use existing approved service launch path):

```powershell
Set-Location C:/hive-work/cmp
$env:PYTHONPATH='C:/hive-work/cmp/src'
$acceptDir='C:/hive-work/cmp/build/engine-20261204/autonomous/independent-acceptance'
(Get-FileHash "$acceptDir/freeze.json" -Algorithm SHA256).Hash
python "$acceptDir/verify.py" --check-freeze
python -m hive --store C:/hive-work/demo/c5d work submit --contract "$acceptDir/A.json"
# Let the existing supervisor complete A, then record its exact job ID and inspect:
python -m hive --store C:/hive-work/demo/c5d work inspect $aJob | Out-File -Encoding utf8 "$acceptDir/A-record.json"
python "$acceptDir/verify.py" --case A --job-record "$acceptDir/A-record.json"
# Verify retained_update exists and is sourced to A; record supervisor PID/start token.
python -m hive --store C:/hive-work/demo/c5d work pause
# Wait until no job is running, then stop and confirm old supervisor process exited:
python -m hive --store C:/hive-work/demo/c5d supervisor stop
# While stopped, submit all three jobs. Preserve each returned ID and receipt:
python -m hive --store C:/hive-work/demo/c5d work submit --contract "$acceptDir/B-memory.json"
python -m hive --store C:/hive-work/demo/c5d work submit --contract "$acceptDir/C.json"
python -m hive --store C:/hive-work/demo/c5d work submit --contract "$acceptDir/B-control.json"
python -m hive --store C:/hive-work/demo/c5d work resume
# Start the existing registered HIVE-supervisor-c5d task, confirm a new PID/start token,
# wait for all queued jobs to finish or block, then preserve records:
python -m hive --store C:/hive-work/demo/c5d work inspect $bMemoryJob | Out-File -Encoding utf8 "$acceptDir/B-memory-record.json"
python -m hive --store C:/hive-work/demo/c5d work inspect $cJob | Out-File -Encoding utf8 "$acceptDir/C-record.json"
python -m hive --store C:/hive-work/demo/c5d work inspect $bControlJob | Out-File -Encoding utf8 "$acceptDir/B-control-record.json"
python "$acceptDir/verify.py" --case B-memory --job-record "$acceptDir/B-memory-record.json"
python "$acceptDir/verify.py" --case C --job-record "$acceptDir/C-record.json"
python "$acceptDir/verify.py" --case B-control --job-record "$acceptDir/B-control-record.json"
```

The read-only independent verifier checks frozen source and contract bytes, job definition hash/content and VERIFIED state, parses every HTML reference independently against the audit JSON, checks audit input SHA, reopens ZIPs, rejects extra/duplicate paths and CRC failures, and compares every public byte. CSS URL coverage remains checked by the existing production observer; this independent script explicitly does not claim CSS validation. Record all rejections, failures, model calls/tokens, elapsed time, accepted attempts, observation refs and post-restart queue order; do not retry uncertain effects silently. Require B-memory's retrieved/cited procedure to point to A's verified episode to claim transfer; retrieval alone is not proven use. Compare against no-memory control with same source and backend, and report no demonstrated gain if A's procedure was not used or objective/efficiency did not improve. The paired sequence is fixed, not randomized or blinded; one pair cannot establish general improvement. Observers and the script establish output integrity, not visual site quality. No job or service has been started by this preparation.
