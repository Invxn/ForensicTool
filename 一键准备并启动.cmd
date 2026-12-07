@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -WithMediaInference
if errorlevel 1 goto failed
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup failed. See the error above. Python 3.12 x64 and initial internet access are required.
pause
exit /b 1
