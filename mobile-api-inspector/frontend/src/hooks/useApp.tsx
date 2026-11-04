import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, WS_BASE } from '../services/api';
import type { LiveEvent, ProxyStatus, Session } from '../types';

type Toast = { id: number; tone: 'error' | 'success' | 'info'; message: string };

interface AppState {
  sessions: Session[];
  sessionId: number | null;
  session: Session | null;
  setSessionId: (id: number | null) => void;
  reloadSessions: () => Promise<Session[]>;
  proxy: ProxyStatus;
  setProxy: (status: ProxyStatus) => void;
  refreshProxy: () => Promise<void>;
  liveConnected: boolean;
  subscribe: (listener: (event: LiveEvent) => void) => () => void;
  toasts: Toast[];
  notify: (message: string, tone?: Toast['tone']) => void;
  dismiss: (id: number) => void;
  run: (action: () => Promise<unknown>, success?: string) => Promise<boolean>;
}

const AppContext = createContext<AppState | null>(null);
const SESSION_KEY = 'mapi.sessionId';

function readStoredSession(): number | null {
  try {
    const value = Number(window.localStorage.getItem(SESSION_KEY));
    return Number.isFinite(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sessionId, setSessionIdState] = useState<number | null>(readStoredSession);
  const [proxy, setProxy] = useState<ProxyStatus>({ status: 'stopped', running: false });
  const [liveConnected, setLiveConnected] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const listeners = useRef(new Set<(event: LiveEvent) => void>());
  const toastId = useRef(0);

  const notify = useCallback((message: string, tone: Toast['tone'] = 'error') => {
    const id = ++toastId.current;
    setToasts((current) => [...current.slice(-3), { id, tone, message }]);
    if (tone !== 'error') window.setTimeout(() => setToasts((current) => current.filter((toast) => toast.id !== id)), 4000);
  }, []);
  const dismiss = useCallback((id: number) => setToasts((current) => current.filter((toast) => toast.id !== id)), []);

  const run = useCallback(async (action: () => Promise<unknown>, success?: string) => {
    try {
      await action();
      if (success) notify(success, 'success');
      return true;
    } catch (cause) {
      notify(cause instanceof Error ? cause.message : 'Action failed.');
      return false;
    }
  }, [notify]);

  const setSessionId = useCallback((id: number | null) => {
    setSessionIdState(id);
    try {
      if (id === null) window.localStorage.removeItem(SESSION_KEY);
      else window.localStorage.setItem(SESSION_KEY, String(id));
    } catch {
      // Storage may be unavailable (private mode); selection still works for this tab.
    }
  }, []);

  const reloadSessions = useCallback(async () => {
    const data = await api<Session[]>('/api/v1/sessions');
    setSessions(data);
    setSessionIdState((current) => (current !== null && data.some((item) => item.id === current) ? current : data[0]?.id ?? null));
    return data;
  }, []);

  const refreshProxy = useCallback(async () => {
    setProxy(await api<ProxyStatus>('/api/v1/proxy/status'));
  }, []);

  useEffect(() => {
    void reloadSessions().catch((cause: Error) => notify(cause.message));
    void refreshProxy().catch(() => undefined);
    const timer = window.setInterval(() => { void refreshProxy().catch(() => undefined); }, 4000);
    return () => window.clearInterval(timer);
  }, [notify, refreshProxy, reloadSessions]);

  // One WebSocket per selected session, reconnecting with backoff.
  useEffect(() => {
    if (sessionId === null) return undefined;
    let socket: WebSocket | null = null;
    let closed = false;
    let retry = 0;
    let timer: number | undefined;
    const connect = () => {
      socket = new WebSocket(`${WS_BASE}/api/v1/ws/live?session_id=${sessionId}`);
      socket.onopen = () => { retry = 0; setLiveConnected(true); };
      socket.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data as string) as LiveEvent;
          if (event.type === 'proxy.status') setProxy(event.data as unknown as ProxyStatus);
          listeners.current.forEach((listener) => listener(event));
        } catch {
          // Ignore malformed frames; the server only sends JSON envelopes.
        }
      };
      socket.onclose = () => {
        setLiveConnected(false);
        if (!closed) timer = window.setTimeout(connect, Math.min(10000, 500 * 2 ** retry++));
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [sessionId]);

  const subscribe = useCallback((listener: (event: LiveEvent) => void) => {
    listeners.current.add(listener);
    return () => { listeners.current.delete(listener); };
  }, []);

  const value = useMemo<AppState>(() => ({
    sessions, sessionId, session: sessions.find((item) => item.id === sessionId) ?? null, setSessionId, reloadSessions,
    proxy, setProxy, refreshProxy, liveConnected, subscribe, toasts, notify, dismiss, run,
  }), [dismiss, liveConnected, notify, proxy, refreshProxy, reloadSessions, run, sessionId, sessions, setSessionId, subscribe, toasts]);

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppState {
  const context = useContext(AppContext);
  if (!context) throw new Error('useApp must be used inside AppProvider');
  return context;
}

export function useLiveEvents(listener: (event: LiveEvent) => void) {
  const { subscribe } = useApp();
  const latest = useRef(listener);
  latest.current = listener;
  useEffect(() => subscribe((event) => latest.current(event)), [subscribe]);
}
