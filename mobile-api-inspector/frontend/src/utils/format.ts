export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'Unknown';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(2)} MB`;
}

export function formatMs(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : `${Math.round(value)} ms`;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return 'Unknown';
  // Backend timestamps are UTC; values without an offset are treated as UTC too.
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
  return date.toLocaleString(undefined, { hour12: false });
}

export function statusTone(code: number | null | undefined, error?: string | null): string {
  if (code === null || code === undefined) return error ? 'bad' : 'muted';
  if (code >= 500) return 'bad';
  if (code >= 400) return 'warn';
  if (code >= 300) return 'info';
  return 'good';
}

export function tryParseJson(text: string | null | undefined): { ok: true; value: unknown } | { ok: false } {
  if (text === null || text === undefined || text.trim() === '') return { ok: false };
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch {
    return { ok: false };
  }
}

export const CATEGORY_LABELS: Record<string, string> = {
  http: 'HTTP captured',
  https_decrypted: 'HTTPS decrypted',
  tls_client_rejected: 'TLS refused (metadata only)',
  tls_passthrough: 'TLS passthrough (app works, not decrypted)',
  tls_upstream_failed: 'Upstream TLS failure',
  network_error: 'Network error',
};

export async function copyText(value: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return false;
  }
}
