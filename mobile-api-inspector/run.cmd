@echo off
setlocal EnableExtensions EnableDelayedExpansion
set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
set "VITE=%ROOT%frontend\node_modules\vite\bin\vite.js"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "REQUIREMENTS=%ROOT%backend\requirements.txt"

if not exist "%PYTHON%" (
  set "PYTHON_BASE="
  for /f "delims=" %%P in ('where python 2^>nul') do if not defined PYTHON_BASE set "PYTHON_BASE=%%P"
  if not defined PYTHON_BASE (
    echo Python 3.12 or newer is required. Install Python, enable its PATH option, and run this launcher again.
    goto setup_error
  )
  "!PYTHON_BASE!" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
  if errorlevel 1 (
    echo Python 3.12 or newer is required. The Python found on PATH is too old.
    goto setup_error
  )
  echo Creating the project-local Python environment...
  "!PYTHON_BASE!" -m venv "%ROOT%.venv"
  if errorlevel 1 (
    echo Could not create the Python environment.
    goto setup_error
  )
)

"%PYTHON%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
if errorlevel 1 (
  echo The project's Python environment must use Python 3.12 or newer. Repair it using scripts\setup.ps1.
  goto setup_error
)

set "NODE="
for /f "delims=" %%P in ('where node 2^>nul') do if not defined NODE set "NODE=%%P"
if not defined NODE (
  echo Node.js 20 or newer is required. Install Node.js, enable its PATH option, and run this launcher again.
  goto setup_error
)
"%NODE%" -e "process.exit(Number(process.versions.node.split('.')[0]) >= 20 ? 0 : 1)"
if errorlevel 1 (
  echo Node.js 20 or newer is required. The Node.js found on PATH is too old.
  goto setup_error
)

set "NPM="
for /f "delims=" %%P in ('where npm.cmd 2^>nul') do if not defined NPM set "NPM=%%P"
if not defined NPM (
  echo npm.cmd was not found. Repair the Node.js installation and retry.
  goto setup_error
)

"%PYTHON%" -c "import fastapi, uvicorn, mitmproxy, sqlalchemy, jsonschema, pandas, openpyxl, psutil" >nul 2>nul
if errorlevel 1 (
  echo Installing backend dependencies into the project-local environment...
  "%PYTHON%" -m pip install -r "%REQUIREMENTS%"
  if errorlevel 1 (
    echo Backend dependency installation failed.
    goto setup_error
  )
)

if not exist "%VITE%" (
  echo Installing frontend dependencies from the lockfile...
  call "%NPM%" --prefix "%FRONTEND%" ci
  if errorlevel 1 (
    echo Frontend dependency installation failed.
    goto setup_error
  )
)

call :check_url http://127.0.0.1:8000/health
if not errorlevel 1 (
  echo A service is already responding on port 8000. Reusing it.
) else (
  start "Mobile Application Inspector Backend" /D "%BACKEND%" "%PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
)

call :check_url http://127.0.0.1:5173/
if not errorlevel 1 (
  echo A dashboard is already responding on port 5173. Reusing it.
) else (
  start "Mobile Application Inspector Dashboard" /D "%FRONTEND%" "%NODE%" "%VITE%" --host 127.0.0.1 --port 5173
)

set /a ATTEMPTS=0
:wait_ready
call :check_url http://127.0.0.1:8000/health
if errorlevel 1 goto wait_more
call :check_url http://127.0.0.1:5173/
if errorlevel 1 goto wait_more
echo.
echo Mobile Application Inspector is ready.
echo Dashboard: http://127.0.0.1:5173
echo API docs:  http://127.0.0.1:8000/docs
start "" http://127.0.0.1:5173/
exit /b 0

:setup_error
echo.
echo Setup or startup could not continue. No Windows security settings were changed.
pause
exit /b 1

:wait_more
set /a ATTEMPTS+=1
if %ATTEMPTS% GEQ 30 (
  echo Startup timed out. Check the backend and dashboard windows for errors.
  echo No execution policy or security settings were changed.
  pause
  exit /b 1
)
timeout /t 1 /nobreak >nul
goto wait_ready

:check_url
"%NODE%" -e "fetch(process.argv[1]).then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" "%~1"
exit /b %errorlevel%
