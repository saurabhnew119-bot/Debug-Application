$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$processFile = Join-Path $repoRoot 'data\processes\dashboard.json'

try {
    Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/v1/proxy/stop' -TimeoutSec 3 | Out-Null
} catch {
    Write-Host 'Local API was unavailable; no proxy stop request was sent.'
}

if (-not (Test-Path $processFile)) {
    Write-Host 'No dashboard process record was found.'
    return
}

$processes = Get-Content $processFile -Raw | ConvertFrom-Json
$expected = @(
    @{ id = [int]$processes.backend_pid; executable = Join-Path $repoRoot '.venv\Scripts\python.exe'; marker = 'app.main:app' },
    @{ id = [int]$processes.frontend_pid; executable = (Get-Command node -ErrorAction Stop).Source; marker = 'frontend\node_modules\vite\bin\vite.js' }
)
foreach ($entry in $expected) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($entry.id)" -ErrorAction SilentlyContinue
    if (-not $process) { continue }
    $sameExecutable = [string]::Equals($process.ExecutablePath, $entry.executable, [StringComparison]::OrdinalIgnoreCase)
    $sameCommand = $process.CommandLine -and $process.CommandLine.IndexOf($entry.marker, [StringComparison]::OrdinalIgnoreCase) -ge 0
    if ($sameExecutable -and $sameCommand) {
        Stop-Process -Id $entry.id
        Write-Host "Stopped project process $($entry.id)."
    } else {
        Write-Warning "Skipped PID $($entry.id): it no longer matches this project's recorded command."
    }
}
