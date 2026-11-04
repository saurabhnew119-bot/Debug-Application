# Architecture

```
iPhone (Wi-Fi HTTP proxy = PC-LAN-IP:8080)
   │
   ▼
mitmdump (private LAN IP only)  ──addon.py──►  data\proxy-flow-capture.jsonl  (redacted JSON Lines)
   ▲ start/stop (subprocess, shell=False)                 │ tailed every 350 ms (off the event loop)
   │                                                      ▼
FastAPI backend (127.0.0.1:8000) ── SQLite (data\mobile_application_inspector.db)
   │  REST /api/v1/*  ·  WebSocket /api/v1/ws/live        │  auto-validation of new flows
   ▼                                                      ▼
React dashboard (127.0.0.1:5173)                 reports in data\reports (xlsx/csv/json/html)
```

## Components

| Area | Location | Responsibility |
|---|---|---|
| Proxy lifecycle | `backend/app/proxy/manager.py` | Validates the listener address/port, launches `mitmdump.exe`, detects port conflicts, verifies the PID before reattaching or stopping, rotates `mitmdump.log`, counts active connections. |
| Capture addon | `backend/app/proxy/addon.py` | Runs inside mitmdump. Decodes bodies, redacts secrets, classifies the capture outcome (including TLS refusals) and appends one JSON line per flow. |
| Ingestion | `backend/app/services/flow_store.py`, `main.py` | Tails the spool, inserts unique flows, runs enabled rules, publishes `flow.created`. |
| Validation | `backend/app/validators/` | `engine.py` (25 assertion types, PASS/FAIL/WARNING/NOT_EVALUATED), `jsonpath.py` (JSONPath subset), `sequence.py` (repeated failures, duplicate submissions, repeated requests, shape changes). |
| Findings | `backend/app/services/validation.py` | Stores per-flow results, creates findings with evidence, reproducibility and suggestions. |
| Analytics | `backend/app/services/analytics.py`, `endpoints.py` | Endpoint normalization (exact/smart), catalog, chart data, capture health, session comparison. |
| Reporting | `backend/app/reporting/exporter.py` | Excel/CSV/JSON/HTML with export-time redaction and confined output paths. |
| Security | `backend/app/security/middleware.py` | Host allow-list, loopback-only clients, body size limit. |
| API | `backend/app/api/*.py` | Routers: system/proxy/diagnostics, sessions, flows, rules/validation/findings, reports. OpenAPI at `/docs`. |
| Dashboard | `frontend/src` | `pages/` (10 screens), `components/` (virtualized list, JSON tree/editor), `hooks/useApp.tsx` (session, proxy and WebSocket state). |

## WebSocket contract

`ws://127.0.0.1:8000/api/v1/ws/live?session_id=<id>` — envelope `{"version": 1, "type", "timestamp", "data"}`:

- `flow.created` — summary of a newly stored flow (incl. `validation_status`), sent to subscribers of that session.
- `proxy.status` — full proxy status when it changes (broadcast).
- `diagnostic.error` — ingestion problems (broadcast).

## Data model

`sessions` (metadata incl. device/app/environment, `is_demo`), `flows` (one row per captured exchange or TLS failure), `validation_rules`, `flow_validations` (latest result per flow × rule), `findings` (FAIL/WARNING with evidence; `kind` = `rule` or `sequence`). Schema additions are applied in place by `init_db()`, so older databases keep working.

## Design decisions

- **Spool file between mitmdump and the API**: the proxy keeps running and recording even if the API restarts; ingestion is idempotent on `flow_id`.
- **Redaction before persistence**: secrets never reach SQLite, logs, WebSocket messages or exports. The trade-off is that redacted values cannot be validated (rules report NOT_EVALUATED).
- **Plain CSS with design tokens instead of Tailwind**: the existing dashboard styling was already CSS; tokens give the light/dark themes without a second styling system. Tailwind remains installed but unused.
- **Hash routing, hand-written virtual list and JSON editor**: no extra dependencies beyond React and Recharts.
