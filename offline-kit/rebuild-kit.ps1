<#
.SYNOPSIS
  Rebuilds the offline prepper kit from manifest.json (no weights or library files live in the git repo).
.DESCRIPTION
  Downloads every manifest item that has a public source URL into -Target (resumable, SHA-256 verified,
  existing good files are skipped), copies the authored notes from this repo, and optionally pulls the
  Ollama models. Needs Windows PowerShell 5.1+ and curl.exe (built into Windows 10/11).
.PARAMETER Target      Kit root. Default C:\OfflineKit. For a USB drive use e.g. -Target E:\
.PARAMETER Models      Also run "ollama pull" for every model in the manifest (needs Ollama installed; models go to Ollama's own store, not -Target).
.PARAMETER NoWikipedia Skip the full English Wikipedia ZIM (about 53 GB).
.PARAMETER NoZim / NoDocs  Skip the ZIM libraries / the documents.
.PARAMETER MinFreeGB   Free-space floor on the target drive; an item is skipped if it would leave less than this. Default 10.
.PARAMETER Manifest    Path to manifest.json. Default: next to this script.
.PARAMETER CopyScripts Also copy the launch/maintenance scripts (scripts, sharekit, openwebui, tools) into -Target.
.PARAMETER WhatIf      Show what would be downloaded, change nothing.
.EXAMPLE
  .\rebuild-kit.ps1 -Target E:\ -NoWikipedia -MinFreeGB 20
  .\rebuild-kit.ps1 -Models
#>
[CmdletBinding()]
param(
  [string]$Target = 'C:\OfflineKit',
  [string]$Manifest = (Join-Path $PSScriptRoot 'manifest.json'),
  [switch]$Models, [switch]$NoWikipedia, [switch]$NoZim, [switch]$NoDocs, [switch]$CopyScripts, [switch]$WhatIf,
  [double]$MinFreeGB = 10
)
$ErrorActionPreference = 'Stop'
$UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
if (-not (Test-Path -LiteralPath $Manifest)) { throw "manifest not found: $Manifest" }
$m = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
$T = $Target.TrimEnd('\')
if (-not (Test-Path -LiteralPath $T)) { if ($WhatIf) { Write-Host "(would create $T)" } else { New-Item -ItemType Directory -Force $T | Out-Null } }
$root = [IO.Path]::GetPathRoot((Join-Path $T '.'))
function FreeGB { try { [math]::Round((New-Object IO.DriveInfo($root.Substring(0,1))).AvailableFreeSpace / 1GB, 2) } catch { 1e6 } }
$stat = @{ ok = 0; skipped = 0; failed = @(); lowspace = @(); nourl = @() }

function Get-Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower() }

function Fetch($item) {
  $rel = $item.path -replace '/', '\'
  $dest = Join-Path $T $rel
  $size = [int64]$item.size
  $label = $item.path
  $lic = [string]$item.license
  if ($lic -match 'personal, non-commercial use only|do NOT redistribute|redistribution unverified|verify before redistributing') {
    Write-Host "[license] $label is a local download only. $lic"
  }
  if (Test-Path -LiteralPath $dest) {
    $len = (Get-Item -LiteralPath $dest).Length
    if ($len -eq $size -and ($item.verify -eq $false -or (Get-Sha $dest) -eq $item.sha256)) { Write-Host "[skip] $label (already good)"; $stat.skipped++; return }
    if ($item.verify -eq $false -and $len -gt 0) { Write-Host "[skip] $label (exists; upstream changes over time, not verified)"; $stat.skipped++; return }
  }
  $part = "$dest.part"
  $have = if (Test-Path -LiteralPath $part) { (Get-Item -LiteralPath $part).Length } else { 0 }
  $need = [math]::Max($size - $have, 0)
  if ((FreeGB) - ($need / 1GB) -lt $MinFreeGB) { Write-Warning "[low space] $label needs $([math]::Round($need/1GB,2)) GB; floor is $MinFreeGB GB"; $stat.lowspace += $label; return }
  if ($WhatIf) { Write-Host "[would download] $label ($([math]::Round($size/1MB,1)) MB) <- $($item.url)"; return }
  New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
  for ($try = 1; $try -le 8; $try++) {
    Write-Host "[get] $label (try $try)"
    & curl.exe -L -C - --fail --retry 3 --retry-delay 10 --connect-timeout 30 --speed-limit 20000 --speed-time 120 -A $UA -sS -o $part $item.url
    $rc = $LASTEXITCODE
    if ($rc -eq 33 -or $rc -eq 36) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }   # server refused the resume range: start over
    if ($rc -eq 0 -and (Test-Path -LiteralPath $part)) {
      if ($item.verify -eq $false) {
        if ((Get-Item -LiteralPath $part).Length -gt 0) { Move-Item -LiteralPath $part $dest -Force; Write-Host "[ok, unverified: upstream changes] $label"; $stat.ok++; return }
      } else {
        $h = Get-Sha $part
        if ($h -eq $item.sha256) { Move-Item -LiteralPath $part $dest -Force; Write-Host "[ok] $label"; $stat.ok++; return }
        Write-Warning "sha256 mismatch for $label (got $h, expected $($item.sha256)); discarding"
        Remove-Item -LiteralPath $part -Force
        if ($try -ge 2) { break }   # upstream file probably changed or the site served a block page; do not loop forever
      }
    }
    Start-Sleep -Seconds 15
  }
  $stat.failed += $label
}

