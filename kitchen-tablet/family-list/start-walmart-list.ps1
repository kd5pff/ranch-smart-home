# Idempotent starter for the family Walmart list.
# Starts the Python server hidden if port 8770 is not already listening.
$Root = $PSScriptRoot
$Port = 8770
$Logs = Join-Path $Root "logs"
$Data = Join-Path $Root "data"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
New-Item -ItemType Directory -Force -Path $Data | Out-Null

$listening = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -eq $Port }
if ($listening) {
    "Already listening on port $Port"
    exit 0
}

$p = Start-Process -FilePath "py" -ArgumentList @(
    "-3.12",
    "app.py",
    "--data", (Join-Path $Data "list.json"),
    "--port", "$Port",
    "--host", "0.0.0.0"
) -WorkingDirectory (Join-Path $Root "app") -RedirectStandardOutput (Join-Path $Logs "app.out.txt") -RedirectStandardError (Join-Path $Logs "app.err.txt") -WindowStyle Hidden -PassThru
$p.Id | Set-Content (Join-Path $Logs "app.pid")
"Started PID $($p.Id) on port $Port"
