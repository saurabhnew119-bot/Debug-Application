# Mobile Application Inspector & Validator

A local, Windows-first QA tool for inspecting and validating the API traffic of an iOS (or Android) app you are **authorized** to test, without its source code. The iPhone's Wi-Fi proxy points at this PC; a managed mitmproxy instance records each exchange, redacts secrets, stores it per test session, validates it against reusable rules and exports evidence reports.

It shows only traffic that actually passed through the proxy. It does not fabricate data, install certificates silently, configure the iPhone, or bypass certificate pinning.

## Quick start

1. Install **Python 3.12+** and **Node.js 20+** (both on `PATH`).
2. Double-click **`run.cmd`** — it installs dependencies on first run, starts the backend and dashboard, and opens **http://127.0.0.1:5173**.
3. **Sessions → New session** (platform iOS, Android or both; add device/app details).
4. **Device Setup** — pick iOS or Android and follow the 5-step wizard: start the proxy on the PC's LAN address, set the device's Wi-Fi proxy, install and trust the certificate, verify with a real request, then use the app.
5. **Capture one action**: in **Live Traffic** type a name ("Login"), press **Start action**, do it on the device, press **Stop action** — the list then shows only that action's requests and responses. Filter further by **App** (from the User-Agent) or **Device** (IP).
6. Add rules in **Validation Rules**, review **Findings**, export from **Reports** (whole session or one action).
7. **End session** (top bar) — optionally exports Excel + HTML, stops the proxy, and permanently deletes that session's captured requests/responses, findings and actions, plus the proxy log and capture file. Other sessions, rules and exported reports are kept.

| | URL |
|---|---|
| Dashboard | http://127.0.0.1:5173 |
| API + Swagger | http://127.0.0.1:8000/docs |
| Device proxy | `<PC LAN IP>:8080` (shown in the dashboard; never `localhost`) |

