import { Fragment, useCallback, useEffect, useState } from 'react';
import { DemoBanner, EmptyState, NeedSession, PageHeader, SeverityBadge, StatusBadge } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api, del, query } from '../services/api';
import type { Finding, Page } from '../types';
import { formatTime } from '../utils/format';

export default function Findings() {
  const { sessionId, session, run } = useApp();
  const [status, setStatus] = useState('');
  const [severity, setSeverity] = useState('');
  const [kind, setKind] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState<Page<Finding> | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (sessionId === null) return;
    setPage(await api<Page<Finding>>(`/api/v1/findings?${query({ session_id: sessionId, status, severity, kind, limit: 5000 })}`));
  }, [kind, sessionId, severity, status]);
  useEffect(() => { void run(load); }, [load, run]);

  if (sessionId === null) return <NeedSession />;
  const items = (page?.items ?? []).filter((item) => !search
    || `${item.finding_id} ${item.rule_name} ${item.endpoint} ${item.actual}`.toLowerCase().includes(search.toLowerCase()));

  return (
    <div className="page">
      <DemoBanner show={session?.is_demo} />
      <PageHeader title="Findings" subtitle="Validation failures and warnings, each linked to the captured flow that produced it."
        actions={<button type="button" className="ghost danger-text" disabled={!page?.total} onClick={() => {
          if (window.confirm('Delete all findings for this session? Flows and rules are kept; re-run validations to regenerate.')) {
            void run(async () => { await del(`/api/v1/findings?session_id=${sessionId}`); await load(); });
          }
        }}>Clear findings</button>} />
      <div className="toolbar">
        <input aria-label="Search findings" placeholder="Search finding ID, rule, endpoint…" value={search} onChange={(event) => setSearch(event.target.value)} />
        <select aria-label="Status" value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">FAIL + WARNING</option><option>FAIL</option><option>WARNING</option>
        </select>
        <select aria-label="Severity" value={severity} onChange={(event) => setSeverity(event.target.value)}>
          <option value="">All severities</option>{['critical', 'high', 'medium', 'low', 'info'].map((item) => <option key={item}>{item}</option>)}
        </select>
        <select aria-label="Kind" value={kind} onChange={(event) => setKind(event.target.value)}>
          <option value="">Rules + sequence</option><option value="rule">Rule findings</option><option value="sequence">Sequence findings</option>
        </select>
      </div>
      {items.length === 0 ? (
        <EmptyState title="No findings">
          {page?.total ? 'No findings match the filters.' : <>Create rules on <a href="#/rules">Validation Rules</a> and run them against this session.</>}
        </EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>ID</th><th>Status</th><th>Severity</th><th>Rule</th><th>Endpoint</th><th>Expected</th><th>Actual</th><th>Reproducibility</th><th>Flow</th></tr></thead>
            <tbody>
              {items.map((finding) => (
                <Fragment key={finding.finding_id}>
                  <tr className="clickable" tabIndex={0} aria-expanded={open === finding.finding_id}
                    onClick={() => setOpen(open === finding.finding_id ? null : finding.finding_id)}
                    onKeyDown={(event) => { if (event.key === 'Enter') setOpen(open === finding.finding_id ? null : finding.finding_id); }}>
                    <td><code>{finding.finding_id}</code></td>
                    <td><StatusBadge status={finding.status} /></td>
                    <td><SeverityBadge severity={finding.severity} /></td>
                    <td>{finding.rule_name}</td>
                    <td className="break"><code>{finding.endpoint}</code></td>
                    <td className="break">{finding.expected}</td>
                    <td className="break">{finding.actual}</td>
                    <td>{finding.reproducibility}</td>
                    <td>{finding.flow_id ? `#${finding.flow_id}` : '—'}</td>
                  </tr>
                  {open === finding.finding_id && (
                    <tr className="detail-row">
                      <td colSpan={9}>
                        <div className="grid-2">
                          <div>
                            <h3>Evidence</h3>
                            <p className="muted">Flow time: {formatTime(finding.timestamp)}</p>
                            <pre className="code small">{JSON.stringify(finding.evidence, null, 2)}</pre>
                          </div>
                          <div>
                            <h3>Suggested investigation</h3>
                            <ul className="bullets">{finding.suggestions.map((item) => <li key={item}>{item}</li>)}</ul>
                            <p className="muted">Open the related flow in Live Traffic and search for <code>{String(finding.evidence?.url ?? finding.endpoint ?? '')}</code>.</p>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
