import { useEffect, useState } from 'react';
import { EmptyState, PageHeader } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api, del, patch, post } from '../services/api';
import type { Platform, Session } from '../types';
import { formatMs, formatTime } from '../utils/format';

type SessionForm = Pick<Session, 'name' | 'platform' | 'app_name' | 'app_version' | 'environment' | 'device_model' | 'os_version' | 'scenario' | 'notes'>;
const EMPTY: SessionForm = { name: '', platform: 'ios', app_name: '', app_version: '', environment: '', device_model: '', os_version: '', scenario: '', notes: '' };

interface Comparison {
  only_in_first: string[];
  only_in_second: string[];
  common: { endpoint: string; calls: number[]; median_ms: (number | null)[]; failed: number[]; status_codes: Record<string, number>[];
    status_changed: boolean; fields_added: string[]; fields_removed: string[]; changed: boolean }[];
}

function SessionFields({ value, onChange }: { value: SessionForm; onChange: (value: SessionForm) => void }) {
  const field = (key: keyof SessionForm, label: string, placeholder = '') => (
    <label>{label}<input value={(value[key] as string | null) ?? ''} placeholder={placeholder} onChange={(event) => onChange({ ...value, [key]: event.target.value })} /></label>
  );
  return (
    <div className="form-grid">
      {field('name', 'Session name *', 'Checkout regression – build 512')}
      <label>Platform
        <select value={value.platform} onChange={(event) => onChange({ ...value, platform: event.target.value as Platform })}>
          <option value="ios">iOS</option><option value="android">Android</option><option value="both">Android + iOS</option>
        </select>
      </label>
      {field('app_name', 'Application')}
      {field('app_version', 'App version', '5.12.0 (512)')}
      {field('environment', 'Environment', 'staging')}
      {field('device_model', 'Device model', 'iPhone 15 Pro')}
      {field('os_version', 'iOS version', '18.1')}
      <label className="wide">Test scenario<textarea rows={2} value={value.scenario ?? ''} onChange={(event) => onChange({ ...value, scenario: event.target.value })} /></label>
      <label className="wide">Notes<textarea rows={2} value={value.notes ?? ''} onChange={(event) => onChange({ ...value, notes: event.target.value })} /></label>
    </div>
  );
}

function clean(form: SessionForm) {
  return Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value === '' ? null : value]));
}

