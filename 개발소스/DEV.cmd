@echo off
setlocal
pushd "%~dp0" || exit /b 2
set "DEV_PY=.venv\Scripts\python.exe"
if exist "runtime\python.exe" set "DEV_PY=runtime\python.exe"
if not exist "%DEV_PY%" (
  echo Create .venv and install requirements.txt first. See ..\R52.md.
  popd
  exit /b 2
)
"%DEV_PY%" -I -B -X utf8 "developer\dev.py" "%~1"
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