function Wanted($item) {
  if ($item.kind -eq 'in-repo') { return $true }
  if ($item.kind -ne 'download' -or -not $item.url) { return $false }
  if ($NoWikipedia -and ($item.path -like 'zim/wikipedia_en_all*')) { return $false }
  return $true
}

if (-not $NoZim) {
  foreach ($z in $m.zims) { if (Wanted $z) { Fetch $z } elseif ($z.kind -eq 'download' -and -not ($NoWikipedia -and $z.path -like 'zim/wikipedia_en_all*')) { $stat.nourl += $z.path } }
}
if (-not $NoDocs) {
  foreach ($d in $m.docs) {
    if ($d.kind -eq 'in-repo') {
      $src = Join-Path $PSScriptRoot ($d.repo_path -replace '/', '\')
      $dst = Join-Path $T ($d.path -replace '/', '\')
      if ($WhatIf) { Write-Host "[would copy] $($d.path)" } elseif (Test-Path -LiteralPath $src) { New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null; Copy-Item -LiteralPath $src $dst -Force; Write-Host "[copy] $($d.path)"; $stat.ok++ }
      continue
    }
    if (Wanted $d) { Fetch $d }
    elseif ($d.kind -eq 'generated') { $stat.nourl += "$($d.path)  (generated: $($d.source))" }
    else { $stat.nourl += "$($d.path)  (no public source URL recorded; $($d.license))" }
  }
}
if ($CopyScripts -and -not $WhatIf) {
  foreach ($d in 'scripts','sharekit','openwebui','tools') { $s = Join-Path $PSScriptRoot $d; if (Test-Path $s) { Copy-Item -LiteralPath $s (Join-Path $T $d) -Recurse -Force } }
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docs\KIT-README.txt'), (Join-Path $PSScriptRoot 'docs\INDEX-notes.md') (Join-Path $T '.') -Force -ErrorAction SilentlyContinue
  Write-Host "[copy] scripts, sharekit, openwebui, tools -> $T"
}
if ($Models) {
  if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Write-Warning "ollama not found on PATH; install it from https://ollama.com/download and rerun with -Models" }
  else {
    foreach ($mod in $m.models) {
      if ($WhatIf) { Write-Host "[would pull] $($mod.pull)"; continue }
      Write-Host "[ollama pull] $($mod.pull)"
      & ollama pull $mod.pull
      if ($LASTEXITCODE -ne 0) { $stat.failed += "model $($mod.pull)"; continue }
      # Digest mismatch is a warning. A failed pull is the only model error.
      # gemma3:4b in this manifest is the community build dhiltgen/gemma3:4b-it-q4_K_M-llamacpp,
      # so `ollama pull gemma3:4b` often will not match the recorded digest.
      if (-not $mod.digest) { Write-Warning "$($mod.pull): no digest in the manifest; not checking."; continue }
      $prefixLen = [int][Math]::Min(12, $mod.digest.Length)
      $prefix = $mod.digest.Substring(0, $prefixLen)
      $line = & ollama list | Select-String -Pattern ([regex]::Escape([string]$mod.pull)) | Select-Object -First 1
      if (-not $line) {
        Write-Warning "$($mod.pull): pull reported success but the name was not found in 'ollama list'."
      } elseif ($line.ToString() -notmatch [regex]::Escape($prefix)) {
        $extra = ''
        if ($mod.pull -eq 'gemma3:4b') {
          $extra = ' The manifest digest is the community build dhiltgen/gemma3:4b-it-q4_K_M-llamacpp, so ollama pull gemma3:4b often will not match.'
        }
        Write-Warning "$($mod.pull): digest differs from the manifest ($prefix). The registry copy may have changed.$extra Continuing."
      }
    }
  }
}
Write-Host ""
Write-Host "Done. ok/copied: $($stat.ok)  skipped(good): $($stat.skipped)  failed: $($stat.failed.Count)  low-space: $($stat.lowspace.Count)  need-manual: $($stat.nourl.Count)   Free on target: $(FreeGB) GB"
if ($stat.failed.Count)   { Write-Host "FAILED:";    $stat.failed   | ForEach-Object { "  $_" } }
if ($stat.lowspace.Count) { Write-Host "SKIPPED (free-space floor; rerun with a larger drive or lower -MinFreeGB):"; $stat.lowspace | ForEach-Object { "  $_" } }
if ($stat.nourl.Count)    { Write-Host "NOT DOWNLOADABLE from the manifest (generate or fetch by hand; see manifest.md):"; $stat.nourl | ForEach-Object { "  $_" } }
