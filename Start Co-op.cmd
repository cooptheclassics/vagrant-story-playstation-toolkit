@echo off
setlocal
pushd "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
  echo Install 64-bit Python 3.10 or newer and add python to PATH.
  pause
  popd
  exit /b 1
)
python play.py --setup
set "result=%ERRORLEVEL%"
if not "%result%"=="0" pause
popd
exit /b %result%
