import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActionBar } from '../components/ActionBar';
import { BodyView } from '../components/JsonView';
import { CopyButton, DemoBanner, EmptyState, NeedSession, StatusBadge } from '../components/common';
import { VirtualList } from '../components/VirtualList';
import { useApp, useLiveEvents } from '../hooks/useApp';
import { api, post, query } from '../services/api';
import type { Action, Facets, Flow, FlowSummary, Page } from '../types';
import { CATEGORY_LABELS, formatBytes, formatMs, formatTime, statusTone } from '../utils/format';

const PAGE_SIZE = 500;
const TABS = ['Overview', 'Request Headers', 'Query Parameters', 'Request Body', 'Response Headers', 'Response Body',
  'Timing', 'Validation Results', 'Raw Exchange'] as const;
type Tab = typeof TABS[number];

interface Filters {
  search: string; method: string; status_group: string; host: string; category: string; validation: string;
  since: string; until: string; sort: string; order: string; action_id: string; client: string; app: string;
}
const EMPTY_FILTERS: Filters = {
  search: '', method: '', status_group: '', host: '', category: '', validation: '', since: '', until: '', sort: 'timestamp', order: 'desc', action_id: '', client: '', app: '',
};

function toIso(local: string): string {
  return local ? new Date(local).toISOString() : '';
}

function pathOnly(flow: FlowSummary): string {
  return (flow.path ?? '').split('?')[0];
}