Allow the proxy port through Windows Firewall for the **Private** profile only — commands in [docs/installation.md](docs/installation.md#windows-firewall) and on the Proxy Settings page.

## iPhone configuration (summary)

1. iPhone and PC on the same Wi-Fi (not a guest/isolated network).
2. **Settings → Wi-Fi → ⓘ → Configure Proxy → Manual** → Server = PC LAN IP, Port = 8080.
3. Safari → `http://mitm.it` → install the iOS profile → **Settings → General → VPN & Device Management → Install**.
4. **Settings → General → About → Certificate Trust Settings** → enable full trust.
5. Afterwards: Configure Proxy → **Off**, and remove the profile when testing is done.

Full guide: [docs/iphone-setup.md](docs/iphone-setup.md). Real-device verification: [docs/manual-e2e-checklist.md](docs/manual-e2e-checklist.md).

## Android configuration (summary)

1. **Settings → Network & internet → Wi-Fi** → gear on the connected network → **Edit → Advanced options → Proxy → Manual** → hostname = PC LAN IP, port = 8080.
2. Chrome → `http://mitm.it` → **Android** → **Settings → Security & privacy → Encryption & credentials → Install a certificate → CA certificate**.
3. Apps targeting Android 7+ trust user-installed CAs **only** if their build allows it (`network_security_config`, typically debug/QA builds). Release builds show as "TLS refused" once and "TLS passthrough" afterwards (the app keeps working, only the host is recorded). For full URLs and bodies use a QA build or a rooted Google-APIs emulator with `scripts\install-ca-emulator.ps1` — see [docs/android-setup.md](docs/android-setup.md#when-the-app-shows-tls-refused--tls-passthrough-getting-full-urls-and-bodies). Chrome works for verifying the setup.
4. Afterwards: proxy → **None**, and remove the certificate under Trusted credentials → User.

Full guide: [docs/android-setup.md](docs/android-setup.md).

## Identifying the app and the action

- **App** labels come from the request's User-Agent (e.g. `ShopApp/5.1 CFNetwork/…` → "ShopApp (iOS app)", `okhttp/4.12` → "Android app (okhttp)", Chrome/Safari). Apps choose their own User-Agent, so this is a filter aid, not proof of origin.
- **Device** is the phone's Wi-Fi IP as seen by the proxy.
- **Actions** are time windows you mark; requests that *start* inside the window are tagged. Background requests the app makes during that window (analytics, polling) are tagged too — combine with the App/Domain filters to isolate the call you care about.

## Features

- **Proxy control** — start/stop/restart, configurable port, LAN address picker with copy buttons, status, PID, active connections, port-conflict detection, logs, firewall guidance. Bound to one private LAN address only.
- **Live Traffic** — three-panel inspector (virtualized list for thousands of flows · overview with related calls · 9 tabs: overview, request/response headers, query params, request/response body with JSON tree and path copy, timing, validation results, raw exchange). Live WebSocket updates, pause/resume, clear view, search across URL/host/path/method/status/body, filters for method, status class, domain, capture outcome, validation result and time range, and sorting.
- **Honest capture outcomes** — every record is HTTP, HTTPS decrypted, TLS refused by the device/app (pinning or untrusted CA, metadata only), upstream TLS failure, or network error. Empty bodies, missing bodies and binary bodies are kept distinct.
- **Validation engine** — 25 assertion types (status/range/allowed business errors, redirects, content type, duration, body presence, JSON validity, JSON path exists/not-null/type/equals/in/regex/length/range/array length/keys/no extra keys, JSON Schema, request headers/query/body fields/content type/method). Results: PASS, FAIL, WARNING, NOT EVALUATED. Runs automatically on new flows, or on a flow, an endpoint group or a whole session.
- **Sequence checks** — repeated failures, duplicate submissions, redundant repeated requests, response-shape changes.
- **Findings** — ID, severity, rule, expected vs actual, evidence, reproducibility ("failed in 1 of 2 matching requests"), suggested investigation, link to the source flow.
- **Rules UI** — create/edit/enable/duplicate/delete, form or JSON editor with highlighting and validation, rule sets, JSON import/export.
- **API Catalog & Dashboard** — endpoint grouping (exact or smart ID normalization), calls, success/failure, latest status, avg/median/P95 (P95 only with ≥ 20 samples), top status codes, rule failures; charts for traffic over time, status distribution, response times, slowest and most-failing endpoints, validation results.
- **Sessions** — metadata (app, version, environment, device, iOS version, scenario, notes), search, edit, delete, compare two sessions (new/removed endpoints, status and response-field changes).
- **Reports** — Excel (summary, endpoints, findings, slow APIs, flows, evidence sheets), CSV, JSON, HTML; whole session or selected flow IDs; export-time redaction.
- **Security** — loopback-only API with Host allow-list, payload limit, local-origin WebSocket, configurable redaction before storage/logging/broadcast/export, confined export paths, log rotation, retention purge, no external uploads.
- Light/dark themes, keyboard navigation, accessible labels, clearly labelled **DEMO** sessions for trying the UI without a device.

## Project layout

```
mobile-application-inspector/
  run.cmd                     one-click setup + start
  backend/
    app/
      main.py                 app factory, ingestion loop, WebSocket
      config.py  database.py  models.py  schemas.py  state.py
      api/                    system/proxy, sessions, flows, rules+validation+findings, reports
      proxy/                  manager.py (mitmdump lifecycle), addon.py (capture + redaction)
      services/               flow_store, validation, analytics, endpoints, settings
      validators/             engine.py, jsonpath.py, sequence.py
      reporting/              exporter.py
      security/               middleware.py
      websocket/              manager.py
    tests/                    pytest suite (synthetic flows + real mitmdump integration)
    requirements.txt
  frontend/
    src/  App.tsx  pages/  components/  hooks/  services/  types/  utils/
    e2e/                      Playwright tests
  scripts/                    setup.ps1, start.ps1, stop.ps1, diagnostics.ps1
  docs/                       architecture, installation, iphone-setup, troubleshooting, security,
                              proxy-capture, manual-e2e-checklist, android-setup
  data/                       local DB, capture spool, logs, reports, mitmproxy CA (git-ignored)
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend; npm.cmd run build; npm.cmd run test:e2e   # e2e needs the backend running
```

Backend: 66 tests covering iOS/Android client identification, action windows, End session wipe, proxy lifecycle and port conflicts, real capture through mitmdump, gzip/empty/binary/error parsing, redaction, the validation engine, sequence checks, sessions, filtering/pagination, rules import/export, findings, reports in all formats, path traversal, Host/loopback/size guards and WebSocket origin checks. Playwright: page rendering in both themes, a full pipeline (real request through the proxy → inspector → rule FAIL → finding → Excel report). A second Playwright test records an action across simulated iOS and Android clients and ends the session through the UI. All test traffic is synthetic local traffic, never presented as device traffic.

## Known limitations

- **Certificate pinning is not bypassed.** Pinned hosts appear as "TLS refused" with metadata only. Use an owner-approved test build for those.
- Traffic that ignores the Wi-Fi HTTP proxy (VPNs, custom stacks, HTTP/3 over UDP, cellular) is invisible to the tool.
- A hostname does not prove which iPhone app sent a request; other apps share the proxy.
- Timing is total duration only (no DNS/TLS/TTFB breakdown) and includes Wi-Fi latency.
- Bodies over 256 KB and binary bodies (images, protobuf) are stored as metadata only.
- Redacted values cannot be validated (rules report NOT EVALUATED for them).
- Repeated headers are stored combined (`a, b`); repeated query parameters are kept individually.
- Request replay is not implemented. The dashboard has no remote access or login; it is loopback-only by design.
- The UI uses plain CSS design tokens rather than Tailwind (Tailwind is installed but unused) — see [docs/architecture.md](docs/architecture.md).
- PowerShell scripts need an execution policy that allows them; `run.cmd` works without.

## Documentation

[Architecture](docs/architecture.md) · [Installation](docs/installation.md) · [iPhone setup](docs/iphone-setup.md) · [Troubleshooting](docs/troubleshooting.md) · [Security](docs/security.md) · [Capture pipeline](docs/proxy-capture.md) · [Manual iPhone checklist](docs/manual-e2e-checklist.md) · [Android](docs/android-setup.md)
