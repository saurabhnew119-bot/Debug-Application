# Proxy capture pipeline

## Lifecycle

The dashboard sends a session ID, one enumerated private IPv4 interface, and a validated port to the loopback-only FastAPI service. The manager checks that `mitmdump.exe` is installed, launches it with a fixed argument list (`shell=False`), supplies capture settings through environment variables, writes diagnostics to `data\logs\mitmdump.log`, waits for its listener, and reports startup/port errors. Its PID and listener identity are stored under ignored local `data\proxy-process.json`; after an API restart, the manager verifies executable and command-line identity before reconnecting or stopping that process. An unverified PID is never terminated. The listener does not use a wildcard address.

## Flow persistence and live updates

The mitmproxy addon emits a single JSON Lines record after a response or connection error. A backend background task reads complete records off the event loop, inserts each unique flow into the SQLite database with its capture session ID, and publishes versioned `flow.created` WebSocket events to subscribers for that session. `GET /api/v1/flows` returns a paginated, filterable session-scoped result.

## Redaction and body handling

The addon redacts common secret-like headers, query keys and JSON keys; it also scrubs discovered request credentials when they are echoed in response text or headers. Text bodies are stored only through 256 KiB. Binary, undecodable and over-limit bodies are omitted, while byte size and truncation metadata distinguish those cases from an empty body. Redaction affects only persisted capture records; the proxy forwards requests unchanged.

## Manual real-traffic test

Use the controlled endpoint in `backend\tests\http_test_server.py` for a local test: start it on port 8765, start the dashboard, create a session, and start the proxy. In PowerShell, issue:

```powershell
curl.exe --proxy http://<selected-private-pc-ip>:8080 --noproxy "" "http://127.0.0.1:8765/test?access_token=redaction-check"
```

The response should be returned by the test server. The dashboard should show one GET with its actual status and timing; the captured URL/path and body must not contain the query token. Then repeat from the authorized iPhone with its Wi-Fi manual proxy configured. The local endpoint test is synthetic HTTP traffic and is not evidence of iPhone or application traffic.

## Capture outcome categories

Every stored record has a `capture_category`, so the UI never presents missing data as success:

| Category | Meaning |
|---|---|
| `http` | Plain HTTP request/response captured. |
| `https_decrypted` | HTTPS decrypted because the device trusted the proxy CA. |
| `tls_client_rejected` | The device/app refused the proxy certificate (CA not trusted, or certificate pinning). Metadata only (SNI, time, device IP). |
| `tls_passthrough` | The same device had already refused the certificate for this host, so the connection was tunnelled without interception to keep the app working. Metadata only. Remembered for one proxy run; restart the proxy to retry interception (set `MAPI_TLS_PASSTHROUGH=0` to disable). |
| `tls_upstream_failed` | The proxy could not complete TLS with the real server. |
| `network_error` | The request was seen but no response arrived (reset, timeout, DNS failure). |

Traffic that never reaches the proxy (VPN, apps ignoring the system proxy, HTTP/3 over UDP, cellular) cannot be recorded at all. Bodies are decoded from `Content-Encoding` (gzip, br, deflate, zstd) before storage; binary bodies keep size and content type only.

## Running the proxy independently

The dashboard manages mitmdump for you. To run it by hand (e.g. while debugging the addon), use a session ID that exists in the database:

```powershell
$env:MAPI_CAPTURE_PATH = "$PWD\data\proxy-flow-capture.jsonl"
$env:MAPI_SESSION_ID = "1"
.\.venv\Scripts\mitmdump.exe --listen-host <private-pc-ip> --listen-port 8080 --set confdir="$PWD\data\mitmproxy" -s .\backend\app\proxy\addon.py -q
```

A running backend ingests the spool file and shows the flows live, exactly as with a managed proxy.
