# Regenerates C:\OfflineKit\INDEX.md
$K='C:\OfflineKit'; $log="$K\zim-download.log"
$L= if(Test-Path $log){Get-Content $log}else{@()}
function GB($b){ '{0:N2} GB' -f ($b/1GB) }
$o=@("# Offline Kit Index","Updated: $(Get-Date -f 'yyyy-MM-dd HH:mm')","","## AI models (Ollama)")
$mf="$env:USERPROFILE\.ollama\models\manifests\registry.ollama.ai\library"
if(Test-Path $mf){ Get-ChildItem $mf -Directory | % { $n=$_.Name; Get-ChildItem $_.FullName -File | % { $o+="- ${n}:$($_.Name)" } } }
$o+="","## Apps"
$o+="- Kiwix Desktop (portable): kiwix-desktop\kiwix-desktop.exe"
$o+="- Kiwix tools (kiwix-serve, port 8090): kiwix-tools\"
$o+="- Open WebUI setup: openwebui\"
Get-ChildItem "$K\installers" -File -ea 0 | % { $o+="- Installer: $($_.Name) ($(GB $_.Length))" }
$o+="","## Kiwix libraries (zim\)","","| File | Size | Status |","|---|---|---|"
$tot=0
Get-ChildItem "$K\zim" -File -ea 0 | sort Name | % { $n=$_.Name
  $st= if($L -match [regex]::Escape("DONE $n")){'complete'} elseif($L -match [regex]::Escape("start $n")){'DOWNLOADING (partial)'} else {'present'}
  if($n -like '*.part'){$st='partial'}; if($st -ne 'complete' -and $st -ne 'present'){}else{$tot+=$_.Length}
  $o+="| $n | $(GB $_.Length) | $st |" }
$o+="","Complete ZIM total: $(GB $tot)","","## Documents (docs\)"
Get-ChildItem "$K\docs" -Directory | sort Name | % { $o+="","### $($_.Name)"
  Get-ChildItem $_.FullName -File -Recurse | sort Name | % { $o+="- $($_.Name) ($('{0:N1} MB' -f ($_.Length/1MB)))" } }
Get-ChildItem "$K\docs" -File | % { $o+="- $($_.Name) ($('{0:N1} MB' -f ($_.Length/1MB)))" }
$o | Set-Content "$K\INDEX.md" -Encoding UTF8
if(Test-Path "$K\INDEX-notes.md"){ Get-Content "$K\INDEX-notes.md" | Add-Content "$K\INDEX.md" -Encoding UTF8 }

# --- Ranch wiki: rebuild "Ranch Offline Files" ZIM when docs\ or notes change (added 2026-11-07) ---
$rz = "$K\zim\ranch-files_en_all.zim"; $new = "$K\zim\ranch-files.zim.new"
$newest = (Get-ChildItem "$K\docs","$K\INDEX-notes.md","$K\README.txt" -Recurse -File -ea 0 | sort LastWriteTime -desc | select -First 1).LastWriteTime
if(-not (Test-Path $rz) -or $newest -gt (Get-Item $rz).LastWriteTime){
  Remove-Item "$new*" -Recurse -Force -ea 0
  & "$K\tools\zimbuild-venv\Scripts\python.exe" "$K\tools\build-ranch-files-zim.py" $new *> "$K\ranch-files-build.log"
  if($LASTEXITCODE -eq 0 -and (Test-Path $new)){
    Remove-Item "${new}_*" -Recurse -Force -ea 0
    Stop-Process -Name kiwix-serve -Force -ea 0; Start-Sleep 2
    Move-Item $new $rz -Force
    Start-Process wscript.exe "$K\start-kiwix-serve-hidden.vbs"
  }
}
