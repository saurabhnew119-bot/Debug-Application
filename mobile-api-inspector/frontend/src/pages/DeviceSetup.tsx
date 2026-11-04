import { Fragment, useCallback, useEffect, useState } from 'react';
import { CopyButton, NeedSession, PageHeader } from '../components/common';
import { useApp, useLiveEvents } from '../hooks/useApp';
import { api, query } from '../services/api';
import type { CaptureHealth, FlowSummary, Page } from '../types';
import { formatTime, statusTone } from '../utils/format';
import { ProxyControls } from './ProxySettings';

type Os = 'ios' | 'android';
const STEPS = ['Connect', 'Certificate', 'Verify capture', 'Launch app', 'Finish'];
const TEST_HOSTS = ['neverssl.com', 'example.com', 'httpbin.org'];
const BROWSER: Record<Os, string> = { ios: 'Safari', android: 'Chrome' };

export default function DeviceSetup() {
  const { sessionId, session, proxy } = useApp();
  const [os, setOs] = useState<Os>(session?.platform === 'android' ? 'android' : 'ios');
  const [step, setStep] = useState(0);
  const [health, setHealth] = useState<CaptureHealth | null>(null);
  const [recent, setRecent] = useState<FlowSummary[]>([]);
  const [certConfirmed, setCertConfirmed] = useState(false);
  const [startedAt] = useState(() => new Date().toISOString());

  useEffect(() => { if (session) setOs(session.platform === 'android' ? 'android' : 'ios'); }, [session]);

  const refresh = useCallback(async () => {
    if (sessionId === null) return;
    const [healthData, page] = await Promise.all([
      api<CaptureHealth>(`/api/v1/sessions/${sessionId}/capture-health`),
      api<Page<FlowSummary>>(`/api/v1/flows?${query({ session_id: sessionId, limit: 15, summary: true, since: startedAt })}`),
    ]);
    setHealth(healthData);
    setRecent(page.items);
  }, [sessionId, startedAt]);

  useEffect(() => { void refresh().catch(() => undefined); }, [refresh]);
  useLiveEvents((event) => { if (event.type === 'flow.created') void refresh().catch(() => undefined); });

  if (sessionId === null) return <NeedSession />;
  const endpointHost = proxy.host ?? 'PC-LAN-IP';
  const endpointPort = proxy.port ?? 8080;
  const testFlow = recent.find((flow) => TEST_HOSTS.some((host) => flow.host?.endsWith(host)));
  const httpsVerified = health?.https_verified ?? false;
  const rejected = health?.tls_rejected_hosts ?? [];
  const browser = BROWSER[os];
  const device = os === 'ios' ? 'iPhone' : 'Android device';

  return (
    <div className="page">
      <PageHeader title="Device Setup" subtitle="Route an authorized iPhone or Android device's Wi-Fi traffic through this PC. Nothing on the device is configured automatically." />
      <div className="segmented platform-tabs" role="group" aria-label="Device platform">
        <button type="button" className={os === 'ios' ? 'active' : ''} onClick={() => setOs('ios')}>iPhone / iPad (iOS)</button>
        <button type="button" className={os === 'android' ? 'active' : ''} onClick={() => setOs('android')}>Android</button>
      </div>
      <ol className="stepper" aria-label="Setup steps">
        {STEPS.map((name, index) => (
          <li key={name}>
            <button type="button" className={index === step ? 'active' : index < step ? 'done' : ''} aria-current={index === step ? 'step' : undefined}
              onClick={() => setStep(index)}>{index + 1}. {name}</button>
          </li>
        ))}
      </ol>

      {step === 0 && (
        <div className="grid-2">
          <ProxyControls compact />
          <div className="panel">
            <div className="panel-title"><span>Step 1 — Point the {device}'s Wi-Fi proxy at this PC</span></div>
            <ol className="steps">
              <li>Connect the {device} to the <strong>same Wi-Fi network</strong> as this PC. Guest networks often isolate devices — avoid them.</li>
              <li>Start the proxy (left). Use the PC's <strong>LAN address</strong>; the device cannot reach <code>localhost</code>.</li>
              {os === 'ios' ? (<>
                <li><strong>Settings → Wi-Fi →</strong> tap <strong>ⓘ</strong> next to the connected network.</li>
                <li>Scroll to <strong>HTTP Proxy → Configure Proxy → Manual</strong>.</li>
              </>) : (<>
                <li><strong>Settings → Network &amp; internet → Internet / Wi-Fi</strong> → tap the gear (or long-press) on the connected network → <strong>Edit</strong> (pencil).</li>
                <li>Open <strong>Advanced options → Proxy → Manual</strong>. (Samsung: Wi-Fi → network → <em>View more</em> → Proxy.) Names vary by vendor.</li>
              </>)}
              <li>{os === 'ios' ? 'Server' : 'Proxy hostname'}: <code>{endpointHost}</code> <CopyButton value={endpointHost} label="Copy" /> · Port: <code>{endpointPort}</code>
                {os === 'ios' ? ' · Authentication: off.' : ' · leave bypass list empty.'} Tap <strong>Save</strong>.</li>
            </ol>
            <p className="muted">Reachability from the device cannot be checked from the PC. It is confirmed in step 3 when a real request arrives.</p>
            <button type="button" className="primary" onClick={() => setStep(1)}>Next</button>
          </div>
        </div>
      )}

      {step === 1 && (
        <div className="panel">
          <div className="panel-title"><span>Step 2 — Install and trust the mitmproxy certificate (for HTTPS)</span></div>
          {os === 'ios' ? (
            <ol className="steps">
              <li>With the proxy running and the iPhone using it, open <strong>Safari</strong> → <code>http://mitm.it</code>. If the page says traffic is not passing through mitmproxy, recheck step 1.</li>
              <li>Tap the <strong>Apple / iOS</strong> option and <strong>Allow</strong> the profile download.</li>
              <li><strong>Settings → General → VPN &amp; Device Management</strong> (older iOS: <em>Profiles</em>) → <em>mitmproxy</em> → <strong>Install</strong>.</li>
              <li><strong>Settings → General → About → Certificate Trust Settings</strong> → turn on <strong>full trust</strong> for <em>mitmproxy</em>. Without this step HTTPS is not decrypted.</li>
            </ol>
          ) : (
            <ol className="steps">
              <li>With the proxy running and the device using it, open <strong>Chrome</strong> → <code>http://mitm.it</code> → tap <strong>Android</strong> to download <code>mitmproxy-ca-cert.cer</code>.</li>
              <li><strong>Settings → Security &amp; privacy → More security settings → Encryption &amp; credentials → Install a certificate → CA certificate</strong> → <em>Install anyway</em> → choose the downloaded file. (Older Android: Security → Install from storage.)</li>
              <li>Confirm it under <strong>Trusted credentials → User</strong>.</li>
              <li><strong>Important:</strong> apps targeting Android 7+ ignore user-installed CAs by default. Only builds whose <code>network_security_config</code> trusts user CAs (typically debug/QA builds) can be decrypted. Chrome trusts it, so use Chrome to verify setup.</li>
            </ol>
          )}
          <div className={`notice ${httpsVerified ? 'good' : rejected.length ? 'warn' : ''}`}>
            {httpsVerified ? 'Technically verified: at least one HTTPS request in this session was decrypted, so the device trusts the proxy CA.'
              : rejected.length ? `Not verified: the device refused the proxy certificate for ${rejected.map(([host]) => host).join(', ')}.`
                : `Not yet verified. Open any https:// site in ${browser}; a decrypted request will verify trust automatically.`}
          </div>
          {!httpsVerified && (
            <label className="checkbox"><input type="checkbox" checked={certConfirmed} onChange={(event) => setCertConfirmed(event.target.checked)} />
              I installed and trusted the certificate (user-confirmed, not technically verified)</label>
          )}
          <p className="muted">The CA private key stays in <code>data\mitmproxy</code> on this PC and is never exported. Remove the certificate from the device when testing is done.</p>
          <div className="button-row"><button type="button" onClick={() => setStep(0)}>Back</button>
            <button type="button" className="primary" onClick={() => setStep(2)}>Next</button></div>
        </div>
      )}

      {step === 2 && (
        <div className="panel">
          <div className="panel-title"><span>Step 3 — Verify capture with a test page</span></div>
          <p>In {browser} on the {device}, open <code>http://neverssl.com</code> (plain HTTP), then <code>https://example.com</code> (HTTPS).</p>
          <div className={`notice ${testFlow ? 'good' : ''}`}>
            {testFlow ? <>Captured a real request: <code>{testFlow.method} {testFlow.url}</code> → {testFlow.status_code ?? testFlow.error ?? 'no response'}
              {' '}at {formatTime(testFlow.timestamp)} from {testFlow.client_address ?? 'unknown device'} ({testFlow.client_app ?? 'unidentified client'}).</>
              : 'Waiting for a request to one of the test sites…'}
          </div>
          <p className="muted">A working connection only proves the device routes through the proxy. It does not guarantee the target app's traffic is
            decryptable — apps can pin certificates, use custom trust, VPNs, or protocols the proxy cannot inspect.</p>
          <div className="button-row"><button type="button" onClick={() => setStep(1)}>Back</button>
            <button type="button" className="primary" onClick={() => setStep(3)}>Next</button></div>
        </div>
      )}

      {step === 3 && (
        <div className="grid-2">
          <div className="panel">
            <div className="panel-title"><span>Step 4 — Use the target app</span></div>
            <p>Open the app you are authorized to test. To capture one specific step, go to <a href="#/traffic">Live Traffic</a>, type an action name
              (e.g. "Login"), press <strong>Start action</strong>, perform it on the device, then <strong>Stop action</strong>.</p>
            {recent.length === 0 ? <p className="muted">No requests since this wizard opened.</p> : (
              <ul className="mini-flows">
                {recent.map((flow) => (
                  <li key={flow.id}><span className={`code tone-${statusTone(flow.status_code, flow.error)}`}>{flow.status_code ?? (flow.method ? 'ERR' : 'TLS')}</span>
                    <span className="method">{flow.method ?? 'TLS'}</span> <span className="break">{flow.host}{flow.path?.split('?')[0]}</span>
                    {flow.client_app && <span className="tag">{flow.client_app}</span>}</li>
                ))}
              </ul>
            )}
            {(health?.client_apps.length ?? 0) > 0 && <>
              <h3>Apps detected in this session (from User-Agent)</h3>
              <ul className="bullets">{health!.client_apps.map(([app, count]) => <li key={app}>{app} — {count}</li>)}</ul>
            </>}
          </div>
          <div className="panel">
            <div className="panel-title"><span>No traffic, or not what you expected?</span></div>
            <ul className="bullets">
              <li>Proxy not running or capturing another session → check the proxy badge in the top bar.</li>
              <li>Nothing at all → proxy host/port typo, different Wi-Fi, client isolation, or Windows Firewall (see Proxy Settings).</li>
              <li>The browser works but the app shows errors / <strong>TLS refused</strong> rows →
                {os === 'android' ? ' the app does not trust user CAs (normal for Android 7+ release builds) or pins certificates.' : ' the app likely pins certificates.'}
                {' '}This tool does not bypass that; ask the app owner for a QA build.</li>
              <li>App works but its traffic is missing → it may bypass the system proxy (custom networking, VPN, HTTP/3 over UDP, mobile data).</li>
              {os === 'ios' ? <li>Turn off iCloud Private Relay / Limit IP Address Tracking for this Wi-Fi.</li>
                : <li>Turn off "Private DNS" or any VPN / data-saver app while testing.</li>}
            </ul>
            {health?.likely_causes.map((cause) => <div key={cause} className="notice warn">{cause}</div>)}
            <div className="button-row"><button type="button" onClick={() => setStep(2)}>Back</button>
              <button type="button" className="primary" onClick={() => setStep(4)}>Next</button></div>
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="panel">
          <div className="panel-title"><span>Step 5 — Setup summary</span></div>
          <dl className="kv">
            <dt>Flows in session</dt><dd>{health?.total ?? 0}</dd>
            <dt>HTTPS trust</dt><dd>{httpsVerified ? 'Verified by a decrypted request' : certConfirmed ? 'User-confirmed (not verified)' : 'Not verified'}</dd>
            <dt>Platforms seen</dt><dd>{Object.entries(health?.platforms ?? {}).map(([name, count]) => `${name === 'ios' ? 'iOS' : 'Android'} (${count})`).join(', ') || '—'}</dd>
            {health?.categories.map((item) => <Fragment key={item.category}><dt>{item.label}</dt><dd>{item.count}</dd></Fragment>)}
            <dt>Device addresses seen</dt><dd>{health?.client_addresses.map(([address, count]) => `${address} (${count})`).join(', ') || '—'}</dd>
          </dl>
          <p className="muted">After testing: use <strong>End session</strong> (top bar) to stop capture and wipe this session's data, then
            {os === 'ios'
              ? <> set the iPhone's Configure Proxy back to <strong>Off</strong> and remove the profile (Settings → General → VPN &amp; Device Management → mitmproxy → Remove Profile).</>
              : <> set the Wi-Fi proxy back to <strong>None</strong> and remove the certificate (Encryption &amp; credentials → User credentials / Trusted credentials → User).</>}
          </p>
          <a className="button primary" href="#/traffic">Open Live Traffic</a>
        </div>
      )}
    </div>
  );
}
