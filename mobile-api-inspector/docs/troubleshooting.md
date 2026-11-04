# Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Dashboard shows "Cannot reach the local API" | Backend not running or crashed | Start `run.cmd`; check the backend window or `data\logs\backend.log`. |
| "Port 8080 is already in use" | Another proxy/app holds the port | Run `netstat -ano` and look for `:8080`; close that program or choose another port (then update the firewall rule and the iPhone). |
| "The selected private IPv4 address is not assigned to this PC" | Wi-Fi address changed (DHCP) | Reload Proxy Settings, pick the current address, update the iPhone proxy. |
| "Managed proxy state is invalid" / PID mismatch | Stale `data\proxy-process.json` after a crash | Confirm no `mitmdump.exe` is running (Task Manager), then delete `data\proxy-process.json`. |
| iPhone has no internet once the proxy is set | iPhone cannot reach the PC | Same Wi-Fi? Guest/isolated network? Firewall rule present and network category Private? Proxy running? |
| `http://mitm.it` says traffic is not passing through mitmproxy | iPhone proxy off, or wrong IP/port | Re-enter Settings → Wi-Fi → ⓘ → Configure Proxy → Manual. |
| Safari HTTPS fails with certificate errors | Profile installed but not trusted | Settings → General → About → Certificate Trust Settings → enable full trust for mitmproxy. |
| Safari HTTPS decrypts, but the app shows **TLS refused** rows | Certificate pinning / custom trust in the app | Expected protection; not bypassed by this tool. Ask the app owner for a QA build that trusts user CAs. |
| App shows **TLS passthrough** rows and keeps working | The app refused the certificate once; later connections are tunnelled untouched | Only host/time/device are recorded. For content, use a build that trusts the proxy CA or a rooted device/emulator with the CA in the system store, then **restart the proxy** (passthrough memory is per run). |
| App works but none of its traffic appears | App ignores the system proxy, uses a VPN, HTTP/3 (QUIC) or cellular | Disable cellular data for the app and iCloud Private Relay for the Wi-Fi; ask the app owner how it networks. |
| Body says "not available" | Over 256 KB, binary, or not UTF-8 | The flow's body note says which; size and content type are still recorded. |
| Rule shows NOT EVALUATED | Required data missing (no body, no response, TLS-only, or the value was redacted) | Read the message in the flow's Validation Results tab. |
| P95 shows "n/a" | Fewer than 20 timed samples | Capture more calls; the median is shown from the first sample. |
| `.ps1` scripts "cannot be loaded" | Execution policy | Use `run.cmd` or the manual commands; do not bypass the policy. |
| Demo data appears in a report | A demo session was selected | Demo sessions are labelled DEMO everywhere; select a real session. |
