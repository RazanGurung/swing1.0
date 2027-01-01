@echo off
setlocal
cd /d "%~dp0" || exit /b 1
node scripts\launch.mjs
set "LAUNCH_STATUS=%ERRORLEVEL%"
if not "%LAUNCH_STATUS%"=="0" pause
exit /b %LAUNCH_STATUS%
