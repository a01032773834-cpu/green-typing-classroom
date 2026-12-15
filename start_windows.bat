@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  set "PY=py -3"
) else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python 3 is required. Install Python 3 and try again.
    pause
    exit /b 1
  )
  set "PY=python"
)
if not defined PORT set "PORT=8000"
%PY% -c "import flask, waitress" >nul 2>nul
if errorlevel 1 echo Flask or Waitress not installed. Starting offline local fallback. Optional: %PY% -m pip install -r requirements.txt
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://localhost:%PORT%"
%PY% app.py
pause
