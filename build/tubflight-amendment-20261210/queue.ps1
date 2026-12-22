# Matched trials b3 (adaptive) then b4 (fixed control), after b2 ends, each only on a quiet box (amendment §6; PLAN.md GPU queue).
# Started detached via WMI; log: queue.log next to this file. Stop: kill this powershell by its own pid (in queue.log).
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $here 'queue.log'
$py = 'C:\Users\ianmy\AppData\Local\Programs\Python\Python311\python.exe'
$drv = 'C:\hive-work\cmp\scripts\project_run.py'
$tasks = 'D:\hive-work\tasks'
$coord = 'D:\myr5-work\modly-coordination.ndjson'
function Log($m) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date).ToUniversalTime().ToString('s'), $m) -Encoding utf8 }
function Coord($action, $detail) {
  $entry = [ordered]@{
    ts     = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    writer = 'Claude hive-tubflight-queue'
    action = $action
    detail = $detail
  } | ConvertTo-Json -Compress
  Add-Content -Path $coord -Encoding utf8 -Value $entry
}
function Wait-Quiet {
  # quiet = CPU < 60% for 5 one-minute samples in a row (idle leftover headless Chrome windows are logged, not blocking)
  $ok = 0; $said = $false
  while ($ok -lt 5) {
    $chrome = @(Get-Process chrome-headless-shell -ErrorAction SilentlyContinue).Count
    $cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
    if ($cpu -lt 60) { $ok++ } else { $ok = 0; if (-not $said) { Log "waiting for a quiet box (cpu $cpu%, headless chrome $chrome)"; $said = $true } }
    Start-Sleep -Seconds 60
  }
  Log "box quiet for 5 min"
}
function Run-Trial($stamp, $extra) {
  Wait-Quiet
  Coord 'job-start' "HIVE Tub Flight $stamp on local gpt-oss-20b (already loaded), up to 30 iterations"
  Log "start $stamp $extra"
  $out = Join-Path $tasks "tub-flight-recreation-$stamp.out.log"
  & cmd /c "`"$py`" $drv --project tub-flight --run-type recreation --stamp $stamp --deadline-s 2400 $extra >> `"$out`" 2>&1"
  Log "end $stamp exit $LASTEXITCODE"
  Coord 'job-done' "HIVE Tub Flight $stamp ended (exit $LASTEXITCODE)"
}
Log "queue pid ${PID}: waiting for b2 to end"
$b2 = Join-Path $tasks 'tub-flight-recreation-20261209-b2\state.json'
$b2MaxWaitS = 14400
$b2Deadline = (Get-Date).ToUniversalTime().AddSeconds($b2MaxWaitS)
$b2State = $null
while ($true) {
  try {
    $b2Data = Get-Content $b2 -Raw -ErrorAction Stop | ConvertFrom-Json
  } catch {
    Log "b2 state unreadable: $($_.Exception.Message)"
    exit 1
  }
  $b2State = $b2Data.state
  if ($b2State -ne 'running') { break }
  if ($b2Data.PSObject.Properties['pid'] -and $b2Data.pid -and -not (Get-Process -Id ([int]$b2Data.pid) -ErrorAction SilentlyContinue)) {
    Log "b2 process $($b2Data.pid) is no longer alive while state is '$b2State'"
    $b2State = 'stale-dead-process'
    break
  }
  if ((Get-Date).ToUniversalTime() -ge $b2Deadline) {
    Log "b2 wait timed out after ${b2MaxWaitS}s (last state: $b2State)"
    exit 1
  }
  Start-Sleep -Seconds 120
}
Log ("b2 ended: $b2State")
Run-Trial '20261210-b3' '--policy adaptive'
Run-Trial '20261210-b4' '--policy fixed --max-invocations 30 --max-stall 30'
Log 'queue done'
