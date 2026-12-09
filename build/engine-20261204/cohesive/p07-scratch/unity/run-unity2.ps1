param([string]$Label,[string]$Method,[switch]$Quit,[int]$TimeoutS=600)
# v2 (follow-up repair): ownership = (PID, CreationDate) token, never ancestry alone. A process is "owned" only if it was
# created at/after the launch instant AND its ParentProcessId chain leads to the launched editor pid AND the parent's
# CreationDate <= the child's CreationDate (defeats PID reuse). Stop-Process only on the editor token that still matches.
$ErrorActionPreference='Stop'
$root='C:\hive-work\p07-apps\unity'; $exe='C:\Users\ianmy\Unity\Hub\Editor\6000.6.8f1\Editor\Unity.exe'
$proj="$root\stage\UnityProject"; $log="$root\logs\$Label.log"; $Out="$root\trace\$Label"
if(Test-Path $Out){ throw "refusing to reuse existing output dir $Out (history preserved)" }
if(Test-Path $log){ throw "refusing to overwrite existing log $log (history preserved)" }
New-Item -ItemType Directory -Force $Out | Out-Null
$tmp="C:\hive-work\p07-apps\tmp\unity-p07"; New-Item -ItemType Directory -Force $tmp | Out-Null
function Sz($p){ if(Test-Path $p){ (Get-ChildItem $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum } else {0} }
$dirs=@('C:\Users\ianmy\AppData\Local\Unity','C:\Users\ianmy\AppData\Roaming\Unity','C:\ProgramData\Unity','C:\Users\ianmy\AppData\LocalLow\Unity')
$before=@{}; foreach($d in $dirs){$before[$d]=Sz $d}; $before['unity-root']=Sz $root; $before['tmp']=Sz $tmp; $freeB=(Get-PSDrive C).Free
$ua=@('-batchmode','-force-d3d11','-projectPath',$proj,'-logFile',$log,'-executeMethod',$Method,'-p07-run',$Out,'--program','--session',"$root\session")
if($Quit){$ua+='-quit'}
$env:TEMP=$tmp; $env:TMP=$tmp; $env:BESTIARY_DATA_DIR="$root\data"
$t0=Get-Date; $t0utc=$t0.ToUniversalTime()
$p=Start-Process -FilePath $exe -ArgumentList $ua -WindowStyle Hidden -PassThru
Start-Sleep -Milliseconds 300
$edCim=Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)"
$edToken="$($p.Id)|$($edCim.CreationDate.ToUniversalTime().ToString('o'))"
$owned=@{$edToken=$edCim.Name}; $dead=$false
function Scan{
  $all=Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name,CreationDate -ErrorAction SilentlyContinue
  $byPid=@{}; foreach($q in $all){$byPid[[int]$q.ProcessId]=$q}
  foreach($q in $all){
    if($q.CreationDate -lt $t0){continue}
    $cur=$q; $ok=$false
    for($i=0;$i -lt 12 -and $cur;$i++){
      $par=$byPid[[int]$cur.ParentProcessId]
      if(-not $par -or $par.CreationDate -gt $cur.CreationDate){break}
      if([int]$par.ProcessId -eq $p.Id -and $par.CreationDate.ToUniversalTime().ToString('o') -eq $edCim.CreationDate.ToUniversalTime().ToString('o')){$ok=$true;break}
      $cur=$par
    }
    if($ok){ $tok="$($q.ProcessId)|$($q.CreationDate.ToUniversalTime().ToString('o'))"; if(-not $owned.ContainsKey($tok)){$owned[$tok]=$q.Name} }
  }
}
while(-not $p.HasExited -and ((Get-Date)-$t0).TotalSeconds -lt $TimeoutS){ Scan; Start-Sleep -Seconds 2 }
if(-not $p.HasExited){
  $now=Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)" -ErrorAction SilentlyContinue
  if($now -and "$($now.ProcessId)|$($now.CreationDate.ToUniversalTime().ToString('o'))" -eq $edToken){ $dead=$true; Stop-Process -Id $p.Id -Force }
}
$p.WaitForExit(); $t1=Get-Date
Start-Sleep -Seconds 3
$alive=@()
foreach($k in $owned.Keys){ $pidv=[int]($k.Split('|')[0]); $c=Get-CimInstance Win32_Process -Filter "ProcessId=$pidv" -ErrorAction SilentlyContinue
  if($c -and "$($c.ProcessId)|$($c.CreationDate.ToUniversalTime().ToString('o'))" -eq $k){$alive+=$k} }
$after=@{}; foreach($d in $dirs){$after[$d]=Sz $d}; $after['unity-root']=Sz $root; $after['tmp']=Sz $tmp
$res=[ordered]@{schema='p07-unity-run-v2';label=$Label;method=$Method;exe=$exe;args=$ua;env=@{TEMP=$tmp;TMP=$tmp;BESTIARY_DATA_DIR="$root\data"};editorToken=$edToken;exit=$p.ExitCode;timedOutKilledEditorToken=$dead;launchUtc=$t0utc.ToString('o');endUtc=$t1.ToUniversalTime().ToString('o');seconds=[math]::Round(($t1-$t0).TotalSeconds,1);ownedProcessTokens=($owned.GetEnumerator()|%{"$($_.Key) $($_.Value)"});ownedStillAliveByToken=$alive;bytesBefore=$before;bytesAfter=$after;cFreeBefore=$freeB;cFreeAfter=(Get-PSDrive C).Free}
$res | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 "$root\evidence\run2-$Label.json"
$res | ConvertTo-Json -Depth 5
