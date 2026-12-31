@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
"app\python\python.exe" -I -B -X utf8 "app\selfcheck.py"
set "rc=%errorlevel%"
echo.
if "%rc%"=="0" (echo Shiying offline check passed.) else (echo Check failed. Please see the error above.)
popd
pause
exit /b %rc%
