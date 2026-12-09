$K='C:\OfflineKit'; $log="$K\zim-download.log"; $n='wikipedia_en_all_nopic_2026-06.zim'; $f="$K\zim\$n"
function W($m){ Add-Content $log "$(Get-Date -f 'MM/dd/yyyy HH:mm:ss') $m" -Encoding ASCII }
$urls='https://download.kiwix.org/zim/wikipedia/','https://mirror.download.kiwix.org/zim/wikipedia/'
for($t=1;$t -le 30;$t++){
  $u=$urls[($t-1)%2]+$n; W "start $n try $t via $u"
  $p=Start-Process curl.exe -ArgumentList '-sSL','-C','-','--retry','5','--retry-delay','20','--connect-timeout','30','--speed-limit','20000','--speed-time','120','-A','Mozilla/5.0','-o',$f,$u -PassThru -WindowStyle Hidden
  while(-not $p.HasExited){ Start-Sleep 30; if((Get-PSDrive C).Free -lt 25GB){ Stop-Process -Id $p.Id -Force; W "ABORT $n C: free below 25GB"; exit 1 } }
  $fs=[IO.File]::OpenRead($f); $b=New-Object byte[] 4; [void]$fs.Read($b,0,4); $fs.Close()
  if($p.ExitCode -eq 0 -and $b[0] -eq 0x5A -and (Get-Item $f).Length -gt 50GB){ W "DONE $n"; exit 0 }
  W "curl exit $($p.ExitCode) size $([math]::Round((Get-Item $f -ea 0).Length/1GB,2))GB; retrying"; Start-Sleep 60 }
W "GAVEUP $n"
