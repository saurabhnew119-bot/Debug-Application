# Debug Application - Project Guide

This guide is the top-level overview of the whole repository. It explains what is here, how the parts fit
together, and how to set it up and run it. For detail it links to the existing documents in
`mobile-api-inspector/docs/` instead of repeating them.

Configuration template: [`mobile-api-inspector/.env.example`](../mobile-api-inspector/.env.example).

## 1. What it does and who it is for

The repository holds one application: **Mobile Application Inspector & Validator**, in the
`mobile-api-inspector/` folder.

- It is a local, Windows-first QA tool.
- It records the API traffic of an iOS or Android app that you are **authorized** to test. You do not need the app's source code.
- The phone's Wi-Fi proxy points at your PC. A managed mitmproxy (`mitmdump`) records each request and response.
- Secrets and personal data are redacted before anything is stored.
- Traffic is grouped into test sessions and "actions" (time windows you mark, such as "Login").
- Reusable validation rules check the traffic and create findings.
- You can export evidence reports (Excel, CSV, JSON, HTML).

It is for QA engineers and developers who need to see and check what a mobile app sends and receives.

It does **not** bypass certificate pinning, configure the phone for you, install certificates silently, or
upload anything outside the PC.

The repository root also has `rename-project.cmd`, a one-off helper (see [Project layout](#7-project-layout)).

## 2. Architecture

```mermaid
flowchart LR
    Phone["Phone app<br/>(Wi-Fi proxy = PC LAN IP:8080)"]
    subgraph PC["Windows PC"]
        Mitm["mitmdump + addon.py<br/>(private LAN IP only)"]
        Spool[("data/proxy-flow-capture.jsonl<br/>redacted JSON Lines")]
        API["FastAPI backend<br/>127.0.0.1:8000"]
        DB[("SQLite<br/>data/mobile_application_inspector.db")]
        Reports[("data/reports<br/>xlsx / csv / json / html")]
        UI["React dashboard (Vite)<br/>127.0.0.1:5173"]
        Launch["run.cmd / scripts/*.ps1"]
    end
    Server["Real app servers<br/>(internet)"]

    Phone -->|HTTP / HTTPS| Mitm
    Mitm -->|forwards unchanged| Server
    Mitm -->|appends one line per flow| Spool
    API -->|starts / stops subprocess| Mitm
    API -->|tails every 350 ms| Spool
    API --> DB
    API -->|exports| Reports
    UI -->|REST /api/v1/*| API
    API -->|WebSocket /api/v1/ws/live| UI
    Launch -->|starts| API
    Launch -->|starts| UI
```

| Component | Location | What it does |
|---|---|---|
| Phone app | your device | Sends its traffic to the PC because its Wi-Fi proxy points there. |
| Proxy manager | `backend/app/proxy/manager.py` | Checks the chosen private LAN address and port, starts and stops `mitmdump`, detects port conflicts, rotates `mitmdump.log`. |
| Capture addon | `backend/app/proxy/addon.py` | Runs inside `mitmdump`. Decodes bodies, redacts secrets, classifies the result (HTTP, HTTPS decrypted, TLS refused, TLS passthrough, errors) and appends one JSON line per flow to the spool file. |
| Spool file | `data/proxy-flow-capture.jsonl` | Buffer between proxy and API. The proxy keeps recording even if the API restarts. |
| Backend API | `backend/app/main.py`, `backend/app/api/` | FastAPI app. Reads the spool, stores flows in SQLite, runs validation, serves REST and WebSocket. OpenAPI docs at `/docs`. |
| Validation | `backend/app/validators/`, `backend/app/services/validation.py` | Rule engine (PASS / FAIL / WARNING / NOT EVALUATED), sequence checks, findings. |
| Analytics | `backend/app/services/analytics.py`, `endpoints.py` | Endpoint grouping, catalog, dashboard charts, session comparison. |
| Reporting | `backend/app/reporting/exporter.py` | Writes reports only inside `data/reports`, with export-time redaction. |
| Security guard | `backend/app/security/middleware.py` | Loopback-only clients, Host allow-list, 2 MiB request limit. |
| Dashboard | `frontend/src/` | React + Vite UI: sessions, device setup, live traffic, catalog, rules, findings, reports, help. |
| Launchers | `run.cmd`, `scripts/*.ps1` | Install dependencies, start and stop the backend and dashboard, print diagnostics. |

More detail: [architecture.md](../mobile-api-inspector/docs/architecture.md) and
[proxy-capture.md](../mobile-api-inspector/docs/proxy-capture.md).

## 3. Prerequisites

- Windows 10 or 11.
- Python **3.12 or newer** on `PATH` as `python`.
- Node.js **20 or newer** on `PATH`, with `npm.cmd`.
- The phone and the PC on the same Wi-Fi (not a guest or isolated network).
- Permission to test the app and the accounts you use.
- Optional: Android SDK platform-tools (`adb`) and a rooted "Google APIs" emulator, only for `scripts/install-ca-emulator.ps1`.

Docker is not needed. Exact versions: [installation.md](../mobile-api-inspector/docs/installation.md#requirements).

## 4. Step-by-step setup

1. Clone the repository.
2. Open the `mobile-api-inspector` folder.
3. Pick one setup path:
   - **Easiest:** double-click `run.cmd`. On first run it creates `.venv`, installs `backend/requirements.txt`, runs `npm ci` in `frontend/`, then starts everything.
   - **PowerShell scripts** (if your policy allows `.ps1`): run `.\scripts\setup.ps1`. It checks versions, creates `.venv`, installs Python and npm packages, creates the database and checks `mitmdump` and ports.
   - **Manual:** follow [installation.md - Manual commands](../mobile-api-inspector/docs/installation.md#manual-commands-each-component-separately).
4. Optional: set environment variables from [`.env.example`](../mobile-api-inspector/.env.example). Most people need none.
5. Allow the proxy port through Windows Firewall for the **Private** profile and local subnet only. Commands: [installation.md - Windows Firewall](../mobile-api-inspector/docs/installation.md#windows-firewall).
6. Set up the phone:
   - iPhone: [iphone-setup.md](../mobile-api-inspector/docs/iphone-setup.md)
   - Android: [android-setup.md](../mobile-api-inspector/docs/android-setup.md)
7. Check the whole chain on a real device with [manual-e2e-checklist.md](../mobile-api-inspector/docs/manual-e2e-checklist.md).

## 5. How to run

All commands run from `mobile-api-inspector/`.

### Start and stop

| Command | What it does |
|---|---|
| `run.cmd` | Installs missing dependencies, starts the backend (port 8000) and dashboard (port 5173) in two windows, waits until both answer, opens the dashboard. Reuses services already running on those ports. Does not start the proxy. |
| `.\scripts\setup.ps1` | One-time setup (see above). |
| `.\scripts\start.ps1` | Starts backend and dashboard, records their PIDs in `data\processes\dashboard.json`, prints the URLs and LAN address. |
| `.\scripts\stop.ps1` | Asks the API to stop the proxy, then stops the backend and dashboard that `start.ps1` recorded. |
| `.\scripts\diagnostics.ps1` | Read-only report: Python, Node, `.venv`, `mitmdump`, CA, private IPs, network category, ports. |
| `.\scripts\install-ca-emulator.ps1 [-Serial <id>] [-ProxyHost <ip>] [-ProxyPort 8080] [-RemoveProxy]` | Puts the proxy CA into the system store of a rooted Android emulator, and optionally sets or clears its proxy. Re-run after every emulator boot. |

The proxy itself is started from the dashboard (**Proxy Settings** or **Device Setup**).

### Run each part by hand

```powershell
# backend - API and Swagger at http://127.0.0.1:8000/docs
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# dashboard - http://127.0.0.1:5173
cd frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```

### Frontend npm scripts (`frontend/package.json`)

| Script | Command |
|---|---|
| `dev` | `vite` |
| `build` | `tsc -b && vite build` |
| `preview` | `vite preview` (port 4173) |
| `test:e2e` | `playwright test` (needs the backend running) |

### Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend; npm.cmd run build; npm.cmd run test:e2e
```

Backend tests use a temporary data folder and never touch `data\`.

### URLs and ports

| What | Address | Configurable? |
|---|---|---|
| Dashboard | http://127.0.0.1:5173 | No (fixed in `run.cmd`, `start.ps1`, `vite.config.ts`) |
| API and Swagger | http://127.0.0.1:8000/docs | No (fixed in launchers and `frontend/src/services/api.ts`) |
| Device proxy | `<PC LAN IP>:8080` | Yes, in the dashboard. 8080 is the default. |

## 6. Configuration reference

### Environment variables

These match [`mobile-api-inspector/.env.example`](../mobile-api-inspector/.env.example) exactly.
Nothing reads a `.env` file. Set the variables in the shell that starts the backend.

| Name | Required? | Default | Meaning |
|---|---|---|---|
| `MAPI_DATA_DIR` | No | `<project>\data` | Folder for the database, logs, reports and `settings.json`. Keep the last folder name `data`: the proxy spool, proxy state and mitmproxy CA always go to `<parent>\data`, and the PowerShell scripts always use `<project>\data`. |
| `MAPI_DATABASE_PATH` | No | `<MAPI_DATA_DIR>\mobile_application_inspector.db` | Full path of the SQLite file. With the default path, an old `mobile_api_inspector.db` is renamed to the new name on start. |
| `MAPI_TLS_PASSTHROUGH` | No | `1` | After a device refuses the proxy certificate for a host, tunnel later connections from that device to that host without interception. `0`, `false`, `no` or `off` turns this off. Read by the addon; it inherits the backend's environment. |
| `MAPI_CAPTURE_PATH` | Only when running the addon by hand | Set by the backend to `<project>\data\proxy-flow-capture.jsonl` | Spool file the addon writes to. |
| `MAPI_SESSION_ID` | Only when running the addon by hand | Set by the backend to the chosen session | ID of an existing test session. |
| `MAPI_MAX_BODY_BYTES` | No | `262144` (256 KiB) | Largest body stored as text. Larger bodies are stored as metadata only. |
| `MAPI_EXTRA_REDACT_KEYS` | No | empty; set by the backend from the dashboard setting | Extra field/header names to redact, comma-separated. |

### Dashboard settings (not environment variables)

These are saved by the dashboard (**Reports -> Redaction & data settings**, and the first proxy start) to
`<MAPI_DATA_DIR>\settings.json` through `GET/PUT /api/v1/settings`. You do not edit them by hand.

| Name | Default | Meaning |
|---|---|---|
| `extra_redact_keys` | `[]` | Extra names to redact at capture time (next proxy start) and on export. |
| `export_omit_bodies` | `false` | Leave request and response bodies out of exports. |
| `slow_threshold_ms` | `1000` | Calls slower than this count as slow on the dashboard and in reports. |
| `normalization` | `smart` | Endpoint grouping: `exact` or `smart` (replaces IDs in paths). |
| `retention_days` | `null` | Stored, but the backend does not use it. Purging only happens when you press the purge button on the Reports page. |
| `auto_validate` | `true` | Run enabled rules on each new flow automatically. |
| `sensitive_capture_acknowledged` | `false` | Set to `true` when you confirm the authorization and personal-data notice before the first proxy start. |

## 7. Project layout

```
Debug Application/
  README.md                 short pointer to this guide and the app README
  rename-project.cmd        one-off: renames mobile-api-inspector to mobile-application-inspector and rebuilds .venv
  docs/PROJECT_GUIDE.md     this guide
  mobile-api-inspector/
    run.cmd                 one-click setup and start
    .env.example            environment settings template
    README.md               app README (quick start, features, limitations)
    backend/
      app/                  FastAPI app: api/, proxy/, services/, validators/, reporting/, security/, websocket/
      tests/                pytest suite
      requirements.txt
    frontend/
      src/                  React app: pages/, components/, hooks/, services/, types/, utils/
      e2e/                  Playwright tests
    scripts/                setup.ps1, start.ps1, stop.ps1, diagnostics.ps1, install-ca-emulator.ps1
    docs/                   detailed docs (see below)
    data/                   created at runtime; git-ignored
```

The app README and some docs call the folder `mobile-application-inspector`. In this repository it is still
`mobile-api-inspector`. `rename-project.cmd` performs the rename. If you run it, the relative links in this
guide must be updated to the new folder name.

Detailed docs: [architecture](../mobile-api-inspector/docs/architecture.md) ·
[installation](../mobile-api-inspector/docs/installation.md) ·
[iPhone setup](../mobile-api-inspector/docs/iphone-setup.md) ·
[Android setup](../mobile-api-inspector/docs/android-setup.md) ·
[proxy capture](../mobile-api-inspector/docs/proxy-capture.md) ·
[security](../mobile-api-inspector/docs/security.md) ·
[troubleshooting](../mobile-api-inspector/docs/troubleshooting.md) ·
[manual end-to-end checklist](../mobile-api-inspector/docs/manual-e2e-checklist.md).

## 8. Data, storage and security

### What is stored where (default paths)

| Path | Contents |
|---|---|
| `data\mobile_application_inspector.db` | SQLite: sessions, flows, rules, validation results, findings. |
| `data\proxy-flow-capture.jsonl` | Redacted spool written by the proxy. |
| `data\mitmproxy\` | mitmproxy CA **including its private key**. |
| `data\logs\backend.log` | Backend log, rotates at 2 MB (5 files). |
| `data\logs\mitmdump.log` | Proxy log, rotates at 5 MB on proxy start. |
| `data\reports\` | Exported reports. |
| `data\settings.json` | Dashboard settings. |
| `data\proxy-process.json`, `data\processes\` | PIDs of the processes the tool started. |

### Security notes

- `data/`, databases, `*.jsonl`, certificates and keys, and `.env` are git-ignored. Never commit them. They can hold personal data, and the CA key can decrypt HTTPS on every device that trusts it.
- The API and dashboard listen on `127.0.0.1` only. The API refuses non-loopback clients and unknown Host headers.
- The proxy binds only to a private LAN address of the PC. It has no login: anyone on the same network who can reach the port can use it. Use trusted Wi-Fi and a Private-profile firewall rule limited to the local subnet. Never use a Public rule or router port forwarding.
- Redaction happens before data is written to disk, logs, WebSocket or exports. Redacted values cannot be validated (rules show NOT EVALUATED).
- No data is uploaded anywhere.
- After testing: turn off the phone's proxy, remove the CA profile/certificate from the phone, and delete the firewall rule.
- **End session** in the dashboard deletes that session's captured data, findings and actions, plus the proxy log and spool.

Full detail: [security.md](../mobile-api-inspector/docs/security.md).

## 9. Troubleshooting

| Problem | What to check |
|---|---|
| `run.cmd` says Python or Node is too old or missing | Install Python 3.12+ / Node 20+ with the PATH option, then run it again. |
| PowerShell scripts are blocked | Do not change the execution policy. Use `run.cmd` or the manual commands. |
| Dashboard says it cannot reach `127.0.0.1:8000` | The backend is not running. Start it with `run.cmd` or `scripts\start.ps1`, and check its window for errors. |
| "Port ... is already in use" when starting the proxy | Choose another port in the dashboard or close the other program. `scripts\diagnostics.ps1` shows who owns ports 8000, 5173 and 8080. |
| Phone traffic does not appear | Same Wi-Fi? Correct PC LAN IP and port on the phone? Firewall rule on a **Private** network? Plain `http://` test first. |
| HTTPS shows "TLS refused" or "TLS passthrough" | The app does not trust the proxy CA (pinning, or Android release builds ignore user CAs). Use a QA build or a rooted emulator with `install-ca-emulator.ps1`. Restart the proxy after trusting the CA. |
| CA download in the dashboard fails after setting `MAPI_DATA_DIR` | Make sure the folder is named `data` (see the configuration table). |
| Anything else | `.\scripts\diagnostics.ps1`, the dashboard's **Help & Diagnostics** page, `data\logs\`, and [troubleshooting.md](../mobile-api-inspector/docs/troubleshooting.md). |

## 10. How to update

1. Stop the app (`.\scripts\stop.ps1`, or close the backend and dashboard windows). Stop the proxy first if it is running.
2. Pull the latest code: `git pull`.
3. Update dependencies:
   - `.\scripts\setup.ps1`, or
   - `.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt` and `npm.cmd --prefix .\frontend ci`.
   - Note: `run.cmd` only installs packages when they are missing. It does not upgrade them after a pull.
4. Start again. The database schema is upgraded in place on backend start, so existing data keeps working.
5. Re-read `.env.example` for new settings.
