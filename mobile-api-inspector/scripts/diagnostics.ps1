# Read-only environment report. Changes nothing on the system.
$ErrorActionPreference = 'Continue'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'

function Check($name, $ok, $detail) {
    $mark = if ($ok) { 'OK  ' } else { 'FAIL' }
    $color = if ($ok) { 'Green' } else { 'Red' }
    Write-Host ("[{0}] {1,-28} {2}" -f $mark, $name, $detail) -ForegroundColor $color
}

Write-Host "Mobile Application Inspector diagnostics  ($(Get-Date -Format s))`n"

$python = Get-Command python -ErrorAction SilentlyContinue
Check 'Python on PATH' ([bool]$python) $(if ($python) { & $python.Source --version } else { 'not found' })
$node = Get-Command node -ErrorAction SilentlyContinue
Check 'Node.js on PATH' ([bool]$node) $(if ($node) { & $node.Source --version } else { 'not found' })
Check 'Project virtualenv' (Test-Path $venvPython) $venvPython
Check 'Frontend packages' (Test-Path (Join-Path $repoRoot 'frontend\node_modules\vite')) 'frontend\node_modules'
$mitmdump = Join-Path $repoRoot '.venv\Scripts\mitmdump.exe'
Check 'mitmdump' (Test-Path $mitmdump) $(if (Test-Path $mitmdump) { & $mitmdump --version | Select-Object -First 1 } else { 'missing' })
Check 'Proxy CA generated' (Test-Path (Join-Path $repoRoot 'data\mitmproxy\mitmproxy-ca-cert.pem')) 'data\mitmproxy (created on first proxy start)'

Write-Host "`nPrivate IPv4 addresses (use one of these on the iPhone):"
Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } |
    ForEach-Object { Write-Host "   $($_.IPAddress)  ($($_.InterfaceAlias))" }

Write-Host "`nNetwork category (a Private firewall rule does not apply on Public networks):"
Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object {
    $ok = $_.NetworkCategory -ne 'Public'
    Check $_.InterfaceAlias $ok "$($_.Name): $($_.NetworkCategory)"
}

Write-Host "`nPorts:"
foreach ($port in 8000, 5173, 8080) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) {
        $owner = (Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue).ProcessName
        Write-Host "   $port in use by $owner (PID $($listener.OwningProcess)) on $($listener.LocalAddress)"
    } else {
        Write-Host "   $port free"
    }
}

Write-Host "`nFirewall rule:"
$rule = Get-NetFirewallRule -DisplayName 'Mobile Application Inspector (private LAN)' -ErrorAction SilentlyContinue
Check 'Inbound allow rule' ([bool]$rule) $(if ($rule) { "profile $($rule.Profile), enabled $($rule.Enabled)" } else { 'not present (see docs\installation.md)' })

Write-Host "`nServices:"
try { $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; Check 'Backend API' ($health.status -eq 'ok') 'http://127.0.0.1:8000' }
catch { Check 'Backend API' $false 'not responding on 127.0.0.1:8000' }
try { $proxy = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/proxy/status' -TimeoutSec 2; Check 'Proxy' $proxy.running "$($proxy.status) $($proxy.host):$($proxy.port) $($proxy.error)" }
catch { Write-Host '   proxy status unavailable (backend down)' }
try { $page = Invoke-WebRequest -Uri 'http://127.0.0.1:5173' -TimeoutSec 2 -UseBasicParsing; Check 'Dashboard' ($page.StatusCode -eq 200) 'http://127.0.0.1:5173' }
catch { Check 'Dashboard' $false 'not responding on 127.0.0.1:5173' }

$log = Join-Path $repoRoot 'data\logs\backend.log'
if (Test-Path $log) {
    Write-Host "`nLast backend log lines ($log):"
    Get-Content $log -Tail 15
}
