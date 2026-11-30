<#
Registers (or removes) the Windows Task Scheduler entry for the HIVE durable supervisor.
The task uses the campaign launcher and canonical c5d store. Logon plus a daily 10-minute
retry trigger provide recovery after restart or an exited supervisor. The supervisor itself
owns queue recovery, STOP, singleton ownership, and cumulative resource limits.
Registration does not start the task or prove the model prerequisite is ready.
#>
[CmdletBinding()]
param(
    [switch]$Register,
    [switch]$Unregister,
    [string]$TaskName = 'HIVE-supervisor-c5d',
    [string]$Launcher = (Join-Path (Split-Path -Parent $PSScriptRoot) 'build\campaign-5d\ops\run-supervisor.cmd')
)
$ErrorActionPreference = 'Stop'

if ($Register -and $Unregister) { throw 'Choose either -Register or -Unregister.' }
if ($Unregister) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) { "not registered: $TaskName"; return }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    "removed $TaskName"
    return
}

if (-not (Test-Path -LiteralPath $Launcher -PathType Leaf)) { throw "launcher not found: $Launcher" }
$launcherText = Get-Content -LiteralPath $Launcher -Raw
$required = @('C:\hive-work\cmp', 'C:\hive-work\cmp\src', 'C:\hive-work\demo\c5d', 'supervisor run')
$missing = @($required | Where-Object { $launcherText -notlike "*$_*" })
if ($missing.Count) { throw "launcher does not target the canonical HIVE runtime/store; missing: $($missing -join ', ')" }
$who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

if (-not $Register) {
    "NOT REGISTERED: validated launcher for $who; would run at logon and retry every 10 minutes."
    "Prerequisite still to verify before unattended work: LM Studio on 127.0.0.1:1234 with openai/gpt-oss-20b loaded."
    "A dry run does not register or start the supervisor."
    return
}

$quotedLauncher = $Launcher.Replace("'", "''")
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -Command `"& '$quotedLauncher'`""
$daily = New-ScheduledTaskTrigger -Daily -At '00:00'
# The Daily parameter set has no repetition flags; assign the CIM repetition object.
$daily.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
$triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $who),
    $daily
)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Description 'HIVE c5d durable supervisor; launcher uses canonical queue, STOP, singleton lease and cumulative limits' -Force | Out-Null
"REGISTERED: $TaskName for $who. Task is not started by this command."
"Prerequisite to verify before queued model work: LM Studio on 127.0.0.1:1234 with openai/gpt-oss-20b loaded."
