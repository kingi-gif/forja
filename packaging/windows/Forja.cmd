@echo off
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%;%PYTHONPATH%"
if exist "%ROOT%python\pythonw.exe" (
  start "" "%ROOT%python\pythonw.exe" -m forja.launch %*
  goto :eof
)
if exist "%ROOT%python\python.exe" (
  "%ROOT%python\python.exe" -m forja.launch %*
  goto :eof
)
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 -m forja.launch %*
) else (
  python -m forja.launch %*
)
