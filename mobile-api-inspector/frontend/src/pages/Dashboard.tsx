import { useCallback, useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { DemoBanner, EmptyState, Loading, NeedSession, PageHeader, Stat } from '../components/common';
import { useApp, useLiveEvents } from '../hooks/useApp';
import { api } from '../services/api';
import type { Analytics, CaptureHealth } from '../types';
import { formatMs } from '../utils/format';

const STATUS_COLORS: Record<string, string> = {
  '2xx': 'var(--good)', '3xx': 'var(--info)', '4xx': 'var(--warn)', '5xx': 'var(--bad)', 'No response': 'var(--muted)', '1xx': 'var(--info)',
};
const VALIDATION_COLORS: Record<string, string> = {
  PASS: 'var(--good)', FAIL: 'var(--bad)', WARNING: 'var(--warn)', NOT_EVALUATED: 'var(--muted)',
};

function Chart({ title, children, empty }: { title: string; children: JSX.Element; empty: boolean }) {
  return (
    <div className="panel chart">
      <div className="panel-title"><span>{title}</span></div>
      {empty ? <p className="muted">No data yet.</p> : <ResponsiveContainer width="100%" height={220}>{children}</ResponsiveContainer>}
    </div>
  );
}

export default function Dashboard() {
  const { sessionId, session, proxy } = useApp();
  const [data, setData] = useState<Analytics | null>(null);
  const [health, setHealth] = useState<CaptureHealth | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (sessionId === null) return;
    try {
      const [analytics, capture] = await Promise.all([
        api<Analytics>(`/api/v1/sessions/${sessionId}/analytics`),
        api<CaptureHealth>(`/api/v1/sessions/${sessionId}/capture-health`),
      ]);
      setData(analytics);
      setHealth(capture);
      setError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load analytics.');
    }
  }, [sessionId]);

  useEffect(() => { setData(null); void load(); }, [load]);
  // Refresh at most every 3 s while flows stream in.
  const [dirty, setDirty] = useState(false);
  useLiveEvents((event) => { if (event.type === 'flow.created') setDirty(true); });
  useEffect(() => {
    if (!dirty) return undefined;
    const timer = window.setTimeout(() => { setDirty(false); void load(); }, 3000);
    return () => window.clearTimeout(timer);
  }, [dirty, load]);

  if (sessionId === null) return <NeedSession />;
  if (error) return <div className="notice bad">{error}</div>;
  if (!data || !health) return <Loading />;
  const t = data.totals;

  return (
    <div className="page">
      <DemoBanner show={session?.is_demo} />
      <PageHeader title="Dashboard" subtitle={<>Session <strong>{session?.name}</strong> · all figures computed from captured records.</>} />
      <div className="stats">
        <Stat label="Flows captured" value={t.flows} />
        <Stat label="Endpoints" value={t.endpoints} />
        <Stat label="HTTP failures (4xx/5xx/network)" value={t.failures} tone={t.failures ? 'bad' : ''} />
        <Stat label={`Slow (> ${data.slow_threshold_ms} ms)`} value={t.slow} tone={t.slow ? 'warn' : ''} />
        <Stat label="Findings" value={t.findings} tone={t.findings ? 'bad' : ''} />
        <Stat label="Median / P95" value={`${formatMs(t.median_ms)} / ${t.p95_ms === null ? 'n/a' : formatMs(t.p95_ms)}`} />
        <Stat label="Proxy" value={proxy.running ? `Running · ${proxy.host}:${proxy.port}` : proxy.status} tone={proxy.running ? 'good' : proxy.error ? 'bad' : ''} />
      </div>
      {t.flows === 0 ? (
        <EmptyState title="No traffic in this session yet">
          Follow <a href="#/setup">iPhone Setup</a> to route the device through the proxy, then use the app.
        </EmptyState>
      ) : (<>
        <div className="panel">
          <div className="panel-title"><span>Capture outcome</span></div>
          <div className="category-row">
            {health.categories.map((item) => <div key={item.category} className={`category cat-${item.category}`}><strong>{item.count}</strong><span>{item.label}</span></div>)}
          </div>
          {health.likely_causes.map((cause) => <div key={cause} className="notice warn">{cause}</div>)}
        </div>
        <div className="chart-grid">
          <Chart title="Traffic over time (per minute)" empty={data.traffic_over_time.length === 0}>
            <LineChart data={data.traffic_over_time}>
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
              <XAxis dataKey="minute" tickFormatter={(value: string) => value.slice(11)} stroke="var(--muted)" fontSize={11} />
              <YAxis allowDecimals={false} stroke="var(--muted)" fontSize={11} />
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
              <Line dataKey="count" stroke="var(--accent)" strokeWidth={2} dot={false} name="Flows" />
            </LineChart>
          </Chart>
          <Chart title="HTTP status distribution" empty={data.status_distribution.length === 0}>
            <PieChart>
              <Pie data={data.status_distribution} dataKey="count" nameKey="group" innerRadius={50} outerRadius={85} label={({ group, count }) => `${group}: ${count}`}>
                {data.status_distribution.map((item) => <Cell key={item.group} fill={STATUS_COLORS[item.group] ?? 'var(--accent)'} />)}
              </Pie>
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
            </PieChart>
          </Chart>
          <Chart title="Response-time distribution" empty={data.duration_histogram.every((item) => item.count === 0)}>
            <BarChart data={data.duration_histogram}>
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
              <XAxis dataKey="bucket" stroke="var(--muted)" fontSize={11} />
              <YAxis allowDecimals={false} stroke="var(--muted)" fontSize={11} />
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
              <Bar dataKey="count" fill="var(--accent)" name="Requests" />
            </BarChart>
          </Chart>
          <Chart title="Validation results (flows)" empty={data.validation_distribution.length === 0}>
            <BarChart data={data.validation_distribution}>
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
              <XAxis dataKey="status" stroke="var(--muted)" fontSize={11} />
              <YAxis allowDecimals={false} stroke="var(--muted)" fontSize={11} />
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
              <Bar dataKey="count" name="Flows">
                {data.validation_distribution.map((item) => <Cell key={item.status} fill={VALIDATION_COLORS[item.status] ?? 'var(--accent)'} />)}
              </Bar>
            </BarChart>
          </Chart>
          <Chart title="Slowest endpoints (median ms)" empty={data.slowest_endpoints.length === 0}>
            <BarChart data={data.slowest_endpoints} layout="vertical" margin={{ left: 10 }}>
              <XAxis type="number" stroke="var(--muted)" fontSize={11} />
              <YAxis type="category" dataKey="endpoint" width={220} stroke="var(--muted)" fontSize={10} tickFormatter={(value: string) => value.length > 38 ? `…${value.slice(-37)}` : value} />
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
              <Bar dataKey="median_ms" fill="var(--warn)" name="Median ms" />
            </BarChart>
          </Chart>
          <Chart title="Most frequently failing endpoints" empty={data.failing_endpoints.length === 0}>
            <BarChart data={data.failing_endpoints} layout="vertical" margin={{ left: 10 }}>
              <XAxis type="number" allowDecimals={false} stroke="var(--muted)" fontSize={11} />
              <YAxis type="category" dataKey="endpoint" width={220} stroke="var(--muted)" fontSize={10} tickFormatter={(value: string) => value.length > 38 ? `…${value.slice(-37)}` : value} />
              <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
              <Bar dataKey="failed" fill="var(--bad)" name="Failed calls" />
            </BarChart>
          </Chart>
        </div>
      </>)}
    </div>
  );
}
