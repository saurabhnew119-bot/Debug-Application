import { useCallback, useEffect, useState } from 'react';
import { DemoBanner, EmptyState, NeedSession, PageHeader } from '../components/common';
import { useApp } from '../hooks/useApp';
import { API_BASE, api, del, post, put } from '../services/api';
import type { Action, ReportFile, Settings } from '../types';
import { formatBytes, formatTime } from '../utils/format';

const FORMATS = [
  { value: 'xlsx', label: 'Excel (.xlsx) — summary, endpoints, findings, slow APIs, flows, evidence sheets' },
  { value: 'html', label: 'HTML — human-readable report with evidence' },
  { value: 'json', label: 'JSON — complete structured export' },
  { value: 'csv', label: 'CSV — one table' },
];

export default function Reports() {
  const { sessionId, session, run } = useApp();
  const [format, setFormat] = useState('xlsx');
  const [table, setTable] = useState('flows');
  const [flowIds, setFlowIds] = useState('');
  const [reports, setReports] = useState<ReportFile[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [redactKeys, setRedactKeys] = useState('');
  const [purgeDays, setPurgeDays] = useState(30);
  const [actions, setActions] = useState<Action[]>([]);
  const [actionId, setActionId] = useState('');

  const load = useCallback(async () => setReports(await api<ReportFile[]>('/api/v1/reports')), []);
  useEffect(() => {
    void run(load);
    void api<Settings>('/api/v1/settings').then((data) => { setSettings(data); setRedactKeys(data.extra_redact_keys.join(', ')); }).catch(() => undefined);
  }, [load, run]);
  useEffect(() => {
    setActionId('');
    if (sessionId !== null) void api<Action[]>(`/api/v1/sessions/${sessionId}/actions`).then(setActions).catch(() => setActions([]));
  }, [sessionId]);

  if (sessionId === null) return <NeedSession />;
  const selected = flowIds.split(/[\s,]+/).map(Number).filter((value) => Number.isInteger(value) && value > 0);

  const saveSettings = (next: Settings) => run(async () => setSettings(await put<Settings>('/api/v1/settings', next)), 'Settings saved');

  return (
    <div className="page">
      <DemoBanner show={session?.is_demo} />
      <PageHeader title="Reports" subtitle="Exports contain only stored (redacted) captured data. Files are saved locally in data\reports." />
      <div className="grid-2">
        <div className="panel">
          <div className="panel-title"><span>Generate report — {session?.name}</span></div>
          <label>Format
            <select value={format} onChange={(event) => setFormat(event.target.value)}>
              {FORMATS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </label>
          {format === 'csv' && (
            <label>CSV table
              <select value={table} onChange={(event) => setTable(event.target.value)}>
                <option value="flows">Request/response evidence (flows)</option><option value="findings">Validation findings</option>
                <option value="endpoints">Endpoint summary</option><option value="slow">Slow API report</option>
              </select>
            </label>
          )}
          <label>Action (optional)
            <select value={actionId} onChange={(event) => setActionId(event.target.value)}>
              <option value="">Whole session</option>
              {actions.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.flow_count} requests)</option>)}
            </select>
          </label>
          <label>Selected flow IDs (optional — blank exports the complete session)
            <input value={flowIds} placeholder="e.g. 12, 15, 40" disabled={Boolean(actionId)} onChange={(event) => setFlowIds(event.target.value)} />
          </label>
          <p className="muted small">{actionId ? `Only requests captured during "${actions.find((item) => String(item.id) === actionId)?.name}"` : selected.length ? `${selected.length} selected flow(s)` : 'Complete session'} · Flow IDs are shown as #id in Live Traffic.</p>
          <button type="button" className="primary" onClick={() => void run(async () => {
            await post('/api/v1/reports', { session_id: sessionId, format, table, action_id: actionId ? Number(actionId) : null,
              flow_ids: !actionId && selected.length ? selected : null });
            await load();
          }, 'Report generated')}>Generate</button>
        </div>
        {settings && (
          <div className="panel">
            <div className="panel-title"><span>Redaction &amp; data settings</span></div>
            <label>Extra sensitive field / header names (comma separated)
              <input value={redactKeys} placeholder="loyalty_number, x-device-id" onChange={(event) => setRedactKeys(event.target.value)} />
            </label>
            <p className="muted small">Applied at capture time (after the proxy restarts) and again on every export. Built-in: authorization, cookies, tokens,
              passwords, API keys, email, phone, names, address, date of birth, user/customer IDs.</p>
            <label className="checkbox"><input type="checkbox" checked={settings.export_omit_bodies}
              onChange={(event) => setSettings({ ...settings, export_omit_bodies: event.target.checked })} />Omit request/response bodies from exports</label>
            <label>Slow request threshold (ms)
              <input type="number" min={1} value={settings.slow_threshold_ms} onChange={(event) => setSettings({ ...settings, slow_threshold_ms: Number(event.target.value) || 1000 })} />
            </label>
            <label>Endpoint grouping
              <select value={settings.normalization} onChange={(event) => setSettings({ ...settings, normalization: event.target.value as Settings['normalization'] })}>
                <option value="smart">Smart (merge IDs)</option><option value="exact">Exact paths</option>
              </select>
            </label>
            <label className="checkbox"><input type="checkbox" checked={settings.auto_validate}
              onChange={(event) => setSettings({ ...settings, auto_validate: event.target.checked })} />Run enabled rules automatically on new flows</label>
            <button type="button" onClick={() => void saveSettings({
              ...settings, extra_redact_keys: redactKeys.split(',').map((key) => key.trim()).filter(Boolean),
            })}>Save settings</button>
            <h3>Retention</h3>
            <div className="toolbar">
              <label className="inline-label">Delete flows older than<input type="number" min={1} value={purgeDays} onChange={(event) => setPurgeDays(Number(event.target.value) || 30)} />days</label>
              <button type="button" className="danger" onClick={() => {
                if (window.confirm(`Permanently delete all captured flows older than ${purgeDays} days (all sessions)?`)) {
                  void run(async () => {
                    const result = await post<{ flows_deleted: number }>('/api/v1/maintenance/purge', { older_than_days: purgeDays });
                    window.alert(`Deleted ${result.flows_deleted} flow(s).`);
                  });
                }
              }}>Purge</button>
            </div>
          </div>
        )}
      </div>
      <div className="panel">
        <div className="panel-title"><span>Generated reports</span><button type="button" className="ghost small" onClick={() => void run(load)}>Refresh</button></div>
        {reports.length === 0 ? <EmptyState title="No reports yet" /> : (
          <table className="data-table">
            <thead><tr><th>File</th><th>Size</th><th>Created</th><th /></tr></thead>
            <tbody>
              {reports.map((report) => (
                <tr key={report.name}>
                  <td><code>{report.name}</code></td>
                  <td>{formatBytes(report.size_bytes)}</td>
                  <td>{formatTime(report.created_at)}</td>
                  <td className="actions">
                    {report.name.endsWith('.html') && <a className="button ghost small" href={`${API_BASE}/api/v1/reports/${report.name}?inline=true`} target="_blank" rel="noopener noreferrer">Open</a>}
                    <a className="button ghost small" href={`${API_BASE}/api/v1/reports/${report.name}`}>Download</a>
                    <button type="button" className="ghost small danger-text" onClick={() => {
                      if (window.confirm(`Delete ${report.name}?`)) void run(async () => { await del(`/api/v1/reports/${report.name}`); await load(); });
                    }}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
