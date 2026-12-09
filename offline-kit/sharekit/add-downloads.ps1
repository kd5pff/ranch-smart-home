$root='C:\OfflineKit'; $out=@()
foreach($l in Get-Content "$root\ShareKit\addlist.txt"){ if(-not $l.Trim()){continue}
 $p,$u=$l.Split('|',2); $f=Join-Path $root $p; New-Item -ItemType Directory -Force (Split-Path $f) | Out-Null
 if(-not (Test-Path $f) -or (Get-Item $f).Length -lt 2000){
  & curl.exe -sSL --retry 3 -A 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' -o $f $u 2>&1 | Out-Null }
 $code='missing'; if(Test-Path $f){ $b=[IO.File]::ReadAllBytes($f) | Select-Object -First 8; $h=-join ($b|%{[char]$_}); $sz=(Get-Item $f).Length
  $ok = switch -regex ($f){ '\.pdf$' {$h.StartsWith('%PDF')} '\.zim$' {$b[0] -eq 0x5A -and $b[1] -eq 0x49} '\.zip$' {$h.StartsWith('PK')} '\.pbf$' {$sz -gt 1e8} default {$sz -gt 2000} }
  if(-not $ok){ Remove-Item $f; $code="BAD($h)" } else {$code='OK'} }
 $out += '{0}  {1}  {2:N1}MB' -f $code,$p,($(if(Test-Path $f){(Get-Item $f).Length/1MB}else{0})) }
$out; 'FREE GB: ' + [math]::Round((Get-PSDrive C).Free/1GB,1)
