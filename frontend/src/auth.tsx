import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { authApi, setCsrfToken, setUnauthorizedHandler } from './api';
import type { SiteInfo, User } from './types';

export function sanitizeRedirect(raw?: unknown): string {
  if (typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//') && !raw.startsWith('/login')) {
    return raw;
  }
  return '/app';
}

interface AuthContextValue {
  user: User | null;
  csrfToken: string;
  site: SiteInfo | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, name: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  clearLocalAuth: () => void;
  refreshMe: () => Promise<void>;
  refreshSite: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [csrfToken, setLocalCsrf] = useState('');
  const [site, setSite] = useState<SiteInfo | null>(null);
  const [loading, setLoading] = useState(true);

  const applyAuth = useCallback((nextUser: User, token: string) => {
    setUser(nextUser);
    setLocalCsrf(token);
    setCsrfToken(token);
  }, []);

  const clearLocalAuth = useCallback(() => {
    setUser(null);
    setLocalCsrf('');
    setCsrfToken('');
  }, []);

  const refreshSite = useCallback(async () => {
    try { setSite(await authApi.site()); } catch { /* public metadata failure is non-fatal */ }
  }, []);

  const refreshMe = useCallback(async () => {
    try {
      const data = await authApi.me();
      applyAuth(data.user, data.csrfToken);
    } catch {
      clearLocalAuth();
    }
  }, [applyAuth, clearLocalAuth]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearLocalAuth();
    });
    (async () => {
      await Promise.all([refreshSite(), refreshMe()]);
      setLoading(false);
    })();
    return () => setUnauthorizedHandler(null);
  }, [clearLocalAuth, refreshMe, refreshSite]);

  const login = useCallback(async (email: string, password: string) => {
    const data = await authApi.login(email, password);
    applyAuth(data.user, data.csrfToken);
  }, [applyAuth]);

  const register = useCallback(async (email: string, name: string, password: string) => {
    const data = await authApi.register(email, name, password);
    applyAuth(data.user, data.csrfToken);
  }, [applyAuth]);

  const logout = useCallback(async () => {
    try { await authApi.logout(); } catch { /* clear local state regardless */ }
    clearLocalAuth();
  }, [clearLocalAuth]);

  const value = useMemo<AuthContextValue>(() => ({
    user, csrfToken, site, loading, login, register, logout, clearLocalAuth, refreshMe, refreshSite,
  }), [user, csrfToken, site, loading, login, register, logout, clearLocalAuth, refreshMe, refreshSite]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
