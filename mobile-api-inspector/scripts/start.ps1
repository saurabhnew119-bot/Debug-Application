$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
$node = (Get-Command node -ErrorAction Stop).Source
$frontendDir = Join-Path $repoRoot 'frontend'
$viteEntry = Join-Path $frontendDir 'node_modules\vite\bin\vite.js'
$processDir = Join-Path $repoRoot 'data\processes'

if (-not (Test-Path $venvPython)) {
    throw 'Virtual environment missing. Run .\scripts\setup.ps1 first.'
}
if (-not (Test-Path $viteEntry)) {
    throw 'Frontend dependencies missing. Run .\scripts\setup.ps1 first.'
}

New-Item -ItemType Directory -Force -Path $processDir | Out-Null
$backend = Start-Process -FilePath $venvPython -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory (Join-Path $repoRoot 'backend') -PassThru
$frontend = Start-Process -FilePath $node -ArgumentList ('"' + $viteEntry + '"'), '--host', '127.0.0.1', '--port', '5173' -WorkingDirectory $frontendDir -PassThru
@{ backend_pid = $backend.Id; frontend_pid = $frontend.Id } |
    ConvertTo-Json |
    Set-Content -Path (Join-Path $processDir 'dashboard.json') -Encoding UTF8

$apiReady = $false
$frontendReady = $false
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    if ($backend.HasExited -or $frontend.HasExited) {
        throw 'A dashboard process exited during startup. Run .\scripts\stop.ps1 and inspect the error.'
    }
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2
        if ($health.status -eq 'ok') { $apiReady = $true }
        $page = Invoke-WebRequest -Uri 'http://127.0.0.1:5173' -TimeoutSec 2 -UseBasicParsing
        if ($page.StatusCode -eq 200) { $frontendReady = $true }
    } catch {
        Start-Sleep -Milliseconds 500
    }
    if ($apiReady -and $frontendReady) { break }
}
if (-not $apiReady -or -not $frontendReady) {
    throw "Dashboard readiness check failed (API=$apiReady, frontend=$frontendReady). Check the process record at $processDir."
}

Write-Host 'Dashboard: http://127.0.0.1:5173'
Write-Host 'Backend API docs: http://127.0.0.1:8000/docs'
$addresses = (Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/network' -TimeoutSec 3).addresses -join ', '
Write-Host "PC private LAN address(es) for the iPhone proxy: $addresses (port 8080 by default)"
Write-Host 'The proxy is stopped initially. Start it from the dashboard after selecting a session and private LAN address.'
