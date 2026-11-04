import { useEffect, useRef, useState } from 'react';
import { useApp } from '../hooks/useApp';
import { post } from '../services/api';

interface EndResult { flows_deleted: number; proxy_stopped: boolean; log_files_cleared: boolean; note: string | null }

/** Ends the selected session: optional export, then stop capture and permanently delete its captured data and logs. */
export function EndSessionButton() {
  const { session, sessionId, proxy, reloadSessions, setSessionId, refreshProxy, notify } = useApp();
  const dialog = useRef<HTMLDialogElement>(null);
  const [exportFirst, setExportFirst] = useState(true);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (open) dialog.current?.showModal();
    else dialog.current?.close();
  }, [open]);

  if (sessionId === null || !session) return null;
  const capturing = proxy.running && proxy.session_id === sessionId;

  const end = async () => {
    setBusy(true);
    try {
      const exported: string[] = [];
      if (exportFirst && (session.flow_count ?? 0) > 0) {
        for (const format of ['xlsx', 'html']) {
          const report = await post<{ name: string }>('/api/v1/reports', { session_id: sessionId, format });
          exported.push(report.name);
        }
      }
      const result = await post<EndResult>(`/api/v1/sessions/${sessionId}/end`);
      setOpen(false);
      const remaining = await reloadSessions();
      setSessionId(remaining[0]?.id ?? null);
      await refreshProxy().catch(() => undefined);
      notify(
        `Session ended: ${result.flows_deleted} captured request(s) deleted${result.proxy_stopped ? ', proxy stopped' : ''}`
          + `${result.log_files_cleared ? ', proxy log and capture file cleared' : ''}.`
          + `${exported.length ? ` Reports kept: ${exported.join(', ')}.` : ''}${result.note ? ` ${result.note}` : ''}`,
        'success',
      );
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Ending the session failed; nothing was deleted.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button type="button" className="ghost danger-text" onClick={() => setOpen(true)}>End session</button>
      <dialog ref={dialog} className="modal" aria-labelledby="end-session-title" onClose={() => setOpen(false)}>
        <h2 id="end-session-title">End session “{session.name}”?</h2>
        <p>This will{capturing ? ' stop the proxy and' : ''} <strong>permanently delete</strong> this session's
          {' '}{session.flow_count ?? 0} captured request/response record(s), validation results, findings and action markers,
          and clear the proxy log and capture file.</p>
        <p className="muted small">Other saved sessions, your validation rules and previously exported reports are kept.</p>
        <label className="checkbox">
          <input type="checkbox" checked={exportFirst} onChange={(event) => setExportFirst(event.target.checked)}
            disabled={(session.flow_count ?? 0) === 0} />
          Export an Excel and an HTML report first (saved in Reports)
        </label>
        <div className="button-row">
          <button type="button" className="danger" disabled={busy} onClick={() => void end()}>
            {busy ? 'Ending…' : 'End session and delete data'}
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
        </div>
      </dialog>
    </>
  );
}
