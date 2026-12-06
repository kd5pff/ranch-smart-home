<#
  Copy the v2 sound set onto the DY-SV17F's USB flash drive IN NUMERIC ORDER.

  Why: in UART "play specified track N" mode the DY-SV17F plays the N-th file
  in storage (FAT directory) order, not by file name. Windows Explorer copies a
  multi-file selection in no guaranteed order, so this script copies one file
  at a time, 00001.mp3 first, onto an EMPTY drive, then verifies each hash.

  Usage (module unplugged from the D1, its micro-USB plugged into the PC):
    1. Copy anything already on the module drive to a safe folder.
    2. Quick-format the module drive (Explorer > right-click > Format, FAT).
    3. powershell -ExecutionPolicy Bypass -File .\copy-to-module.ps1 -Drive E
  Nothing is deleted or formatted by this script; it stops if the drive is not empty.
#>
param([Parameter(Mandatory=$true)][string]$Drive)
$ErrorActionPreference = 'Stop'
$Drive = $Drive.TrimEnd(':','\') + ':'
$vol = Get-Volume -DriveLetter $Drive.TrimEnd(':') -ErrorAction Stop
if ($vol.DriveType -ne 'Removable') { throw "$Drive is $($vol.DriveType), not a removable drive. Wrong letter?" }
if ($vol.Size -gt 64MB) { throw "$Drive is $([math]::Round($vol.Size/1MB)) MB; the DY-SV17F flash is ~4 MB. Wrong drive?" }
$existing = Get-ChildItem "$Drive\" -Force -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch '^(System Volume Information)$' }
if ($existing) {
  Write-Host "Drive $Drive is not empty:" -ForegroundColor Yellow
  $existing | Format-Table Name, Length -AutoSize | Out-String | Write-Host
  throw "Back these up, quick-format $Drive (FAT), then run again."
}
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$files = Get-ChildItem $src -Filter '?????.mp3' | Where-Object { $_.Name -match '^\d{5}\.mp3$' } | Sort-Object Name
$need = ($files | Measure-Object Length -Sum).Sum
if ($need -gt $vol.SizeRemaining) { throw "Need $need bytes, only $($vol.SizeRemaining) free." }
foreach ($f in $files) {
  Copy-Item $f.FullName "$Drive\$($f.Name)"
  [IO.File]::Open("$Drive\$($f.Name)", 'Open', 'Read').Close()
  $a = (Get-FileHash $f.FullName -Algorithm MD5).Hash
  $b = (Get-FileHash "$Drive\$($f.Name)" -Algorithm MD5).Hash
  if ($a -ne $b) { throw "Hash mismatch on $($f.Name)" }
  Write-Host ("copied {0}  {1,8} bytes  ok" -f $f.Name, $f.Length)
}
Write-Host "`nDone: $($files.Count) files, $need bytes. Free left: $((Get-Volume -DriveLetter $Drive.TrimEnd(':')).SizeRemaining) bytes."
Write-Host "Eject the drive in Windows before unplugging the module." -ForegroundColor Green
