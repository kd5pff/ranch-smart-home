@echo off
set /p D=USB drive letter (e.g. E): 
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make-kit.ps1" -Target %D%:\ %*
pause
