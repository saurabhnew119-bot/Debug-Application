import { useCallback, useEffect, useState } from 'react';
import { CopyButton, PageHeader } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api, post, put } from '../services/api';
import type { ProxyStatus, Settings } from '../types';

export function useNetwork() {
  const [addresses, setAddresses] = useState<string[]>([]);
  useEffect(() => {
    void api<{ addresses: string[] }>('/api/v1/network').then((data) => setAddresses(data.addresses)).catch(() => setAddresses([]));
  }, []);
  return addresses;
}

/** Start/stop controls shared by the Proxy Settings page and the setup wizard. */
export function ProxyControls({ compact = false }: { compact?: boolean }) {
  const { proxy, setProxy, sessionId, session, run, refreshProxy } = useApp();
  const addresses = useNetwork();
  const [host, setHost] = useState('');
  const [port, setPort] = useState(8080);
  const [busy, setBusy] = useState(false);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);

  useEffect(() => { void api<Settings>('/api/v1/settings').then(setSettings).catch(() => undefined); }, []);
  useEffect(() => {
    if (proxy.running && proxy.host) setHost(proxy.host);
    else setHost((current) => current || addresses[0] || '');
    if (proxy.running && proxy.port) setPort(proxy.port);
  }, [addresses, proxy.host, proxy.port, proxy.running]);

  const needsAck = settings !== null && !settings.sensitive_capture_acknowledged;
  const call = async (path: string, body?: unknown) => {
    setBusy(true);
    setProxy({ ...proxy, status: path.endsWith('stop') ? proxy.status : 'starting' });
    await run(async () => {
      if (needsAck && body) {
        if (!acknowledged) throw new Error('Confirm the authorization and sensitive-data notice before starting capture.');
        setSettings(await put<Settings>('/api/v1/settings', { ...settings, sensitive_capture_acknowledged: true }));
      }
      setProxy(await post<ProxyStatus>(path, body));
    });
    await refreshProxy().catch(() => undefined);
    setBusy(false);
  };
  const payload = { session_id: sessionId, host, port };
  const endpoint = proxy.running && proxy.host ? `${proxy.host}:${proxy.port}` : host ? `${host}:${port}` : '';

  return (
    <div className={`panel proxy-controls ${compact ? 'compact' : ''}`}>
      <div className="panel-title">
        <span>Proxy</span>
        <span className={`badge proxy-${proxy.status}`}>{busy && proxy.status === 'starting' ? 'Starting' : proxy.status}</span>
      </div>
      <div className="form-grid">
        <label>Capture session
          <input value={session ? `${session.name}${session.is_demo ? ' (DEMO)' : ''}` : 'None selected'} readOnly />
        </label>
        <label>PC private LAN address
          <select value={host} onChange={(event) => setHost(event.target.value)} disabled={proxy.running}>
            {addresses.length === 0 && <option value="">No private IPv4 address found</option>}
            {addresses.map((address) => <option key={address} value={address}>{address}</option>)}
          </select>
        </label>
        <label>Port
          <input type="number" min={1024} max={65535} value={port} disabled={proxy.running}
            onChange={(event) => setPort(Number(event.target.value) || 8080)} />
        </label>
      </div>
      {endpoint && (
        <div className="endpoint">
          <span>Device Wi-Fi proxy → Host <code>{proxy.host ?? host}</code> Port <code>{proxy.port ?? port}</code></span>
          <CopyButton value={proxy.host ?? host} label="Copy IP" />
          <CopyButton value={`http://${endpoint}`} label="Copy proxy URL" />
        </div>
      )}
      {needsAck && !proxy.running && (
        <label className="checkbox">
          <input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />
          I am authorized to inspect this app's traffic. Captured traffic may contain personal data; common secrets are redacted
          before storage, but I will handle sessions and exports as sensitive.
        </label>
      )}
      <div className="button-row">
        <button type="button" className="primary" disabled={busy || proxy.running || !host || sessionId === null}
          onClick={() => void call('/api/v1/proxy/start', payload)}>Start proxy</button>
        <button type="button" disabled={busy || !proxy.running || sessionId === null}
          onClick={() => void call('/api/v1/proxy/restart', payload)}>Restart</button>
        <button type="button" className="danger" disabled={busy || !proxy.running} onClick={() => void call('/api/v1/proxy/stop')}>Stop proxy</button>
      </div>
      {sessionId === null && <p className="field-error">Select or create a session first.</p>}
      {proxy.running && proxy.session_id !== sessionId && (
        <p className="notice warn">The proxy is capturing into session #{proxy.session_id}, not the selected session. Stop and restart to switch.</p>
      )}
      {proxy.error && <div className="notice bad" role="alert"><strong>Proxy error:</strong> {proxy.error}</div>}
      {!compact && (
        <dl className="kv">
          <dt>Process</dt><dd>{proxy.pid ? `mitmdump PID ${proxy.pid}` : 'not running'}</dd>
          <dt>Active connections</dt><dd>{proxy.active_connections ?? (proxy.running ? 'unavailable' : '—')}</dd>
          <dt>CA certificate</dt><dd>{proxy.ca_certificate_present ? 'generated (data\\mitmproxy, private key stays local)' : 'created on first start'}</dd>
        </dl>
      )}
    </div>
  );
}

