<#
Registers (or removes) the Windows Task Scheduler entry for the HIVE durable supervisor.
The task uses the campaign launcher and canonical c5d store (override with -Launcher/-Store, e.g. for the Gate P1 store).
Logon plus a daily retry trigger (every -RetryMinutes minutes) is the watchdog: a supervisor that exits or is killed is started again
by the next retry tick (the launcher exits 0, so Task Scheduler "restart on failure" alone never fires for a kill; it is set as well).
-AtStartup adds a boot trigger and runs the task as S4U (no stored password, runs whether or not anyone is logged on), so a reboot
resumes the queue without a logon. Registering an AtStartup task needs an ELEVATED prompt. The launched process gets HIVE_STARTED_BY=scheduler,
which tells the run ledger the restart was automatic, not a human touch.
The supervisor itself owns queue recovery, STOP, singleton ownership, and cumulative resource limits.
Registration does not start the task or prove the model prerequisite is ready.

Gate P1 (one elevated command, run by the founder; gate_p1.py prepare prints it with the right paths):
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Register-HiveSupervisor.ps1 -Register -AtStartup `
    -TaskName HIVE-supervisor-gate-p1 -Launcher <store>\gate_p1\run-supervisor-gate.cmd -Store <store>
Remove it afterwards with:  ... -Unregister -TaskName HIVE-supervisor-gate-p1
#>
[CmdletBinding()]
param(
    [switch]$Register,
    [switch]$Unregister,
    [switch]$AtStartup,
    [string]$TaskName = 'HIVE-supervisor-c5d',
    [string]$Launcher,   # default resolved below: $PSScriptRoot is empty inside a param default on Windows PowerShell 5.1
    [string]$Store = 'C:\hive-work\demo\c5d',
    [ValidateRange(1, 60)][int]$RetryMinutes = 2
)
$ErrorActionPreference = 'Stop'
if (-not $Launcher) { $Launcher = Join-Path (Split-Path -Parent $PSScriptRoot) 'build\campaign-5d\ops\run-supervisor.cmd' }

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
$required = @('C:\hive-work\cmp', 'C:\hive-work\cmp\src', $Store, 'supervisor run')
$missing = @($required | Where-Object { $launcherText -notlike "*$_*" })
if ($missing.Count) { throw "launcher does not target the canonical HIVE runtime/store; missing: $($missing -join ', ')" }
$who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$triggerText = if ($AtStartup) { 'at startup (S4U), at logon' } else { 'at logon' }

if (-not $Register) {
    "NOT REGISTERED: validated launcher for $who; would run $triggerText and retry every $RetryMinutes minutes (restart-on-failure every 1 minute)."
    "Prerequisite still to verify before unattended work: LM Studio on 127.0.0.1:1234 with openai/gpt-oss-20b loaded."
    "A dry run does not register or start the supervisor."
    return
}

if ($AtStartup) {
    $admin = ([System.Security.Principal.WindowsPrincipal][System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) { throw '-AtStartup needs an elevated (Run as administrator) prompt.' }
}

$quotedLauncher = $Launcher.Replace("'", "''")
# HIVE_STARTED_BY marks every scheduler start as automatic (not a human touch) in the intervention log.
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -Command `"`$env:HIVE_STARTED_BY='scheduler'; & '$quotedLauncher'`""
$daily = New-ScheduledTaskTrigger -Daily -At '00:00'
# The Daily parameter set has no repetition flags; assign the CIM repetition object.
$daily.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes $RetryMinutes) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
$triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $who),
    $daily
)
if ($AtStartup) {
    $boot = New-ScheduledTaskTrigger -AtStartup
    $boot.Delay = 'PT30S'   # let the disk and services settle after boot
    $triggers += $boot
}
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# S4U: runs with or without a logon and stores no password; Interactive (the original behaviour) only runs while the user is logged on.
$logon = if ($AtStartup) { 'S4U' } else { 'Interactive' }
$principal = New-ScheduledTaskPrincipal -UserId $who -LogonType $logon -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Description "HIVE durable supervisor ($Store); launcher uses the queue, STOP, singleton lease and cumulative limits" -Force | Out-Null
"REGISTERED: $TaskName for $who ($logon), triggers: $triggerText, retry every $RetryMinutes min. Task is not started by this command."
"Prerequisite to verify before queued model work: LM Studio on 127.0.0.1:1234 with openai/gpt-oss-20b loaded."
