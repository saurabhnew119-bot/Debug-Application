@echo off
setlocal
rem One-off: renames mobile-api-inspector to mobile-application-inspector and rebuilds the Python
rem environment (.venv stores absolute paths, so it breaks when its folder is renamed).
rem Close VS Code (or at least this folder) and any run.cmd windows before running it.
set "HERE=%~dp0"
set "OLD=%HERE%mobile-api-inspector"
set "NEW=%HERE%mobile-application-inspector"

if exist "%NEW%" (
  echo "%NEW%" already exists. Nothing renamed.
  goto end
)
if not exist "%OLD%" (
  echo "%OLD%" was not found. Nothing to do.
  goto end
)

ren "%OLD%" "mobile-application-inspector"
if errorlevel 1 (
  echo.
  echo Rename failed: a program still has files open in the folder.
  echo Close VS Code and any Mobile Application Inspector windows, then run this again.
  goto end
)
echo Folder renamed.

echo Rebuilding the Python environment (needs internet; takes a few minutes)...
python -m venv --clear "%NEW%\.venv"
if errorlevel 1 goto venv_failed
"%NEW%\.venv\Scripts\python.exe" -m pip install -r "%NEW%\backend\requirements.txt"
if errorlevel 1 goto venv_failed
echo.
echo Done. Start the app with "%NEW%\run.cmd".
goto end

:venv_failed
echo.
echo The folder was renamed, but rebuilding .venv failed. Double-click "%NEW%\run.cmd";
echo it recreates the environment and installs dependencies automatically.

:end
pause
