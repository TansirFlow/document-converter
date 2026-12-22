import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { authApi, setCsrfToken, setUnauthorizedHandler } from './api';
import type { SiteInfo, User } from './types';

interface AuthContextValue {
  user: User | null;
  csrfToken: string;
  site: SiteInfo | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, name: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
  refreshSite: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [csrfToken, setLocalCsrf] = useState('');
  const [site, setSite] = useState<SiteInfo | null>(null);
  const [loading, setLoading] = useState(true);

  const applyAuth = (nextUser: User, token: string) => {
    setUser(nextUser);
    setLocalCsrf(token);
    setCsrfToken(token);
  };

  const refreshSite = async () => {
    try { setSite(await authApi.site()); } catch { /* public metadata failure is non-fatal */ }
  };

  const refreshMe = async () => {
    try {
      const data = await authApi.me();
      applyAuth(data.user, data.csrfToken);
    } catch {
      setUser(null);
      setLocalCsrf('');
      setCsrfToken('');
    }
  };

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setLocalCsrf('');
      setCsrfToken('');
    });
    (async () => {
      await Promise.all([refreshSite(), refreshMe()]);
      setLoading(false);
    })();
    return () => setUnauthorizedHandler(null);
  }, []);

  const login = async (email: string, password: string) => {
    const data = await authApi.login(email, password);
    applyAuth(data.user, data.csrfToken);
  };

  const register = async (email: string, name: string, password: string) => {
    const data = await authApi.register(email, name, password);
    applyAuth(data.user, data.csrfToken);
  };

  const logout = async () => {
    try { await authApi.logout(); } catch { /* clear local state regardless */ }
    setUser(null);
    setLocalCsrf('');
    setCsrfToken('');
  };

  const value = useMemo<AuthContextValue>(() => ({
    user, csrfToken, site, loading, login, register, logout, refreshMe, refreshSite,
  }), [user, csrfToken, site, loading]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
