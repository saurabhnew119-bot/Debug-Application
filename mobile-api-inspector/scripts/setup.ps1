$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
function Fail($message) { Write-Host "SETUP FAILED: $message" -ForegroundColor Red; exit 1 }

# 1. Runtime versions
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) { Fail 'Python 3.12+ was not found on PATH. Install it from python.org (tick "Add to PATH") and rerun.' }
$pythonVersion = & $pythonCmd.Source --version
if ($pythonVersion -notmatch 'Python 3\.(1[2-9]|[2-9][0-9])\.') { Fail "Python 3.12 or newer is required; found $pythonVersion." }

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) { Fail 'Node.js 20+ was not found on PATH. Install the LTS release from nodejs.org and rerun.' }
$nodeVersion = & $nodeCmd.Source --version
if ($nodeVersion -notmatch '^v(2[0-9]|[3-9][0-9])\.') { Fail "Node.js 20 or newer is required; found $nodeVersion." }
$npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npmCmd) { Fail 'npm.cmd was not found on PATH. Repair the Node.js installation and retry.' }
Write-Host "OK  $pythonVersion, Node.js $nodeVersion"

# 2-3. Python virtual environment and backend dependencies
$venvPath = Join-Path $repoRoot '.venv'
if (-not (Test-Path $venvPath)) { & $pythonCmd.Source -m venv $venvPath }
$pythonExe = Join-Path $venvPath 'Scripts\python.exe'
& $pythonExe -m pip install --upgrade pip
& $pythonExe -m pip install -r (Join-Path $repoRoot 'backend\requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'Backend dependency installation failed (see pip output above).' }

# 4. Frontend dependencies (exact versions from package-lock.json)
Push-Location (Join-Path $repoRoot 'frontend')
& $npmCmd.Source ci
$npmExit = $LASTEXITCODE
Pop-Location
if ($npmExit -ne 0) { Fail 'Frontend dependency installation failed (see npm output above).' }

# 5. Database
Push-Location (Join-Path $repoRoot 'backend')
& $pythonExe -c "from app.database import init_db; init_db(); print('OK  database initialised')"
$dbExit = $LASTEXITCODE
Pop-Location
if ($dbExit -ne 0) { Fail 'Database initialisation failed.' }

# 6. mitmproxy
$mitmdump = Join-Path $venvPath 'Scripts\mitmdump.exe'
if (-not (Test-Path $mitmdump)) { Fail "mitmdump.exe missing at $mitmdump; reinstall backend requirements." }
Write-Host "OK  $(& $mitmdump --version | Select-Object -First 1)"

# 7. Ports
foreach ($port in 8000, 5173, 8080) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) {
        $owner = (Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue).ProcessName
        Write-Warning "Port $port is already in use by $owner (PID $($listener.OwningProcess)). Stop it or pick another port."
    } else {
        Write-Host "OK  port $port is free"
    }
}

Write-Host ''
Write-Host 'Setup complete. Start with run.cmd or .\scripts\start.ps1' -ForegroundColor Green
