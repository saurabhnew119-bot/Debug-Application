import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { JsonEditor } from '../components/JsonEditor';
import { EmptyState, PageHeader, SeverityBadge } from '../components/common';
import { useApp } from '../hooks/useApp';
import { api, del, post, put } from '../services/api';
import type { AssertionType, Rule, RuleDraft } from '../types';

const BLANK: RuleDraft = {
  name: '', description: '', rule_set: 'default', url_pattern: '*', method: null, assertion_type: 'status_equals',
  json_path: null, expected: 200, threshold: null, severity: 'medium', warn_only: false, tags: [], enabled: true,
};

function toDraft(rule: Rule): RuleDraft {
  const { id: _id, ...rest } = rule;
  return rest;
}

type RunResult = { flows_considered: number; rules_applied: number; results: Record<string, number>; sequence_findings: number | null; note: string | null };

export default function Rules() {
  const { sessionId, run, notify } = useApp();
  const [rules, setRules] = useState<Rule[]>([]);
  const [assertions, setAssertions] = useState<AssertionType[]>([]);
  const [ruleSet, setRuleSet] = useState('');
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<{ id: number | null; draft: RuleDraft } | null>(null);
  const [lastRun, setLastRun] = useState<RunResult | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setRules(await api<Rule[]>('/api/v1/rules'));
  }, []);
  useEffect(() => {
    void load().catch((cause: Error) => notify(cause.message));
    void api<AssertionType[]>('/api/v1/rules/assertions').then(setAssertions).catch(() => undefined);
  }, [load, notify]);

  const sets = useMemo(() => Array.from(new Set(rules.map((rule) => rule.rule_set))).sort(), [rules]);
  const visible = rules.filter((rule) => (!ruleSet || rule.rule_set === ruleSet)
    && (!search || `${rule.name} ${rule.url_pattern} ${rule.assertion_type} ${rule.tags.join(' ')}`.toLowerCase().includes(search.toLowerCase())));

  const toggle = (rule: Rule) => run(async () => {
    await put(`/api/v1/rules/${rule.id}`, { ...toDraft(rule), enabled: !rule.enabled });
    await load();
  });

  const exportRules = () => run(async () => {
    const data = await api<unknown>(`/api/v1/rules/export${ruleSet ? `?rule_set=${encodeURIComponent(ruleSet)}` : ''}`);
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `rules-${ruleSet || 'all'}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  });

  const importFile = (file: File) => run(async () => {
    const parsed = JSON.parse(await file.text()) as { rules?: unknown[] } | unknown[];
    const list = Array.isArray(parsed) ? parsed : parsed.rules;
    if (!Array.isArray(list)) throw new Error('Expected a JSON array of rules or {"rules": [...]}.');
    const result = await post<{ imported: number }>('/api/v1/rules/import', { rules: list });
    await load();
    notify(`Imported ${result.imported} rule(s).`, 'success');
  });

  const runSession = () => run(async () => {
    if (sessionId === null) throw new Error('Select a session first.');
    const result = await post<RunResult>('/api/v1/validations/run', { session_id: sessionId, rule_set: ruleSet || null, include_sequence: true });
    setLastRun(result);
    if (result.note) notify(result.note, 'info');
  });

  return (
    <div className="page">
      <PageHeader
        title="Validation Rules"
        subtitle="Rules are evaluated against captured flows. A non-200 status is only a failure if a rule says so."
        actions={<>
          <button type="button" className="primary" onClick={() => setEditing({ id: null, draft: { ...BLANK, rule_set: ruleSet || 'default' } })}>New rule</button>
          <button type="button" onClick={() => void runSession()} disabled={sessionId === null}>Run on session{ruleSet ? ` (${ruleSet})` : ''}</button>
          <button type="button" className="ghost" onClick={() => fileInput.current?.click()}>Import JSON</button>
          <button type="button" className="ghost" onClick={() => void exportRules()} disabled={rules.length === 0}>Export JSON</button>
          <input ref={fileInput} type="file" accept="application/json,.json" hidden onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void importFile(file);
            event.target.value = '';
          }} />
        </>}
      />
      {lastRun && (
        <div className="notice good" role="status">
          Ran {lastRun.rules_applied} rule(s) over {lastRun.flows_considered} flow(s): PASS {lastRun.results.PASS}, FAIL {lastRun.results.FAIL},
          WARNING {lastRun.results.WARNING}, NOT EVALUATED {lastRun.results.NOT_EVALUATED}
          {lastRun.sequence_findings !== null ? ` · ${lastRun.sequence_findings} sequence finding(s)` : ''}. <a href="#/findings">View findings</a>
        </div>
      )}
      <div className="toolbar">
        <input aria-label="Search rules" placeholder="Search rules…" value={search} onChange={(event) => setSearch(event.target.value)} />
        <select aria-label="Rule set" value={ruleSet} onChange={(event) => setRuleSet(event.target.value)}>
          <option value="">All rule sets</option>
          {sets.map((name) => <option key={name}>{name}</option>)}
        </select>
      </div>

      {editing && (
        <RuleEditor
          assertions={assertions}
          initial={editing.draft}
          isNew={editing.id === null}
          onCancel={() => setEditing(null)}
          onSave={(draft) => run(async () => {
            if (editing.id === null) await post('/api/v1/rules', draft);
            else await put(`/api/v1/rules/${editing.id}`, draft);
            setEditing(null);
            await load();
          }, 'Rule saved')}
        />
      )}

      {visible.length === 0 ? (
        <EmptyState title={rules.length ? 'No rules match' : 'No validation rules yet'}>
          Create a rule, or import a rule set exported from another session/app.
        </EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead><tr><th>On</th><th>Name</th><th>Set</th><th>Match</th><th>Assertion</th><th>Severity</th><th>Tags</th><th /></tr></thead>
            <tbody>
              {visible.map((rule) => (
                <tr key={rule.id} className={rule.enabled ? '' : 'disabled-row'}>
                  <td><input type="checkbox" aria-label={`Enable ${rule.name}`} checked={rule.enabled} onChange={() => void toggle(rule)} /></td>
                  <td><strong>{rule.name}</strong>{rule.description && <div className="muted small">{rule.description}</div>}</td>
                  <td>{rule.rule_set}</td>
                  <td><code>{rule.method ?? 'ANY'} {rule.url_pattern}</code></td>
                  <td>{assertions.find((item) => item.type === rule.assertion_type)?.label ?? rule.assertion_type}
                    {rule.json_path && <div><code>{rule.json_path}</code></div>}
                    {rule.expected !== null && rule.expected !== undefined && <div className="muted small">expected {JSON.stringify(rule.expected).slice(0, 80)}</div>}
                    {rule.threshold !== null && <div className="muted small">threshold {rule.threshold}</div>}
                  </td>
                  <td><SeverityBadge severity={rule.severity} />{rule.warn_only && <div className="muted small">warn only</div>}</td>
                  <td>{rule.tags.join(', ')}</td>
                  <td className="actions">
                    <button type="button" className="ghost small" onClick={() => setEditing({ id: rule.id, draft: toDraft(rule) })}>Edit</button>
                    <button type="button" className="ghost small" onClick={() => void run(async () => { await post(`/api/v1/rules/${rule.id}/duplicate`); await load(); })}>Duplicate</button>
                    <button type="button" className="ghost small danger-text" onClick={() => {
                      if (window.confirm(`Delete rule "${rule.name}" and its findings?`)) void run(async () => { await del(`/api/v1/rules/${rule.id}`); await load(); });
                    }}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <details className="panel help">
        <summary>URL pattern syntax</summary>
        <ul className="bullets">
          <li><code>*</code> — every request.</li>
          <li><code>/v1/orders/*</code> — starts with <code>/</code>: glob on the URL path (query ignored).</li>
          <li><code>api.example.com/v1/*</code> — glob on host + path, or on the full URL.</li>
          <li><code>{'re:/orders/\\d+$'}</code> — regular expression searched in the full URL.</li>
          <li>JSON paths: <code>$.data.items[0].id</code>, <code>$.items[*].price</code>, <code>{"$['odd key']"}</code>. Copy paths from the Response Body tree.</li>
        </ul>
      </details>
    </div>
  );
}

function RuleEditor({ assertions, initial, isNew, onSave, onCancel }: {
  assertions: AssertionType[]; initial: RuleDraft; isNew: boolean; onSave: (draft: RuleDraft) => Promise<boolean>; onCancel: () => void;
}) {
  const [draft, setDraft] = useState<RuleDraft>(initial);
  const [expectedText, setExpectedText] = useState(initial.expected === null || initial.expected === undefined ? '' : JSON.stringify(initial.expected, null, 2));
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [jsonText, setJsonText] = useState(JSON.stringify(initial, null, 2));
  const meta = assertions.find((item) => item.type === draft.assertion_type);
  const set = <K extends keyof RuleDraft>(key: K, value: RuleDraft[K]) => setDraft((current) => ({ ...current, [key]: value }));

  const switchMode = (next: 'form' | 'json') => {
    if (next === 'json') {
      const expected = expectedText.trim() ? JSON.parse(expectedText) : null;
      setJsonText(JSON.stringify({ ...draft, expected }, null, 2));
    } else {
      const parsed = JSON.parse(jsonText) as RuleDraft;
      setDraft({ ...BLANK, ...parsed });
      setExpectedText(parsed.expected === null || parsed.expected === undefined ? '' : JSON.stringify(parsed.expected, null, 2));
    }
    setMode(next);
  };

  const submit = () => {
    let payload: RuleDraft;
    try {
      payload = mode === 'json' ? JSON.parse(jsonText) as RuleDraft : { ...draft, expected: expectedText.trim() ? JSON.parse(expectedText) : null };
    } catch {
      window.alert('Fix the JSON before saving.');
      return;
    }
    void onSave(payload);
  };

  return (
    <div className="panel editor" role="dialog" aria-label={isNew ? 'New rule' : 'Edit rule'}>
      <div className="panel-title">
        <span>{isNew ? 'New rule' : `Edit: ${initial.name}`}</span>
        <div className="segmented" role="group" aria-label="Editor mode">
          <button type="button" className={mode === 'form' ? 'active' : ''} onClick={() => { try { switchMode('form'); } catch { window.alert('Fix the JSON first.'); } }}>Form</button>
          <button type="button" className={mode === 'json' ? 'active' : ''} onClick={() => { try { switchMode('json'); } catch { window.alert('Fix the expected-value JSON first.'); } }}>JSON</button>
        </div>
      </div>
      {mode === 'json' ? <JsonEditor label="Rule JSON" value={jsonText} onChange={setJsonText} rows={18} /> : (
        <div className="form-grid">
          <label>Name<input value={draft.name} onChange={(event) => set('name', event.target.value)} required /></label>
          <label>Rule set<input value={draft.rule_set} onChange={(event) => set('rule_set', event.target.value)} /></label>
          <label className="wide">Description<input value={draft.description ?? ''} onChange={(event) => set('description', event.target.value)} /></label>
          <label>URL pattern<input value={draft.url_pattern} onChange={(event) => set('url_pattern', event.target.value)} /></label>
          <label>Method
            <select value={draft.method ?? ''} onChange={(event) => set('method', event.target.value || null)}>
              <option value="">Any</option>{['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'].map((method) => <option key={method}>{method}</option>)}
            </select>
          </label>
          <label>Assertion
            <select value={draft.assertion_type} onChange={(event) => set('assertion_type', event.target.value)}>
              {['http', 'performance', 'json', 'request'].map((group) => (
                <optgroup key={group} label={group.toUpperCase()}>
                  {assertions.filter((item) => item.target === group).map((item) => <option key={item.type} value={item.type}>{item.label}</option>)}
                </optgroup>
              ))}
            </select>
          </label>
          <label>JSON path {meta?.needs_json_path ? '(required)' : '(optional)'}
            <input value={draft.json_path ?? ''} placeholder="$.data.id" onChange={(event) => set('json_path', event.target.value || null)} />
          </label>
          <label>Threshold (ms) {meta?.uses_threshold ? '(required)' : ''}
            <input type="number" min={0} value={draft.threshold ?? ''} disabled={!meta?.uses_threshold}
              onChange={(event) => set('threshold', event.target.value === '' ? null : Number(event.target.value))} />
          </label>
          <label>Severity
            <select value={draft.severity} onChange={(event) => set('severity', event.target.value as RuleDraft['severity'])}>
              {['critical', 'high', 'medium', 'low', 'info'].map((severity) => <option key={severity}>{severity}</option>)}
            </select>
          </label>
          <label>Tags (comma separated)
            <input value={draft.tags.join(', ')} onChange={(event) => set('tags', event.target.value.split(',').map((tag) => tag.trim()).filter(Boolean))} />
          </label>
          <label className="checkbox"><input type="checkbox" checked={draft.warn_only} onChange={(event) => set('warn_only', event.target.checked)} />Report failures as WARNING</label>
          <label className="checkbox"><input type="checkbox" checked={draft.enabled} onChange={(event) => set('enabled', event.target.checked)} />Enabled</label>
          <div className="wide">
            <span className="label">Expected value (JSON){meta?.expected_hint ? ` — e.g. ${meta.expected_hint}` : ' — not used'}</span>
            <JsonEditor label="Expected value" value={expectedText} onChange={setExpectedText} rows={6} allowEmpty />
          </div>
        </div>
      )}
      <div className="button-row">
        <button type="button" className="primary" onClick={submit}>Save rule</button>
        <button type="button" className="ghost" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
