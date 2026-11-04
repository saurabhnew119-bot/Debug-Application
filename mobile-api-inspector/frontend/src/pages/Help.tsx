import { useCallback, useEffect, useState } from 'react';
import { Loading, PageHeader } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api } from '../services/api';
import type { CaptureHealth } from '../types';

interface Diagnostics { checks: { name: string; ok: boolean; detail: string }[] }

export default function Help() {
  const { sessionId } = useApp();
  const [diag, setDiag] = useState<Diagnostics | null>(null);
  const [health, setHealth] = useState<CaptureHealth | null>(null);
  const [source, setSource] = useState<'backend' | 'proxy'>('backend');
  const [logs, setLogs] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setDiag(await api<Diagnostics>('/api/v1/diagnostics'));
      if (sessionId !== null) setHealth(await api<CaptureHealth>(`/api/v1/sessions/${sessionId}/capture-health`));
      setError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Diagnostics failed.');
    }
  }, [sessionId]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    void api<{ text: string }>(`/api/v1/diagnostics/logs?source=${source}`).then((data) => setLogs(data.text)).catch(() => setLogs(''));
  }, [source, diag]);

  return (
    <div className="page">
      <PageHeader title="Help & Diagnostics" actions={<button type="button" onClick={() => void load()}>Re-run checks</button>} />
      {error && <div className="notice bad">{error}</div>}
      <div className="grid-2">
        <div className="panel">
          <div className="panel-title"><span>Environment checks</span></div>
          {!diag ? <Loading /> : (
            <ul className="checks">
              {diag.checks.map((check) => (
                <li key={check.name} className={check.ok ? 'ok' : 'fail'}>
                  <span aria-hidden="true">{check.ok ? '✔' : '✖'}</span> <strong>{check.name}</strong>
                  <span className="sr-only">{check.ok ? 'passed' : 'failed'}</span>
                  <div className="muted small break">{check.detail}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="panel">
          <div className="panel-title"><span>What this session's capture can and cannot show</span></div>
          {health ? (<>
            <ul className="bullets">
              {health.categories.map((item) => <li key={item.category}><strong>{item.count}</strong> {item.label}</li>)}
              {health.undecodable_bodies > 0 && <li><strong>{health.undecodable_bodies}</strong> bodies could not be decoded as text</li>}
            </ul>
            {health.tls_rejected_hosts.length > 0 && <>
              <h3>Hosts that refused the proxy certificate</h3>
              <ul className="bullets mono">{health.tls_rejected_hosts.map(([host, count]) => <li key={host}>{host} ({count})</li>)}</ul>
            </>}
            {health.likely_causes.map((cause) => <div key={cause} className="notice warn">{cause}</div>)}
            <h3>Limitations</h3>
            <ul className="bullets">{health.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
          </>) : <p className="muted">Select a session to see its capture diagnostics.</p>}
        </div>
      </div>
      <div className="panel">
        <div className="panel-title"><span>Troubleshooting</span></div>
        <dl className="faq">
          <dt>The proxy will not start</dt>
          <dd>Port in use → choose another port or close the other program (<code>netstat -ano | findstr :8080</code>). "Not assigned to this PC" → the Wi-Fi address changed; reload Proxy Settings and pick the current address.</dd>
          <dt>The iPhone shows "no internet" when the proxy is set</dt>
          <dd>The iPhone cannot reach the PC: Windows Firewall blocks the port, the Wi-Fi is marked Public, the networks differ, or the router isolates clients. See Proxy Settings for firewall commands.</dd>
          <dt><code>mitm.it</code> says traffic is not passing through mitmproxy</dt>
          <dd>The iPhone proxy setting is off or points to the wrong IP/port, or the proxy is stopped.</dd>
          <dt>Safari HTTPS works, but the app's HTTPS fails or shows only "TLS refused"</dt>
          <dd>The app likely uses certificate pinning or its own trust store. That is a deliberate security control; this tool does not bypass it. Ask the app owner for a debug/QA build that trusts user-installed CAs.</dd>
          <dt>The app works but none of its requests appear</dt>
          <dd>It may ignore the Wi-Fi HTTP proxy (custom networking, VPN, HTTP/3/QUIC, or cellular fallback). Disable cellular data for the app and iCloud Private Relay while testing.</dd>
          <dt>Bodies show "not available"</dt>
          <dd>Bodies over 256 KB, binary content (images, protobuf) and non-UTF-8 text are stored as metadata only. The note on the flow says which.</dd>
        </dl>
        <p className="muted">Detailed guides: <code>docs\iphone-setup.md</code>, <code>docs\troubleshooting.md</code>, <code>docs\security.md</code>. API reference: <a href="http://127.0.0.1:8000/docs" target="_blank" rel="noopener noreferrer">http://127.0.0.1:8000/docs</a>.</p>
      </div>
      <div className="panel">
        <div className="panel-title">
          <span>Logs</span>
          <div className="segmented" role="group" aria-label="Log source">
            <button type="button" className={source === 'backend' ? 'active' : ''} onClick={() => setSource('backend')}>Backend</button>
            <button type="button" className={source === 'proxy' ? 'active' : ''} onClick={() => setSource('proxy')}>Proxy</button>
          </div>
        </div>
        <pre className="code log">{logs || 'No log output yet.'}</pre>
      </div>
    </div>
  );
}