export default function Sessions() {
  const { sessions, sessionId, setSessionId, reloadSessions, run, proxy } = useApp();
  const [form, setForm] = useState<SessionForm | null>(null);
  const [editing, setEditing] = useState<{ id: number; form: SessionForm } | null>(null);
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<Session[] | null>(null);
  const [compareIds, setCompareIds] = useState<[string, string]>(['', '']);
  const [comparison, setComparison] = useState<Comparison | null>(null);

  useEffect(() => {
    if (!search.trim()) { setResults(null); return undefined; }
    const timer = window.setTimeout(() => {
      void api<Session[]>(`/api/v1/sessions?q=${encodeURIComponent(search)}`).then(setResults).catch(() => setResults([]));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [search, sessions]);

  const list = results ?? sessions;

  return (
    <div className="page">
      <PageHeader title="Sessions" subtitle="Each capture session stores its flows, validation results and findings."
        actions={<>
          <button type="button" className="primary" onClick={() => setForm({ ...EMPTY, name: `iOS QA ${new Date().toLocaleString()}` })}>New session</button>
          <button type="button" className="ghost" onClick={() => void run(async () => {
            const demo = await post<Session>('/api/v1/demo-session');
            await reloadSessions();
            setSessionId(demo.id);
          }, 'Demo session created (synthetic data, clearly labelled)')}>Create demo session</button>
        </>} />

      {form && (
        <div className="panel editor">
          <div className="panel-title"><span>New capture session</span></div>
          <SessionFields value={form} onChange={setForm} />
          <p className="muted small">Device and app details are entered manually; the proxy cannot reliably detect them.</p>
          <div className="button-row">
            <button type="button" className="primary" disabled={!form.name.trim()} onClick={() => void run(async () => {
              const created = await post<Session>('/api/v1/sessions', clean(form));
              await reloadSessions();
              setSessionId(created.id);
              setForm(null);
            }, 'Session created and selected')}>Create</button>
            <button type="button" className="ghost" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </div>
      )}

      {editing && (
        <div className="panel editor">
          <div className="panel-title"><span>Edit session #{editing.id}</span></div>
          <SessionFields value={editing.form} onChange={(value) => setEditing({ ...editing, form: value })} />
          <div className="button-row">
            <button type="button" className="primary" onClick={() => void run(async () => {
              await patch(`/api/v1/sessions/${editing.id}`, clean(editing.form));
              await reloadSessions();
              setEditing(null);
            }, 'Session saved')}>Save</button>
            <button type="button" className="ghost" onClick={() => setEditing(null)}>Cancel</button>
          </div>
        </div>
      )}

      <div className="toolbar">
        <input aria-label="Search sessions" placeholder="Search name, app, environment, device, notes…" value={search} onChange={(event) => setSearch(event.target.value)} />
      </div>
      {list.length === 0 ? <EmptyState title={search ? 'No sessions match' : 'No sessions yet'}>Create a session before starting the proxy.</EmptyState> : (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th /><th>Name</th><th>Platform</th><th>App / version</th><th>Environment</th><th>Device</th><th>Flows</th><th>Created</th><th /></tr></thead>
            <tbody>
              {list.map((item) => (
                <tr key={item.id} className={item.id === sessionId ? 'selected-row' : ''}>
                  <td>{item.id === sessionId ? <span className="badge badge-pass">Selected</span> : <button type="button" className="ghost small" onClick={() => setSessionId(item.id)}>Select</button>}</td>
                  <td><strong>{item.name}</strong>{item.is_demo && <span className="badge demo">DEMO</span>}
                    {item.scenario && <div className="muted small">{item.scenario}</div>}</td>
                  <td>{item.platform}</td>
                  <td>{item.app_name ?? '—'} {item.app_version ?? ''}</td>
                  <td>{item.environment ?? '—'}</td>
                  <td>{[item.device_model, item.os_version].filter(Boolean).join(' · ') || '—'}</td>
                  <td>{item.flow_count ?? 0}</td>
                  <td>{formatTime(item.created_at)}</td>
                  <td className="actions">
                    <button type="button" className="ghost small" onClick={() => setEditing({ id: item.id, form: {
                      name: item.name, platform: item.platform, app_name: item.app_name ?? '', app_version: item.app_version ?? '',
                      environment: item.environment ?? '', device_model: item.device_model ?? '', os_version: item.os_version ?? '',
                      scenario: item.scenario ?? '', notes: item.notes ?? '' } })}>Edit</button>
                    <a className="button ghost small" href="#/reports" onClick={() => setSessionId(item.id)}>Export</a>
                    <button type="button" className="ghost small danger-text" disabled={proxy.running && proxy.session_id === item.id} onClick={() => {
                      if (window.confirm(`Permanently delete "${item.name}" with its ${item.flow_count ?? 0} flows, validation results and findings?`)) {
                        void run(async () => { await del(`/api/v1/sessions/${item.id}`); await reloadSessions(); }, 'Session deleted');
                      }
                    }}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="panel">
        <div className="panel-title"><span>Compare sessions</span></div>
        <div className="toolbar">
          {[0, 1].map((index) => (
            <select key={index} aria-label={index === 0 ? 'Baseline session' : 'Comparison session'} value={compareIds[index]}
              onChange={(event) => { const next = [...compareIds] as [string, string]; next[index] = event.target.value; setCompareIds(next); }}>
              <option value="">{index === 0 ? 'Baseline (A)…' : 'Compare with (B)…'}</option>
              {sessions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          ))}
          <button type="button" disabled={!compareIds[0] || !compareIds[1] || compareIds[0] === compareIds[1]}
            onClick={() => void run(async () => setComparison(await api<Comparison>(`/api/v1/sessions/compare?first=${compareIds[0]}&second=${compareIds[1]}`)))}>Compare</button>
        </div>
        {comparison && (
          <div>
            <div className="grid-2">
              <div><h3>Only in A ({comparison.only_in_first.length})</h3><ul className="bullets mono">{comparison.only_in_first.map((item) => <li key={item}>{item}</li>)}</ul></div>
              <div><h3>Only in B ({comparison.only_in_second.length})</h3><ul className="bullets mono">{comparison.only_in_second.map((item) => <li key={item}>{item}</li>)}</ul></div>
            </div>
            <h3>Endpoints in both ({comparison.common.length}, {comparison.common.filter((item) => item.changed).length} changed)</h3>
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Endpoint</th><th>Calls A/B</th><th>Median A/B</th><th>Failed A/B</th><th>Status codes A → B</th><th>Response fields</th></tr></thead>
                <tbody>
                  {comparison.common.map((item) => (
                    <tr key={item.endpoint} className={item.changed ? 'changed-row' : ''}>
                      <td className="break"><code>{item.endpoint}</code></td>
                      <td>{item.calls.join(' / ')}</td>
                      <td>{item.median_ms.map(formatMs).join(' / ')}</td>
                      <td>{item.failed.join(' / ')}</td>
                      <td>{JSON.stringify(item.status_codes[0])} → {JSON.stringify(item.status_codes[1])}</td>
                      <td>{item.fields_added.length ? `+ ${item.fields_added.join(', ')} ` : ''}{item.fields_removed.length ? `− ${item.fields_removed.join(', ')}` : ''}
                        {!item.fields_added.length && !item.fields_removed.length && <span className="muted">no top-level change</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
