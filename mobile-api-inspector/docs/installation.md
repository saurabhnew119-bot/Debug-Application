# Installation and startup (Windows)

## Requirements

| Runtime | Version | Notes |
|---|---|---|
| Windows | 10 / 11 | PC and iPhone on the same Wi-Fi |
| Python | 3.12+ | on `PATH` as `python` |
| Node.js | 20+ (tested with 24) | `npm.cmd` on `PATH` |

Backend packages are pinned in `backend/requirements.txt` (FastAPI 0.115, mitmproxy 10.3.1, SQLAlchemy 2.0, pandas 2.2, openpyxl 3.1, jsonschema 4.23). Frontend versions are locked by `frontend/package-lock.json` (React 18, Vite 5, Recharts 2, Playwright for tests). Docker is not required.

## Easiest path

Double-click **`run.cmd`**. It checks Python/Node versions, creates `.venv`, installs missing dependencies, starts the backend and dashboard in two windows, waits until both respond and opens http://127.0.0.1:5173. It does not change execution policy or firewall settings and does not start the proxy.

## Scripted setup (if PowerShell scripts are allowed)

```powershell
.\scripts\setup.ps1        # versions, venv, pip + npm ci, DB init, mitmdump check, port check
.\scripts\start.ps1        # starts backend + dashboard, prints URLs and the PC LAN address
.\scripts\diagnostics.ps1  # read-only environment report
.\scripts\stop.ps1         # stops the proxy, backend and dashboard it started
```

If your organisation blocks `.ps1` files, do not weaken the policy — use `run.cmd` or the manual commands below. The same diagnostics are on the dashboard's **Help & Diagnostics** page.

## Manual commands (each component separately)

```powershell
# one-time
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
npm.cmd --prefix .\frontend ci

# backend (terminal 1) — API + Swagger at http://127.0.0.1:8000/docs
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# dashboard (terminal 2) — http://127.0.0.1:5173
cd frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```

The proxy is normally started from the dashboard (Proxy Settings or iPhone Setup). To run it independently, see [proxy-capture.md](proxy-capture.md#running-the-proxy-independently). The database is created automatically on first backend start.

## Windows Firewall

Allow the proxy port for the **Private** profile and local subnet only (elevated PowerShell):

```powershell
New-NetFirewallRule -DisplayName "Mobile Application Inspector (private LAN)" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8080 -Profile Private -RemoteAddress LocalSubnet
Remove-NetFirewallRule -DisplayName "Mobile Application Inspector (private LAN)"   # after testing
```

If Windows lists the Wi-Fi as **Public**, switch it to Private or the rule will not apply. Never add a Public-profile rule or router port-forwarding.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q      # backend, incl. real mitmdump capture
cd frontend; npm.cmd run build                             # type-check + production build
npm.cmd run test:e2e                                       # Playwright; needs the backend running
```

Backend tests use a temporary data directory and never touch `data\`. The Playwright test creates its own session and rule in whatever backend is running and removes the rule afterwards.
