# Manual end-to-end checklist (physical iPhone)

Automated tests use synthetic local traffic. This checklist verifies the real device path. Record the iPhone model, iOS version and app version in the session metadata.

## A. Proxy and routing
- [ ] `run.cmd` opens http://127.0.0.1:5173; Help & Diagnostics checks are green (or the failures are understood).
- [ ] Sessions → New session (platform iOS, device/app details filled) → it is selected in the top bar.
- [ ] Proxy Settings → choose the PC's Wi-Fi address → Start proxy → badge **running**, endpoint shown.
- [ ] Firewall rule added for the Private profile; the Windows network category is Private.
- [ ] iPhone: Settings → Wi-Fi → ⓘ → Configure Proxy → Manual → PC IP + port.

## B. Plain HTTP capture (proves routing)
- [ ] Safari → `http://neverssl.com`. iPhone Setup step 3 shows "Captured a real request" with method, URL, status and time.
- [ ] Live Traffic lists the request; Device IP equals the iPhone's Wi-Fi address (Settings → Wi-Fi → ⓘ).
- [ ] Stop the proxy → Safari can no longer load new pages (confirms the traffic really used the proxy). Start it again.

## C. HTTPS trust
- [ ] Safari → `http://mitm.it` → download the iOS profile → Settings → General → VPN & Device Management → Install.
- [ ] Settings → General → About → Certificate Trust Settings → full trust ON.
- [ ] Safari → `https://example.com` → Live Traffic shows **HTTPS decrypted** with a response body; wizard step 2 says "Technically verified".

## D. Target app
- [ ] Open the authorized app and navigate key screens. Flows appear live without refreshing.
- [ ] For important calls: request headers (auth shown as `[REDACTED]`), query params, bodies, status and timing are visible.
- [ ] Any **TLS refused** rows for the app's hosts are noted as "pinning suspected" in the session notes — no bypass attempted.
- [ ] Search (URL/body text), method, status, domain, time range and sort filters behave as expected.

## D2. One action, iOS and Android
- [ ] Live Traffic → type "Login" → **Start action** → log in on the device → **Stop action**. The list switches to the action and shows only requests started during it.
- [ ] The **App** filter lists the app under test (e.g. "ShopApp (iOS app)" or "Android app (okhttp)"); selecting it hides other apps' traffic in the action.
- [ ] Repeat with the second platform's device on the same Wi-Fi (Android: Device Setup → Android tab). Its flows show its own Device IP and platform.
- [ ] Android release builds show **TLS refused** for the app's hosts unless the build trusts user CAs; Chrome on the same phone decrypts fine (proves the setup is right).
- [ ] Reports → Action = "Login" → the export contains only that action's requests.

## E. Validation, findings, reports
- [ ] Create a passing rule (e.g. `status_equals 200` on a known endpoint) and a failing one (e.g. `json_path_equals` with a wrong value). Run on session → PASS and FAIL counts match.
- [ ] Findings shows the FAIL with expected/actual, reproducibility and linked flow #id; that flow's Validation Results tab agrees.
- [ ] API Catalog groups the app's endpoints; Dashboard charts show real counts.
- [ ] Reports → Excel and HTML generated and open; search them for a known token/password — it must not appear.

## F. Clean-up
- [ ] **End session** (top bar), leave "Export … first" ticked → toast reports the deleted request count, proxy stopped, log and capture file cleared; the two reports appear on the Reports page; the session is gone from the session list; Proxy Settings log is empty.
- [ ] iPhone Configure Proxy → **Off** / Android proxy → **None**.
- [ ] Remove the mitmproxy profile from the iPhone when testing is complete.
- [ ] Remove the firewall rule if no longer needed; delete sessions/reports per your retention policy.
