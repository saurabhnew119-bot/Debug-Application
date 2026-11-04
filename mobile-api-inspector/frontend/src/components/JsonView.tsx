import { useState } from 'react';
import { CopyButton } from './common';

/** JSON path for a child key, in the same syntax the validation rules accept. */
function childPath(parent: string, key: string | number): string {
  if (typeof key === 'number') return `${parent}[${key}]`;
  return /^[A-Za-z_$][\w$-]*$/.test(key) ? `${parent}.${key}` : `${parent}['${key}']`;
}

function Primitive({ value }: { value: unknown }) {
  if (value === null) return <span className="j-null">null</span>;
  if (typeof value === 'string') return <span className="j-string">"{value}"</span>;
  if (typeof value === 'number') return <span className="j-number">{value}</span>;
  if (typeof value === 'boolean') return <span className="j-bool">{String(value)}</span>;
  return <span>{String(value)}</span>;
}

function Node({ name, value, path, depth }: { name: string | number | null; value: unknown; path: string; depth: number }) {
  const [open, setOpen] = useState(depth < 2);
  const isObject = value !== null && typeof value === 'object';
  const label = name === null ? null : (
    <span className="j-key" title={path}>{typeof name === 'number' ? name : `"${name}"`}: </span>
  );
  if (!isObject) {
    return (
      <div className="j-row">
        {label}<Primitive value={value} />
        <span className="j-actions"><CopyButton value={path} label="Path" /></span>
      </div>
    );
  }
  const entries: [string | number, unknown][] = Array.isArray(value)
    ? value.map((item, index) => [index, item])
    : Object.entries(value as Record<string, unknown>);
  const brackets = Array.isArray(value) ? ['[', ']'] : ['{', '}'];
  return (
    <div>
      <div className="j-row">
        <button type="button" className="j-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? '▾' : '▸'}</button>
        {label}<span className="j-brace">{brackets[0]}</span>
        {!open && <span className="muted"> {entries.length} {Array.isArray(value) ? 'items' : 'keys'} {brackets[1]}</span>}
        <span className="j-actions"><CopyButton value={path} label="Path" /></span>
      </div>
      {open && (
        <div className="j-children">
          {entries.map(([key, item]) => <Node key={key} name={key} value={item} path={childPath(path, key)} depth={depth + 1} />)}
          <div className="j-brace">{brackets[1]}</div>
        </div>
      )}
    </div>
  );
}

export function JsonTree({ value }: { value: unknown }) {
  return <div className="json-tree"><Node name={null} value={value} path="$" depth={0} /></div>;
}

/** Syntax-highlighted JSON text (also used under the rule editor's textarea). */
export function highlightJson(text: string): string {
  const escaped = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  return escaped.replace(
    /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(?:true|false)\b|\bnull\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g,
    (match) => {
      let cls = 'j-number';
      if (match.startsWith('"')) cls = match.trimEnd().endsWith(':') ? 'j-key' : 'j-string';
      else if (match === 'true' || match === 'false') cls = 'j-bool';
      else if (match === 'null') cls = 'j-null';
      return `<span class="${cls}">${match}</span>`;
    },
  );
}

export function BodyView({ body, contentType, note, truncated }: {
  body: string | null; contentType: string | null; note?: string | null; truncated?: boolean;
}) {
  const [mode, setMode] = useState<'tree' | 'raw'>('tree');
  if (body === null) {
    return (
      <div className="notice">
        <strong>Body not available.</strong> {truncated ? 'It exceeded the capture size limit. ' : ''}{note ?? 'Nothing was captured for this body.'}
      </div>
    );
  }
  if (body === '') return <div className="notice">Empty body (0 bytes) — the message was captured and had no content.</div>;
  let parsed: unknown;
  let isJson = false;
  try {
    parsed = JSON.parse(body);
    isJson = true;
  } catch {
    isJson = false;
  }
  return (
    <div>
      <div className="toolbar">
        <span className="muted">{contentType ?? 'unknown content type'} · {body.length.toLocaleString()} chars</span>
        <span className="spacer" />
        {isJson && (
          <div className="segmented" role="group" aria-label="Body view mode">
            <button type="button" className={mode === 'tree' ? 'active' : ''} onClick={() => setMode('tree')}>Tree</button>
            <button type="button" className={mode === 'raw' ? 'active' : ''} onClick={() => setMode('raw')}>Raw</button>
          </div>
        )}
        <CopyButton value={isJson ? JSON.stringify(parsed, null, 2) : body} label="Copy body" />
      </div>
      {isJson && mode === 'tree' ? <JsonTree value={parsed} />
        : isJson ? <pre className="code" dangerouslySetInnerHTML={{ __html: highlightJson(JSON.stringify(parsed, null, 2)) }} />
          : <pre className="code">{body}</pre>}
    </div>
  );
}
