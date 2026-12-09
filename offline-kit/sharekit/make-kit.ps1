<# Copies the current Offline Kit to a USB drive.  Usage: .\make-kit.ps1 -Target E:\ [-NoWikipedia] [-NoModels] [-WhatIf] #>
[CmdletBinding()] param([Parameter(Mandatory)][string]$Target,[switch]$NoWikipedia,[switch]$NoModels,[switch]$WhatIf)
$ErrorActionPreference='Stop'; $K='C:\OfflineKit'; $S=$PSScriptRoot
& "$S\update-index.ps1"
$log= if(Test-Path "$K\zim-download.log"){Get-Content "$K\zim-download.log"}else{@()}
function Busy($f){ try{ $s=[IO.File]::Open($f,'Open','Read','Read'); $s.Close(); $false }catch{ $true } }
# ZIM selection: skip *.part, files started-but-not-DONE in the log, locked files, and (optionally) full Wikipedia
$zims=@(); $skip=@()
Get-ChildItem "$K\zim" -File | % { $n=$_.Name
  if($n -notlike '*.zim'){ $skip+="$n (not a finished .zim)"; return }
  if(($log -match [regex]::Escape("start $n")) -and -not ($log -match [regex]::Escape("DONE $n"))){ $skip+="$n (still downloading)"; return }
  if(Busy $_.FullName){ $skip+="$n (in use / being written)"; return }
  if($NoWikipedia -and $n -like 'wikipedia_en_all*'){ $skip+="$n (-NoWikipedia)"; return }
  $zims+=$_ }
$mdir="$env:USERPROFILE\.ollama\models"
function Sz($p){ if(Test-Path $p){ (Get-ChildItem $p -Recurse -File | Measure-Object Length -Sum).Sum }else{0} }
$parts=[ordered]@{ 'Library (zim)'=($zims|Measure-Object Length -Sum).Sum; 'Docs'=Sz "$K\docs"; 'Kiwix apps'=(Sz "$K\kiwix-tools")+(Sz "$K\kiwix-desktop"); 'Installers'=Sz "$K\installers"; 'Open WebUI scripts'=Sz "$K\openwebui" }
if(-not $NoModels){ $parts['AI models']=Sz $mdir }
$total=($parts.Values|Measure-Object -Sum).Sum
"`n=== Offline Kit -> $Target ==="; $parts.GetEnumerator() | % { '{0,-20} {1,8:N2} GB' -f $_.Key,($_.Value/1GB) }
'{0,-20} {1,8:N2} GB' -f 'TOTAL',($total/1GB)
if($skip){ "Skipped:"; $skip | % { "  - $_" } }
$root=[IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $Target -ea SilentlyContinue).Path); if(-not $root){$root=[IO.Path]::GetPathRoot($Target)}
$free=(Get-PSDrive ($root.Substring(0,1))).Free
'Target free space:   {0,8:N2} GB' -f ($free/1GB)
if($free -lt $total*1.02 -and -not $WhatIf){ throw "Not enough space on $root. Try -NoWikipedia and/or -NoModels." }
$L= if($WhatIf){'/L'}else{$null}
function RC($src,$dst,$extra){ $a=@($src,$dst)+$extra+@('/MIR','/R:1','/W:2','/NP','/NJH','/NFL','/NDL','/XF','*.part','*.tmp'); if($L){$a+=$L}; & robocopy @a | Select-Object -Last 6; if($LASTEXITCODE -ge 8){ Write-Warning "robocopy failed $src" } }
$T=$Target.TrimEnd('\')
if(-not $WhatIf){ New-Item -ItemType Directory -Force "$T\zim" | Out-Null }
# zim: copy only the selected files, mirror-delete stale ones
$names=$zims.Name; if($names){ RC "$K\zim" "$T\zim" (@($names)) } 
RC "$K\docs" "$T\docs" @(); RC "$K\kiwix-tools" "$T\kiwix-tools" @(); RC "$K\kiwix-desktop" "$T\kiwix-desktop" @()
RC "$K\installers" "$T\installers" @(); RC "$K\openwebui" "$T\openwebui" @()
if(-not $NoModels){ RC $mdir "$T\ollama-models" @() }
if(-not $WhatIf){ Copy-Item "$S\drive-root\*" "$T\" -Force; Copy-Item "$K\INDEX.md" "$T\INDEX.md" -Force; "Done. Kit written to $Target" } else { "(dry run - nothing copied)" }

