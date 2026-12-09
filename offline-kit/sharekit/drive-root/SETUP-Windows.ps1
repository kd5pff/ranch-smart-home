$K=$PSScriptRoot
Write-Host "== Offline Kit setup ==" -f Cyan
$inst="$K\installers\OllamaSetup.exe"
if(-not (Get-Command ollama -ea 0) -and -not (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")){
  if(Test-Path $inst){ Write-Host "Installing Ollama (AI engine)..."; Start-Process $inst -ArgumentList '/VERYSILENT','/NORESTART','/SUPPRESSMSGBOXES' -Wait } else { Write-Host "OllamaSetup.exe not on drive; skipping AI." } }
if(Test-Path "$K\ollama-models"){
  $dst="$env:USERPROFILE\.ollama\models"; Write-Host "Copying AI models to $dst (several GB, please wait)..."
  robocopy "$K\ollama-models" $dst /E /XO /NP /NFL /NDL /NJH | Select-Object -Last 4 }
$py=Get-Command python -ea 0
if($py -and (& python --version 2>$null) -and (Test-Path "$K\openwebui\setup_openwebui.py")){
  if((Read-Host "Python found. Install Open WebUI (chat in the browser, needs internet once)? y/N") -eq 'y'){ & python "$K\openwebui\setup_openwebui.py" } }
else { Write-Host "No Python: skip Open WebUI. Use START-Library.bat for the library, and for AI open a terminal and type:  ollama run llama3.1:8b" }
Write-Host "`nDone. Double-click START-Library.bat to open the offline library." -f Green
