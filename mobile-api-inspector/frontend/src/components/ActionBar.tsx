import { useEffect, useState } from 'react';
import { useApp } from '../hooks/useApp';
import { post } from '../services/api';
import type { Action } from '../types';

function elapsed(since: string): string {
  const start = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(since) ? since : `${since}Z`).getTime();
  const seconds = Math.max(0, Math.floor((Date.now() - start) / 1000));
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
}

/**
 * Marks a time window for one user action on the device ("Login", "Add to cart").
 * Requests that start inside the window are tagged with the action and can be filtered, validated and exported.
 */
export function ActionBar({ actions, reload, onRecorded }: {
  actions: Action[]; reload: () => Promise<void>; onRecorded: (action: Action) => void;
}) {
  const { sessionId, proxy, run } = useApp();
  const [name, setName] = useState('');
  const [, tick] = useState(0);
  const active = actions.find((item) => item.active) ?? null;

  useEffect(() => {
    if (!active) return undefined;
    const timer = window.setInterval(() => tick((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, [active]);

  if (sessionId === null) return null;
  const capturing = proxy.running && proxy.session_id === sessionId;

  const start = () => run(async () => {
    const label = name.trim() || `Action ${actions.length + 1}`;
    await post<Action>(`/api/v1/sessions/${sessionId}/actions`, { name: label });
    setName('');
    await reload();
  });
  const stop = () => active && run(async () => {
    const result = await post<Action>(`/api/v1/actions/${active.id}/stop`);
    await reload();
    onRecorded(result);
  }, `"${active.name}" recorded`);

  return (
    <div className={`action-bar ${active ? 'recording' : ''}`} role="region" aria-label="Action recording">
      {active ? (
        <>
          <span className="rec-dot" aria-hidden="true" />
          <span>Recording <strong>{active.name}</strong> · {active.flow_count} request{active.flow_count === 1 ? '' : 's'} · {elapsed(active.started_at)}</span>
          <span className="muted small">Perform the step on the device now, then stop.</span>
          <span className="spacer" />
          <button type="button" className="danger" onClick={() => void stop()}>Stop action</button>
        </>
      ) : (
        <>
          <input aria-label="Action name" placeholder="Action name, e.g. Login, Add to cart, Checkout" value={name}
            onChange={(event) => setName(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') void start(); }} />
          <button type="button" className="primary" onClick={() => void start()}>● Start action</button>
          <span className="muted small">
            {capturing ? 'Start, perform the step on the device, then stop to see only its requests and responses.'
              : 'The proxy is not capturing into this session — start it first or no requests will be recorded.'}
          </span>
        </>
      )}
    </div>
  );
}
