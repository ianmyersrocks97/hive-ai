param([string]$Label,[string]$Method,[switch]$Quit,[int]$TimeoutS=600,[string]$Out)
$ErrorActionPreference='Stop'
$root='C:\hive-work\p07-apps\unity'; $exe='C:\Users\ianmy\Unity\Hub\Editor\6000.6.8f1\Editor\Unity.exe'
$proj="$root\stage\UnityProject"; $log="$root\logs\$Label.log"; if(-not $Out){$Out="$root\trace\$Label"}
New-Item -ItemType Directory -Force $Out | Out-Null
$tmp="C:\hive-work\p07-apps\tmp\unity-p07"; New-Item -ItemType Directory -Force $tmp | Out-Null
function Sz($p){ if(Test-Path $p){ (Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum } else {0} }
$dirs=@('C:\Users\ianmy\AppData\Local\Unity','C:\Users\ianmy\AppData\Roaming\Unity','C:\ProgramData\Unity')
$before=@{}; foreach($d in $dirs){$before[$d]=Sz $d}; $before['stage']=Sz $root; $before['tmp']=Sz $tmp; $freeB=(Get-PSDrive C).Free
$ua=@('-batchmode','-force-d3d11','-projectPath',$proj,'-logFile',$log,'-executeMethod',$Method,'-p07-run',$Out,'--program','--session',"$root\session")
if($Quit){$ua+='-quit'}
$env:TEMP=$tmp; $env:TMP=$tmp; $env:BESTIARY_DATA_DIR="$root\data"
$t0=Get-Date
$p=Start-Process -FilePath $exe -ArgumentList $ua -WindowStyle Hidden -PassThru
$seen=@{}; $dead=$false
while(-not $p.HasExited -and ((Get-Date)-$t0).TotalSeconds -lt $TimeoutS){
  $all=Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name,CommandLine -ErrorAction SilentlyContinue
  $set=@{$p.Id=$true}; $grew=$true
  while($grew){$grew=$false; foreach($q in $all){ if($set.ContainsKey([int]$q.ParentProcessId) -and -not $set.ContainsKey([int]$q.ProcessId)){$set[[int]$q.ProcessId]=$true;$grew=$true} } }
  foreach($q in $all){ if($set.ContainsKey([int]$q.ProcessId) -and -not $seen.ContainsKey([int]$q.ProcessId)){ $seen[[int]$q.ProcessId]=$q.Name } }
  Start-Sleep -Seconds 2
}
if(-not $p.HasExited){ $dead=$true; Stop-Process -Id $p.Id -Force }  # only OUR launched editor pid
$p.WaitForExit(); $t1=Get-Date
Start-Sleep -Seconds 3
$alive=@(); foreach($k in $seen.Keys){ $q=Get-Process -Id $k -ErrorAction SilentlyContinue; if($q -and $q.ProcessName -eq $seen[$k].Replace('.exe','')){$alive+="$k $($seen[$k])"} }
$after=@{}; foreach($d in $dirs){$after[$d]=Sz $d}; $after['stage']=Sz $root; $after['tmp']=Sz $tmp
$res=[ordered]@{label=$Label;method=$Method;exe=$exe;args=$ua;env=@{TEMP=$tmp;TMP=$tmp;BESTIARY_DATA_DIR="$root\data"};editorPid=$p.Id;exit=$p.ExitCode;timedOutKilled=$dead;start=$t0.ToString('o');end=$t1.ToString('o');seconds=[math]::Round(($t1-$t0).TotalSeconds,1);ownedProcessesSeen=($seen.GetEnumerator()|%{"$($_.Key) $($_.Value)"});ownedStillAliveAfter=$alive;bytesBefore=$before;bytesAfter=$after;cFreeBefore=$freeB;cFreeAfter=(Get-PSDrive C).Free}
$res | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 "$root\evidence\run-$Label.json"
$res | ConvertTo-Json -Depth 5
