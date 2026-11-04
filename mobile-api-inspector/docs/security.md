# Local capture security

- The dashboard/API bind to `127.0.0.1`; the WebSocket accepts local clients only and the API uses an explicit local-origin allowlist.
- The proxy starts only on a private IPv4 address enumerated from the PC's interfaces. Wildcard, loopback, public, hostname, and unassigned addresses are rejected.
- The explicit HTTP proxy does not authenticate client devices. Any device able to reach its selected LAN address and port can send traffic through it; use a trusted Wi-Fi and restrict the Windows Firewall rule to the local subnet.
- Proxy arguments are passed as an argument array with `shell=False`; the listener port is range-validated and startup/port failures are surfaced.
- Sensitive headers, common secret-like query parameter names, and sensitive JSON fields are redacted before writing the capture spool or SQLite records. Request/response bodies over 256 KiB and non-text bodies are omitted. The request is forwarded unchanged; redaction is for local capture only.
- The mitmproxy CA and private key remain beneath the ignored local `data\mitmproxy` directory. Keep the Windows user profile and local data directory protected. Do not copy or commit the CA private key, captured data, or generated reports.
- The proxy performs ordinary explicit-proxy TLS interception only when the test client trusts its CA. It does not bypass certificate pinning, client trust checks, app security controls, VPNs, or alternate routing.
- No capture data is uploaded externally. Remove `data\` files through normal local data-retention procedures when no longer needed.

Before use, authorize the test, warn participants if applicable, and avoid sensitive production accounts/data. Never expose the dashboard, API, or proxy with a public firewall rule or router port forwarding.

## Additional controls (v1.0)

- **API guard middleware** (`backend/app/security/middleware.py`): requests must carry a `Host` of `127.0.0.1`/`localhost` (blocks DNS-rebinding from web pages), come from a loopback client, and declare a body under 2 MiB. The WebSocket also checks the dashboard `Origin`.
- **No remote dashboard access.** Dashboard authentication for other devices is intentionally not implemented; the API refuses non-loopback clients instead.
- **Configurable redaction** (Reports → Redaction & data settings): extra field/header names apply at capture time (on the next proxy start) and again on every export. Exports can omit bodies entirely.
- **Export paths** are server-generated and confined to `data\reports`; downloads reject names that could leave that folder.
- **CA certificate endpoint** serves only the public `mitmproxy-ca-cert.pem`. The private key files (`mitmproxy-ca.pem`, `mitmproxy-ca.p12`) are never served, exported or logged.
- **Retention**: Reports → Retention purges flows older than N days; deleting a session removes its flows, results and findings.
- **Log rotation**: `data\logs\backend.log` rotates at 2 MB (5 files); `mitmdump.log` rotates at 5 MB on proxy start.
- **Sensitive-capture acknowledgement**: the first proxy start requires confirming authorization and the personal-data notice.
- `.gitignore` excludes `data/`, databases, `*.jsonl`, and all certificate/key formats (`*.pem`, `*.p12`, `*.cer`, `*.crt`, `*.key`, `*.pfx`).

If a mitmproxy CA private key is ever copied outside `data\mitmproxy` (for example into a shared folder), treat it as compromised: delete the copy, delete `data\mitmproxy` so a new CA is generated on the next start, and remove the old profile from every device that trusted it.
