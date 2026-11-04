import { ReactNode, useState } from 'react';
import { copyText } from '../utils/format';

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const value = status ?? 'NOT_EVALUATED';
  return <span className={`badge badge-${value.toLowerCase()}`}>{value.replace('_', ' ')}</span>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  return <span className={`badge severity-${severity}`}>{severity}</span>;
}

export function CopyButton({ value, label = 'Copy' }: { value: string; label?: string }) {
  const [state, setState] = useState<'idle' | 'done' | 'failed'>('idle');
  return (
    <button
      type="button"
      className="ghost small"
      aria-label={`${label} to clipboard`}
      onClick={async () => {
        setState((await copyText(value)) ? 'done' : 'failed');
        window.setTimeout(() => setState('idle'), 1500);
      }}
    >
      {state === 'done' ? 'Copied' : state === 'failed' ? 'Copy failed' : label}
    </button>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty-state" role="status">
      <strong>{title}</strong>
      {children && <div>{children}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="header-actions">{actions}</div>}
    </header>
  );
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <div className="loading" role="status" aria-live="polite"><span className="spinner" />{label}</div>;
}

export function NeedSession() {
  return (
    <EmptyState title="No session selected">
      Create or select a capture session in the top bar or on the <a href="#/sessions">Sessions</a> page.
    </EmptyState>
  );
}

export function DemoBanner({ show }: { show: boolean | undefined }) {
  if (!show) return null;
  return <div className="demo-banner" role="note">DEMO DATA — synthetic sample records, not captured from any device.</div>;
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className={`stat ${tone ?? ''}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
