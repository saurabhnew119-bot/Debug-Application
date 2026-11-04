import { useRef } from 'react';
import { highlightJson } from './JsonView';

/** Textarea over a highlighted <pre> (same font metrics), with live JSON validation. */
export function JsonEditor({ value, onChange, label, rows = 10, allowEmpty = false }: {
  value: string; onChange: (value: string) => void; label: string; rows?: number; allowEmpty?: boolean;
}) {
  const preRef = useRef<HTMLPreElement>(null);
  let error: string | null = null;
  if (!(allowEmpty && value.trim() === '')) {
    try {
      JSON.parse(value);
    } catch (cause) {
      error = cause instanceof Error ? cause.message : 'Invalid JSON';
    }
  }
  return (
    <div className="json-editor-wrap">
      <div className={`json-editor ${error ? 'invalid' : ''}`} style={{ height: `${rows * 1.5 + 1.4}em` }}>
        <pre ref={preRef} aria-hidden="true" dangerouslySetInnerHTML={{ __html: `${highlightJson(value)}\n` }} />
        <textarea
          aria-label={label}
          aria-invalid={Boolean(error)}
          spellCheck={false}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onScroll={(event) => {
            if (preRef.current) {
              preRef.current.scrollTop = event.currentTarget.scrollTop;
              preRef.current.scrollLeft = event.currentTarget.scrollLeft;
            }
          }}
          onKeyDown={(event) => {
            if (event.key === 'Tab' && !event.shiftKey) {
              event.preventDefault();
              const target = event.currentTarget;
              const { selectionStart, selectionEnd } = target;
              onChange(`${value.slice(0, selectionStart)}  ${value.slice(selectionEnd)}`);
              window.requestAnimationFrame(() => target.setSelectionRange(selectionStart + 2, selectionStart + 2));
            }
          }}
        />
      </div>
      <p className={error ? 'field-error' : 'field-ok'} role={error ? 'alert' : undefined}>
        {error ? `Invalid JSON: ${error}` : allowEmpty && value.trim() === '' ? 'Empty (not used)' : 'Valid JSON'}
      </p>
    </div>
  );
}