export default function LiveTraffic() {
  const { sessionId, session, run, notify } = useApp();
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [flows, setFlows] = useState<FlowSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Flow | null>(null);
  const [tab, setTab] = useState<Tab>('Overview');
  const [paused, setPaused] = useState(false);
  const [pending, setPending] = useState(0);
  const [clearedAt, setClearedAt] = useState<string | null>(null);
  const [hosts, setHosts] = useState<{ host: string | null; count: number }[]>([]);
  const [facets, setFacets] = useState<Facets>({ devices: [], apps: [] });
  const [actions, setActions] = useState<Action[]>([]);
  const loadingMore = useRef(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(filters.search), 300);
    return () => window.clearTimeout(timer);
  }, [filters.search]);

  const params = useMemo(() => ({
    session_id: sessionId,
    search: debouncedSearch.trim(),
    method: filters.method,
    status_group: filters.status_group,
    host: filters.host,
    category: filters.category,
    validation: filters.validation,
    action_id: filters.action_id,
    client: filters.client,
    app: filters.app,
    since: filters.since ? toIso(filters.since) : clearedAt,
    until: toIso(filters.until),
    sort: filters.sort,
    order: filters.order,
    summary: true,
  }), [clearedAt, debouncedSearch, filters, sessionId]);

  const filtersActive = Boolean(params.search || params.method || params.status_group || params.host || params.category
    || params.validation || params.action_id || params.client || params.app || params.until || filters.since || filters.sort !== 'timestamp' || filters.order !== 'desc');

  const load = useCallback(async () => {
    if (sessionId === null) return;
    setLoading(true);
    try {
      const page = await api<Page<FlowSummary>>(`/api/v1/flows?${query({ ...params, limit: PAGE_SIZE, offset: 0 })}`);
      setFlows(page.items);
      setTotal(page.total);
      setPending(0);
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Could not load flows.');
    } finally {
      setLoading(false);
    }
  }, [notify, params, sessionId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (sessionId === null) return;
    void api<{ host: string | null; count: number }[]>(`/api/v1/flows/hosts?session_id=${sessionId}`).then(setHosts).catch(() => setHosts([]));
    void api<Facets>(`/api/v1/flows/facets?session_id=${sessionId}`).then(setFacets).catch(() => undefined);
  }, [sessionId, total]);

  const loadActions = useCallback(async () => {
    if (sessionId === null) return;
    setActions(await api<Action[]>(`/api/v1/sessions/${sessionId}/actions`));
  }, [sessionId]);
  useEffect(() => { void loadActions().catch(() => setActions([])); }, [loadActions, total]);

  const loadMore = useCallback(async () => {
    if (loadingMore.current || flows.length >= total || sessionId === null) return;
    loadingMore.current = true;
    try {
      const page = await api<Page<FlowSummary>>(`/api/v1/flows?${query({ ...params, limit: PAGE_SIZE, offset: flows.length })}`);
      setFlows((current) => [...current, ...page.items.filter((item) => !current.some((existing) => existing.id === item.id))]);
      setTotal(page.total);
    } finally {
      loadingMore.current = false;
    }
  }, [flows.length, params, sessionId, total]);

  useLiveEvents((event) => {
    if (event.type !== 'flow.created' || Number(event.data.session_id) !== sessionId) return;
    if (event.data.action_id) void loadActions().catch(() => undefined);
    if (paused) {
      setPending((count) => count + 1);
      return;
    }
    if (filtersActive) {
      void load();
      return;
    }
    const item = event.data as unknown as FlowSummary;
    setFlows((current) => (current.some((existing) => existing.id === item.id) ? current : [item, ...current]));
    setTotal((count) => count + 1);
  });

  useEffect(() => {
    if (selectedId === null) {
      setDetail(null);
      return;
    }
    let active = true;
    api<Flow>(`/api/v1/flows/${selectedId}`).then((data) => { if (active) setDetail(data); })
      .catch((cause: Error) => notify(cause.message));
    return () => { active = false; };
  }, [notify, selectedId]);

  if (sessionId === null) return <NeedSession />;

  const actionName = (id: number | null) => actions.find((item) => item.id === id)?.name;
  const selectedIndex = flows.findIndex((flow) => flow.id === selectedId);
  const related = detail ? flows.filter((flow) => flow.id !== detail.id && flow.method === detail.method
    && flow.host === detail.host && pathOnly(flow) === pathOnly(detail)).slice(0, 20) : [];
  const setFilter = (key: keyof Filters, value: string) => setFilters((current) => ({ ...current, [key]: value }));

  const validateSelected = () => detail && run(async () => {
    const result = await post<{ results: Record<string, number>; note: string | null }>('/api/v1/validations/run',
      { session_id: sessionId, flow_ids: [detail.id] });
    if (result.note) notify(result.note, 'info');
    setDetail(await api<Flow>(`/api/v1/flows/${detail.id}`));
    void load();
  });

  return (
    <div className="traffic-page">
      <h1 className="sr-only">Live Traffic</h1>
      <DemoBanner show={session?.is_demo} />
      <ActionBar actions={actions} reload={loadActions} onRecorded={(action) => {
        setClearedAt(null);
        setFilters((current) => ({ ...current, action_id: String(action.id) }));
      }} />
      <div className="traffic-toolbar">
        <input aria-label="Search URL, host, path, method, status or body" placeholder="Search URL, host, path, method, status, body…"
          value={filters.search} onChange={(event) => setFilter('search', event.target.value)} />
        <select aria-label="Method" value={filters.method} onChange={(event) => setFilter('method', event.target.value)}>
          <option value="">All methods</option>
          {['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OTHER'].map((method) => <option key={method}>{method}</option>)}
        </select>
        <select aria-label="Status" value={filters.status_group} onChange={(event) => setFilter('status_group', event.target.value)}>
          <option value="">All statuses</option>
          <option value="success">2xx success</option>
          <option value="redirect">3xx redirect</option>
          <option value="client_error">4xx client error</option>
          <option value="server_error">5xx server error</option>
          <option value="network_error">Network error</option>
        </select>
        <select aria-label="Domain" value={filters.host} onChange={(event) => setFilter('host', event.target.value)}>
          <option value="">All domains</option>
          {hosts.filter((item) => item.host).map((item) => <option key={item.host} value={item.host ?? ''}>{item.host} ({item.count})</option>)}
        </select>
        <select aria-label="Capture outcome" value={filters.category} onChange={(event) => setFilter('category', event.target.value)}>
          <option value="">All capture outcomes</option>
          {Object.entries(CATEGORY_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="Validation" value={filters.validation} onChange={(event) => setFilter('validation', event.target.value)}>
          <option value="">Any validation</option>
          {['PASS', 'FAIL', 'WARNING', 'NOT_EVALUATED'].map((status) => <option key={status} value={status}>{status.replace('_', ' ')}</option>)}
        </select>
        <select aria-label="Action" value={filters.action_id} onChange={(event) => setFilter('action_id', event.target.value)}>
          <option value="">All actions</option>
          {actions.map((item) => <option key={item.id} value={item.id}>{item.active ? '● ' : ''}{item.name} ({item.flow_count})</option>)}
        </select>
        <select aria-label="Device" value={filters.client} onChange={(event) => setFilter('client', event.target.value)}>
          <option value="">All devices</option>
          {facets.devices.map((item) => <option key={item.value} value={item.value}>{item.value} ({item.count})</option>)}
        </select>
        <select aria-label="App" value={filters.app} onChange={(event) => setFilter('app', event.target.value)}>
          <option value="">All apps</option>
          {facets.apps.map((item) => <option key={item.value} value={item.value}>{item.value} ({item.count})</option>)}
        </select>
        <label className="inline-label">From<input type="datetime-local" value={filters.since} onChange={(event) => setFilter('since', event.target.value)} /></label>
        <label className="inline-label">To<input type="datetime-local" value={filters.until} onChange={(event) => setFilter('until', event.target.value)} /></label>
        <select aria-label="Sort" value={`${filters.sort}:${filters.order}`} onChange={(event) => {
          const [sort, order] = event.target.value.split(':');
          setFilters((current) => ({ ...current, sort, order }));
        }}>
          <option value="timestamp:desc">Newest first</option>
          <option value="timestamp:asc">Oldest first</option>
          <option value="duration:desc">Slowest first</option>
          <option value="duration:asc">Fastest first</option>
          <option value="status:desc">Status high→low</option>
          <option value="status:asc">Status low→high</option>
        </select>
        <button type="button" className="ghost" onClick={() => setFilters(EMPTY_FILTERS)} disabled={!filtersActive && !filters.search}>Reset</button>
        <button type="button" className={paused ? 'primary' : 'ghost'} onClick={() => { if (paused) void load(); setPaused(!paused); }}>
          {paused ? `Resume display${pending ? ` (${pending} new)` : ''}` : 'Pause display'}
        </button>
        {clearedAt ? (
          <button type="button" className="ghost" onClick={() => setClearedAt(null)}>Show cleared</button>
        ) : (
          <button type="button" className="ghost" onClick={() => {
            if (window.confirm('Hide all flows captured so far from this view? Nothing is deleted; use "Show cleared" to bring them back.')) {
              setClearedAt(new Date().toISOString());
              setSelectedId(null);
            }
          }}>Clear view</button>
        )}
      </div>

      <div className="three-panel">
        <section className="panel list-panel" aria-label="Captured requests">
          <div className="panel-title">
            <span>{total.toLocaleString()} flow{total === 1 ? '' : 's'}{clearedAt ? ' since clear' : ''}</span>
            {loading && <span className="spinner" aria-label="Loading" />}
          </div>
          {flows.length === 0 && !loading ? (
            <EmptyState title={filtersActive || clearedAt ? 'No flows match' : 'No traffic captured yet'}>
              {filtersActive || clearedAt ? 'Adjust or reset the filters.' : <>Start the proxy on <a href="#/proxy">Proxy Settings</a> and follow the <a href="#/setup">iPhone Setup</a> wizard.</>}
            </EmptyState>
          ) : (
            <VirtualList
              items={flows}
              rowHeight={58}
              label="Captured requests"
              getKey={(flow) => flow.id}
              selectedIndex={selectedIndex}
              onSelectIndex={(index) => setSelectedId(flows[index]?.id ?? null)}
              onNearEnd={() => { void loadMore(); }}
              render={(flow) => (
                <div className="flow-row">
                  <div className="flow-line">
                    <span className={`method m-${(flow.method ?? 'tls').toLowerCase()}`}>{flow.method ?? 'TLS'}</span>
                    <span className="flow-host">{flow.host ?? 'unknown host'}</span>
                    <span className={`code tone-${statusTone(flow.status_code, flow.error)}`}>
                      {flow.status_code ?? (flow.capture_category?.startsWith('tls') ? 'TLS' : flow.error ? 'ERR' : '—')}
                    </span>
                  </div>
                  <div className="flow-line small">
                    <span className="flow-path" title={flow.url ?? ''}>{flow.path ?? flow.url ?? ''}</span>
                    {flow.action_id && <span className="tag" title="Action">{actionName(flow.action_id) ?? 'action'}</span>}
                    <span className="muted">{formatMs(flow.duration_ms)}</span>
                    {flow.validation_status && <StatusBadge status={flow.validation_status} />}
                  </div>
                </div>
              )}
            />
          )}
        </section>

        <section className="panel center-panel" aria-label="Selected request overview">
          {!detail ? <EmptyState title="Select a request">Use the list or the ↑/↓ keys.</EmptyState> : (
            <>
              <div className="overview-head">
                <span className={`method m-${(detail.method ?? 'tls').toLowerCase()}`}>{detail.method ?? 'TLS'}</span>
                <span className={`code big tone-${statusTone(detail.status_code, detail.error)}`}>{detail.status_code ?? 'No response'}</span>
                <StatusBadge status={detail.validation_status} />
              </div>
              <p className="url-line"><code>{detail.url}</code> <CopyButton value={detail.url ?? ''} label="Copy URL" /></p>
              {detail.error && <div className="notice bad">{detail.error}</div>}
              {detail.capture_category === 'tls_client_rejected' && (
                <div className="notice warn">
                  The device or app rejected the proxy certificate for this host, so only connection metadata exists. If other HTTPS
                  hosts decrypt fine, this host likely uses certificate pinning. This tool does not bypass pinning — request an
                  owner-approved test build for inspection. Further connections from this device to this host are tunnelled
                  without interception so the app keeps working (shown as "TLS passthrough").
                </div>
              )}
              {detail.capture_category === 'tls_passthrough' && (
                <div className="notice warn">
                  Tunnelled without interception because this device had already refused the proxy certificate for this host.
                  The app works, but no request or response content was captured. To inspect it, use a build that trusts the
                  proxy CA (or a rooted device/emulator with the CA in the system store), then restart the proxy.
                </div>
              )}
              <dl className="kv">
                <dt>Captured</dt><dd>{formatTime(detail.timestamp)}</dd>
                <dt>Duration</dt><dd>{formatMs(detail.duration_ms)}</dd>
                <dt>Outcome</dt><dd>{CATEGORY_LABELS[detail.capture_category ?? ''] ?? detail.capture_category ?? 'Unknown'}</dd>
                <dt>Request</dt><dd>{formatBytes(detail.request_size_bytes)} · {detail.request_content_type ?? 'no content type'}</dd>
                <dt>Response</dt><dd>{formatBytes(detail.response_size_bytes)} · {detail.content_type ?? 'no content type'}</dd>
                <dt>Protocol</dt><dd>{detail.http_version ?? 'Unknown'}{detail.is_https ? ' over TLS' : ''}</dd>
                <dt>Device IP</dt><dd>{detail.client_address ?? 'Unknown'}</dd>
                <dt>App</dt><dd title={detail.user_agent ?? ''}>{detail.client_app ?? 'Unidentified'}{detail.client_platform ? ` · ${detail.client_platform === 'ios' ? 'iOS' : 'Android'}` : ''} <span className="muted small">(from User-Agent)</span></dd>
                <dt>Action</dt><dd>{actionName(detail.action_id) ?? '—'}</dd>
              </dl>
              <div className="button-row">
                <button type="button" onClick={() => void validateSelected()}>Run validations on this flow</button>
                <button type="button" className="ghost" onClick={() => void run(async () => {
                  const report = await post<{ download_url: string }>('/api/v1/reports', { session_id: sessionId, format: 'html', flow_ids: [detail.id] });
                  window.open(`http://127.0.0.1:8000${report.download_url}?inline=true`, '_blank', 'noopener');
                }, 'Evidence report created')}>Export evidence</button>
              </div>
              <h3>Other calls to this endpoint <span className="muted">(in loaded list)</span></h3>
              {related.length === 0 ? <p className="muted">None found among loaded flows.</p> : (
                <ul className="related">
                  {related.map((flow) => (
                    <li key={flow.id}>
                      <button type="button" className="link" onClick={() => setSelectedId(flow.id)}>
                        <span className={`code tone-${statusTone(flow.status_code, flow.error)}`}>{flow.status_code ?? 'ERR'}</span>
                        {formatTime(flow.timestamp)} · {formatMs(flow.duration_ms)}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>

        <section className="panel detail-panel" aria-label="Request and response inspector">
          {!detail ? <EmptyState title="Inspector">Details of the selected request appear here.</EmptyState> : (
            <>
              <div className="tabs" role="tablist" aria-label="Inspector tabs">
                {TABS.map((name) => (
                  <button key={name} type="button" role="tab" aria-selected={tab === name} className={tab === name ? 'active' : ''}
                    onClick={() => setTab(name)}>{name}</button>
                ))}
              </div>
              <div className="tab-body" role="tabpanel">
                <InspectorTab tab={tab} flow={detail} />
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

function HeadersTable({ headers, empty }: { headers: Record<string, string> | null; empty: string }) {
  if (headers === null) return <div className="notice">{empty}</div>;
  const entries = Object.entries(headers);
  if (entries.length === 0) return <div className="notice">No headers.</div>;
  return (
    <>
      <div className="toolbar"><span className="spacer" />
        <CopyButton value={entries.map(([key, value]) => `${key}: ${value}`).join('\n')} label="Copy all" />
      </div>
      <table className="kv-table">
        <tbody>
          {entries.map(([key, value]) => (
            <tr key={key}>
              <th>{key}</th>
              <td className={value === '[REDACTED]' ? 'redacted' : ''}>{value}</td>
              <td className="narrow"><CopyButton value={value} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function rawExchange(flow: Flow): string {
  const pathPart = flow.path ?? '/';
  const lines = [`${flow.method} ${pathPart} ${flow.http_version ?? 'HTTP/1.1'}`];
  Object.entries(flow.request_headers ?? {}).forEach(([key, value]) => lines.push(`${key}: ${value}`));
  lines.push('', flow.request_body ?? (flow.request_size_bytes ? `[body not stored: ${flow.body_note ?? ''}]` : ''), '');
  if (flow.status_code !== null) {
    lines.push(`${flow.http_version ?? 'HTTP/1.1'} ${flow.status_code}`);
    Object.entries(flow.response_headers ?? {}).forEach(([key, value]) => lines.push(`${key}: ${value}`));
    lines.push('', flow.response_body ?? `[body not stored: ${flow.body_note ?? ''}]`);
  } else {
    lines.push(`[no response: ${flow.error ?? 'unknown'}]`);
  }
  return lines.join('\n');
}

function InspectorTab({ tab, flow }: { tab: Tab; flow: Flow }) {
  if (!flow.method && tab !== 'Overview' && tab !== 'Timing') {
    return <div className="notice">This is a TLS connection that was not decrypted; no HTTP {tab.toLowerCase()} exists.</div>;
  }
  switch (tab) {
    case 'Overview':
      return (
        <dl className="kv">
          <dt>Method</dt><dd>{flow.method ?? '—'}</dd>
          <dt>Full URL</dt><dd className="break">{flow.url} <CopyButton value={flow.url ?? ''} /></dd>
          <dt>Host</dt><dd>{flow.host}</dd>
          <dt>Path</dt><dd className="break">{flow.path}</dd>
          <dt>Status</dt><dd>{flow.status_code ?? 'No response'}</dd>
          <dt>Content type</dt><dd>{flow.content_type ?? '—'}</dd>
          <dt>User-Agent</dt><dd className="break">{flow.user_agent || '—'}</dd>
          <dt>Flow ID</dt><dd><code>{flow.flow_id}</code> (#{flow.id})</dd>
          {flow.tls_info && <><dt>TLS</dt><dd className="break">{Object.entries(flow.tls_info).filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join(' · ')}</dd></>}
          {flow.body_note && <><dt>Body notes</dt><dd>{flow.body_note}</dd></>}
        </dl>
      );
    case 'Request Headers':
      return <HeadersTable headers={flow.request_headers} empty="Request headers were not captured." />;
    case 'Response Headers':
      return <HeadersTable headers={flow.response_headers} empty="No response was received, so there are no response headers." />;
    case 'Query Parameters':
      if (!flow.query_params || flow.query_params.length === 0) return <div className="notice">No query parameters.</div>;
      return (
        <table className="kv-table">
          <tbody>
            {flow.query_params.map(([key, value], index) => (
              <tr key={`${key}-${index}`}><th>{key}</th><td className={value === '[REDACTED]' ? 'redacted' : ''}>{value || <span className="muted">(empty)</span>}</td>
                <td className="narrow"><CopyButton value={value} /></td></tr>
            ))}
          </tbody>
        </table>
      );
    case 'Request Body':
      return <BodyView body={flow.request_body} contentType={flow.request_content_type} truncated={flow.request_body_truncated}
        note={flow.request_size_bytes === 0 ? null : flow.body_note} />;
    case 'Response Body':
      if (flow.status_code === null) return <div className="notice">No response was received{flow.error ? `: ${flow.error}` : '.'}</div>;
      return <BodyView body={flow.response_body} contentType={flow.content_type} truncated={flow.response_body_truncated} note={flow.body_note} />;
    case 'Timing':
      return (
        <div>
          <dl className="kv">
            <dt>Request started</dt><dd>{formatTime(flow.timestamp)}</dd>
            <dt>Total duration</dt><dd>{formatMs(flow.duration_ms)}</dd>
          </dl>
          {flow.duration_ms !== null && (
            <div className="timing-bar" aria-hidden="true"><span style={{ width: `${Math.min(100, flow.duration_ms / 30)}%` }} /></div>
          )}
          <p className="muted">Measured by the proxy from the first request byte to the last response byte. Per-phase timing
            (DNS, TLS handshake, time-to-first-byte) is not recorded; values include Wi-Fi latency between the iPhone and PC.</p>
        </div>
      );
    case 'Validation Results':
      return (
        <div>
          {(flow.validations ?? []).length === 0 ? <div className="notice">NOT EVALUATED — no enabled rule matched this flow yet.</div> : (
            <table className="data-table">
              <thead><tr><th>Rule</th><th>Status</th><th>Message</th></tr></thead>
              <tbody>{flow.validations!.map((item) => (
                <tr key={item.rule_id}><td>{item.rule_name}</td><td><StatusBadge status={item.status} /></td><td>{item.message}</td></tr>
              ))}</tbody>
            </table>
          )}
          {(flow.findings ?? []).length > 0 && <>
            <h3>Findings</h3>
            {flow.findings!.map((finding) => (
              <div key={finding.finding_id} className="finding-mini">
                <strong>{finding.finding_id}</strong> {finding.rule_name} — expected {finding.expected}, actual {finding.actual}
              </div>
            ))}
          </>}
        </div>
      );
    case 'Raw Exchange':
      return (
        <div>
          <div className="toolbar"><span className="muted">Reconstructed from stored (redacted) data — not byte-exact.</span><span className="spacer" />
            <CopyButton value={rawExchange(flow)} label="Copy raw" /></div>
          <pre className="code">{rawExchange(flow)}</pre>
        </div>
      );
    default:
      return null;
  }
}
