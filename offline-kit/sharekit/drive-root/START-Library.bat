@echo off
cd /d "%~dp0"
echo Starting offline library at http://localhost:8090  (close this window to stop)
start "" http://localhost:8090
"%~dp0kiwix-tools\kiwix-serve.exe" --port=8090 --address=127.0.0.1 "%~dp0zim\*.zim"
