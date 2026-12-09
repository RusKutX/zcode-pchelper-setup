@echo off
setlocal
if "%~1"=="" goto usage
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0.zcode\mcp\switch.ps1" "%~1"
if errorlevel 1 goto usage
exit /b 0
:usage
echo Usage: mcp.cmd docs^|web^|dev^|off
exit /b 1
