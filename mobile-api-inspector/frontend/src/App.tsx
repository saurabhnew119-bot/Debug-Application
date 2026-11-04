import { useEffect, useState } from 'react';
import { EndSessionButton } from './components/EndSession';
import { AppProvider, useApp } from './hooks/useApp';
import Catalog from './pages/Catalog';
import Dashboard from './pages/Dashboard';
import Findings from './pages/Findings';
import Help from './pages/Help';
import DeviceSetup from './pages/DeviceSetup';
import LiveTraffic from './pages/LiveTraffic';
import ProxySettings from './pages/ProxySettings';
import Reports from './pages/Reports';
import Rules from './pages/Rules';
import Sessions from './pages/Sessions';

const ROUTES = [
  { path: 'dashboard', label: 'Dashboard', icon: '▦', component: Dashboard },
  { path: 'traffic', label: 'Live Traffic', icon: '⇅', component: LiveTraffic },
  { path: 'catalog', label: 'API Catalog', icon: '☰', component: Catalog },
  { path: 'rules', label: 'Validation Rules', icon: '✓', component: Rules },
  { path: 'findings', label: 'Findings', icon: '⚑', component: Findings },
  { path: 'sessions', label: 'Sessions', icon: '◷', component: Sessions },
  { path: 'reports', label: 'Reports', icon: '⎙', component: Reports },
  { path: 'setup', label: 'Device Setup', icon: '▯', component: DeviceSetup },
  { path: 'proxy', label: 'Proxy Settings', icon: '⚙', component: ProxySettings },
  { path: 'help', label: 'Help & Diagnostics', icon: '?', component: Help },
] as const;

function currentRoute(): string {
  return window.location.hash.replace(/^#\/?/, '') || 'dashboard';
}

type Theme = 'dark' | 'light';
function storedTheme(): Theme {
  try {
    const value = window.localStorage.getItem('mapi.theme');
    if (value === 'light' || value === 'dark') return value;
  } catch {
    // Fall through to the system preference.
  }
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

function Shell() {
  const { sessions, sessionId, setSessionId, proxy, liveConnected, toasts, dismiss, session } = useApp();
  const [route, setRoute] = useState(currentRoute);
  const [theme, setTheme] = useState<Theme>(storedTheme);
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    const onHash = () => { setRoute(currentRoute()); setNavOpen(false); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { window.localStorage.setItem('mapi.theme', theme); } catch { /* storage unavailable */ }
  }, [theme]);

  const active = ROUTES.find((item) => item.path === route) ?? ROUTES[0];
  const Page = active.component;

  return (
    <div className={`shell ${navOpen ? 'nav-open' : ''}`}>
      <a className="skip-link" href="#main">Skip to content</a>
      <nav className="sidebar" aria-label="Main navigation">
        <div className="brand"><span className="logo" aria-hidden="true">◉</span><div><strong>Mobile Application</strong><span>Inspector &amp; Validator</span></div></div>
        <ul>
          {ROUTES.map((item) => (
            <li key={item.path}>
              <a href={`#/${item.path}`} className={item.path === active.path ? 'active' : ''} aria-current={item.path === active.path ? 'page' : undefined}>
                <span className="nav-icon" aria-hidden="true">{item.icon}</span>{item.label}
              </a>
            </li>
          ))}
        </ul>
        <p className="sidebar-note">Local QA tool · authorized traffic only · data stays on this PC</p>
      </nav>
      <div className="main-column">
        <header className="topbar">
          <button type="button" className="ghost nav-toggle" aria-label="Toggle navigation" onClick={() => setNavOpen(!navOpen)}>☰</button>
          <label className="session-picker">
            <span className="sr-only">Active session</span>
            <select value={sessionId ?? ''} onChange={(event) => setSessionId(Number(event.target.value) || null)} aria-label="Active session">
              {sessions.length === 0 && <option value="">No sessions — create one</option>}
              {sessions.map((item) => (
                <option key={item.id} value={item.id}>{item.is_demo ? '[DEMO] ' : ''}{item.name} · {item.platform.toUpperCase()} · {item.flow_count ?? 0} flows</option>
              ))}
            </select>
          </label>
          <EndSessionButton />
          <a href="#/proxy" className={`proxy-pill proxy-${proxy.status}`} title={proxy.error ?? undefined}>
            Proxy: {proxy.status}{proxy.running && proxy.host ? ` · ${proxy.host}:${proxy.port}` : ''}
            {proxy.running && proxy.session_id !== sessionId ? ' · other session' : ''}
          </a>
          <span className={`live-dot ${liveConnected ? 'on' : ''}`} title={liveConnected ? 'Live updates connected' : 'Live updates disconnected'}>
            <span aria-hidden="true" />{liveConnected ? 'Live' : 'Offline'}
          </span>
          <button type="button" className="ghost" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} aria-label="Toggle light/dark theme">
            {theme === 'dark' ? '☀ Light' : '☾ Dark'}
          </button>
        </header>
        {session?.is_demo && active.path === 'setup' && <div className="demo-banner">The selected session is DEMO data. Create a real session before capturing.</div>}
        <main id="main" tabIndex={-1}>
          <Page />
        </main>
      </div>
      <div className="toasts" aria-live="assertive">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast ${toast.tone}`} role={toast.tone === 'error' ? 'alert' : 'status'}>
            <span>{toast.message}</span>
            <button type="button" className="ghost small" onClick={() => dismiss(toast.id)} aria-label="Dismiss">✕</button>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function App() {
  return (
    <AppProvider>
      <Shell />
    </AppProvider>
  );
}
