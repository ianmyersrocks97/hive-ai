<#
 Registers (or removes) the Windows Task Scheduler entry that keeps the HIVE supervisor running unattended, using the SAME launcher the campaign already uses
 (build/campaign-5d/ops/run-supervisor.cmd -> `python -m hive --store <store> supervisor run`). The supervisor resumes from the durable queue; it refuses to start
 when another live supervisor holds the store (singleton lease), so a restart or an overlapping trigger never double-runs a job and never resubmits a completed one.
 Nothing is registered unless -Register is given. Remove with -Unregister.
#>
param([switch]$Register, [switch]$Unregister, [string]$TaskName = 'HIVE-supervisor-c5d',
      [string]$Launcher = (Join-Path (Split-Path -Parent $PSScriptRoot) 'build\campaign-5d\ops\run-supervisor.cmd'))
$ErrorActionPreference = 'Stop'
if ($Unregister) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false; "removed $TaskName"; return }
if (-not (Test-Path $Launcher)) { throw "launcher not found: $Launcher" }
if (-not $Register) { "dry run: would register '$TaskName' (at logon + every 10 min, one instance) running $Launcher. Use -Register."; return }
$act = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$Launcher`""
$trg = @((New-ScheduledTaskTrigger -AtLogOn), (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Days 5)))
$set = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Days 5) -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $act -Trigger $trg -Settings $set -Description 'HIVE durable supervisor (c5d); singleton lease prevents duplicates' | Out-Null
"registered $TaskName"