export default function ProxySettings() {
  const { proxy } = useApp();
  const [logs, setLogs] = useState('');
  const [firewall, setFirewall] = useState<{ allow: string; remove: string } | null>(null);
  const loadLogs = useCallback(() => {
    void api<{ text: string }>('/api/v1/proxy/logs').then((data) => setLogs(data.text)).catch(() => setLogs(''));
  }, []);
  useEffect(() => {
    loadLogs();
    void api<{ firewall_commands: { allow: string; remove: string } }>('/api/v1/diagnostics')
      .then((data) => setFirewall(data.firewall_commands)).catch(() => undefined);
  }, [loadLogs, proxy.status]);

  return (
    <div className="page">
      <PageHeader title="Proxy Settings" subtitle="mitmproxy (mitmdump) managed by the local backend." />
      <div className="grid-2">
        <ProxyControls />
        <div className="panel">
          <div className="panel-title"><span>Network exposure</span></div>
          <ul className="bullets">
            <li>The proxy listens only on the selected private LAN address — never 0.0.0.0 or a public IP.</li>
            <li><strong>Any device on the same LAN that can reach this port can use the proxy.</strong> Use a trusted Wi-Fi network and stop the proxy when not testing.</li>
            <li>The dashboard and API listen on 127.0.0.1 only and reject other hosts.</li>
            <li>Never create router port-forwarding or a Public-profile firewall rule for this port.</li>
            <li>Phones cannot use <code>localhost</code>; they must use the PC's LAN address shown on the left.</li>
          </ul>
          <h3>Windows Firewall (elevated PowerShell)</h3>
          <p className="muted">Allow the port on the Private profile, local subnet only. Remove it after testing.</p>
          {firewall && (<>
            <pre className="code small">{firewall.allow}</pre><CopyButton value={firewall.allow} label="Copy allow rule" />
            <pre className="code small">{firewall.remove}</pre><CopyButton value={firewall.remove} label="Copy remove rule" />
          </>)}
          <p className="muted">If you change the port, change <code>-LocalPort</code> accordingly. If Windows marks the Wi-Fi as Public,
            set it to Private (Settings → Network &amp; internet → Wi-Fi → network properties) or the Private rule will not apply.</p>
        </div>
      </div>
      <div className="panel">
        <div className="panel-title"><span>Proxy log (tail)</span><button type="button" className="ghost small" onClick={loadLogs}>Refresh</button></div>
        <pre className="code log">{logs || 'No proxy log yet.'}</pre>
      </div>
    </div>
  );
}
