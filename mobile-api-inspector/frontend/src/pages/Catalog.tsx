import { useCallback, useEffect, useState } from 'react';
import { DemoBanner, EmptyState, NeedSession, PageHeader } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api, post } from '../services/api';
import type { CatalogEntry } from '../types';
import { formatMs, formatTime, statusTone } from '../utils/format';

type SortKey = 'calls' | 'failed' | 'median_ms' | 'validation_failures' | 'last_seen';

export default function Catalog() {
  const { sessionId, session, run, notify } = useApp();
  const [entries, setEntries] = useState<CatalogEntry[]>([]);
  const [strategy, setStrategy] = useState<'smart' | 'exact'>('smart');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<SortKey>('calls');
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (sessionId === null) return;
    setLoading(true);
    try {
      setEntries(await api<CatalogEntry[]>(`/api/v1/sessions/${sessionId}/catalog?strategy=${strategy}`));
    } finally {
      setLoading(false);
    }
  }, [sessionId, strategy]);
  useEffect(() => { void run(load); }, [load, run]);

  if (sessionId === null) return <NeedSession />;
  const visible = entries
    .filter((entry) => !search || entry.endpoint.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => sort === 'last_seen' ? b.last_seen.localeCompare(a.last_seen) : ((b[sort] ?? -1) as number) - ((a[sort] ?? -1) as number));

  return (
    <div className="page">
      <DemoBanner show={session?.is_demo} />
      <PageHeader title="API Catalog" subtitle={<>Endpoints grouped from captured traffic. P95 is shown only with ≥ 20 timed samples.</>}
        actions={<button type="button" className="ghost" onClick={() => void run(load)}>Refresh</button>} />
      <div className="toolbar">
        <input aria-label="Search endpoints" placeholder="Filter endpoints…" value={search} onChange={(event) => setSearch(event.target.value)} />
        <label className="inline-label">Grouping
          <select value={strategy} onChange={(event) => setStrategy(event.target.value as 'smart' | 'exact')}>
            <option value="smart">Smart: merge numeric/UUID/hex/token IDs</option>
            <option value="exact">Exact paths (no merging)</option>
          </select>
        </label>
        <label className="inline-label">Sort
          <select value={sort} onChange={(event) => setSort(event.target.value as SortKey)}>
            <option value="calls">Most calls</option><option value="failed">Most failures</option>
            <option value="median_ms">Slowest (median)</option><option value="validation_failures">Most validation failures</option>
            <option value="last_seen">Most recent</option>
          </select>
        </label>
      </div>
      <p className="muted small">Smart grouping replaces only segments that are clearly identifiers (e.g. <code>/users/42</code> → <code>/users/{'{id}'}</code>); named segments such as <code>/users/me</code> stay separate.</p>
      {visible.length === 0 ? <EmptyState title={loading ? 'Loading…' : 'No endpoints captured'}>Captured HTTP requests are grouped here.</EmptyState> : (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>Endpoint</th><th>Calls</th><th>OK</th><th>Failed</th><th>Latest</th><th>Avg</th><th>Median</th><th>P95</th><th>Top codes</th><th>Rule failures</th><th>Last seen</th><th /></tr></thead>
            <tbody>
              {visible.map((entry) => (
                <tr key={entry.endpoint}>
                  <td className="break"><span className={`method m-${entry.method.toLowerCase()}`}>{entry.method}</span> <code>{entry.host}{entry.path}</code></td>
                  <td>{entry.calls}</td>
                  <td>{entry.successful}</td>
                  <td className={entry.failed ? 'tone-bad' : ''}>{entry.failed}</td>
                  <td><span className={`code tone-${statusTone(entry.latest_status)}`}>{entry.latest_status ?? '—'}</span></td>
                  <td>{formatMs(entry.avg_ms)}</td>
                  <td>{formatMs(entry.median_ms)}</td>
                  <td title={entry.p95_ms === null ? `Only ${entry.timed_samples} timed samples` : ''}>{entry.p95_ms === null ? 'n/a' : formatMs(entry.p95_ms)}</td>
                  <td>{entry.status_codes.map(([code, count]) => `${code}×${count}`).join(' ')}</td>
                  <td className={entry.validation_failures ? 'tone-bad' : ''}>{entry.validation_failures}</td>
                  <td>{formatTime(entry.last_seen)}</td>
                  <td><button type="button" className="ghost small" onClick={() => void run(async () => {
                    const result = await post<{ results: Record<string, number>; note: string | null }>('/api/v1/validations/run',
                      { session_id: sessionId, endpoint: entry.endpoint, include_sequence: false });
                    if (result.note) notify(result.note, 'info');
                    else notify(`PASS ${result.results.PASS} · FAIL ${result.results.FAIL} · WARNING ${result.results.WARNING} · NOT EVALUATED ${result.results.NOT_EVALUATED}`, 'success');
                    await load();
                  })}>Validate group</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
