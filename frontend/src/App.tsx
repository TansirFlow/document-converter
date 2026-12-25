import { Component, Suspense, lazy, useEffect, useState, type ErrorInfo, type ReactNode } from 'react';
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity, Bot, ChevronRight, FileClock, FilePlus2, FolderKanban, LayoutDashboard, LogOut, Menu, RefreshCw, Scissors, Settings2, Shield, TriangleAlert, UserRound, UsersRound, X,
} from 'lucide-react';
import { AuthProvider, sanitizeRedirect, useAuth } from './auth';
export { sanitizeRedirect };
import { Logo, PageLoading } from './components/ui';
import LoginPage from './pages/Login';
import DashboardPage from './pages/Dashboard';

const NewJobPage = lazy(() => import('./pages/NewJob'));
const JobsPage = lazy(() => import('./pages/Jobs'));
const JobDetailPage = lazy(() => import('./pages/JobDetail'));
const AccountPage = lazy(() => import('./pages/Account'));
const ToolsPage = lazy(() => import('./pages/Tools'));
const AdminLayout = lazy(() => import('./pages/admin/AdminLayout'));
const AdminOverviewPage = lazy(() => import('./pages/admin/AdminOverview'));
const AdminProvidersPage = lazy(() => import('./pages/admin/AdminProviders'));
const AdminUsersPage = lazy(() => import('./pages/admin/AdminUsers'));
const AdminJobsPage = lazy(() => import('./pages/admin/AdminJobs'));
const AdminSettingsPage = lazy(() => import('./pages/admin/AdminSettings'));

class AppErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean }> {
  state = { hasError: false };
  static getDerivedStateFromError() { return { hasError: true }; }
  componentDidCatch(_error: Error, _info: ErrorInfo) { /* handled gracefully by fallback UI */ }
  render() {
    if (this.state.hasError) {
      return (
        <div className="boot-screen">
          <Logo />
          <div className="panel error-boundary-card">
            <TriangleAlert size={28} />
            <h2>页面渲染遇到异常</h2>
            <p>可能是网络切换或新版本发布导致静态资源需要刷新，点击下方按钮重新加载即可恢复。</p>
            <button className="button button--primary" onClick={() => window.location.reload()}><RefreshCw size={16} /> 重新加载页面</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function routeTitle(pathname: string): string {
  if (pathname === '/login') return '登录';
  if (pathname === '/app') return '工作台';
  if (pathname === '/app/new') return '新建识别';
  if (pathname.startsWith('/app/jobs/')) return '任务详情';
  if (pathname.startsWith('/app/jobs')) return '任务记录';
  if (pathname.startsWith('/app/tools')) return '文档工具箱';
  if (pathname.startsWith('/app/account')) return '账户中心';
  if (pathname === '/admin') return '管理后台 · 数据总览';
  if (pathname.startsWith('/admin/providers')) return '管理后台 · 供应商与凭证';
  if (pathname.startsWith('/admin/users')) return '管理后台 · 用户管理';
  if (pathname.startsWith('/admin/jobs')) return '管理后台 · 全站任务';
  if (pathname.startsWith('/admin/settings')) return '管理后台 · 站点设置';
  return '工作台';
}

function TitleSync() {
  const { site } = useAuth();
  const { pathname } = useLocation();
  useEffect(() => {
    const base = site?.siteName || '页流 DocFlow';
    document.title = `${routeTitle(pathname)} · ${base}`;
  }, [pathname, site?.siteName]);
  return null;
}

function RequireAuth() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="boot-screen"><Logo /><PageLoading label="正在进入页流工作台" /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search + location.hash }} />;
  return <Outlet />;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user?.isAdmin) return <Navigate to="/app" replace />;
  return <>{children}</>;
}

function PublicOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="boot-screen"><Logo /><PageLoading label="正在验证登录状态" /></div>;
  if (user) {
    const target = sanitizeRedirect((location.state as { from?: unknown } | null)?.from);
    return <Navigate to={target} replace />;
  }
  return <>{children}</>;
}

function RootRedirect() {
  const { user, loading } = useAuth();
  if (loading) return <div className="boot-screen"><Logo /><PageLoading /></div>;
  return <Navigate to={user ? '/app' : '/login'} replace />;
}

const userNav = [
  { to: '/app', end: true, label: '工作台', icon: <LayoutDashboard size={18} /> },
  { to: '/app/new', label: '新建识别', icon: <FilePlus2 size={18} /> },
  { to: '/app/jobs', label: '任务记录', icon: <FileClock size={18} /> },
  { to: '/app/tools', label: '文档工具箱', icon: <Scissors size={18} /> },
  { to: '/app/account', label: '账户中心', icon: <UserRound size={18} /> },
];
const adminNav = [
  { to: '/admin', end: true, label: '数据总览', icon: <Activity size={18} /> },
  { to: '/admin/providers', label: '供应商与凭证', icon: <Bot size={18} /> },
  { to: '/admin/users', label: '用户管理', icon: <UsersRound size={18} /> },
  { to: '/admin/jobs', label: '全站任务', icon: <FolderKanban size={18} /> },
  { to: '/admin/settings', label: '站点设置', icon: <Settings2 size={18} /> },
];

function AppShell() {
  const { user, site, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => { setMobileOpen(false); window.scrollTo(0, 0); }, [location.pathname]);
  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setMobileOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen]);

  const signOut = async () => { await logout(); navigate('/login', { replace: true }); };
  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileOpen ? 'open' : ''}`} aria-label="主导航">
        <div className="sidebar__brand"><Logo /><button className="sidebar__close" onClick={() => setMobileOpen(false)} aria-label="关闭导航菜单"><X size={20} /></button></div>
        <div className="sidebar__workspace"><span className="eyebrow">WORKSPACE</span><nav>{userNav.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => isActive ? 'active' : ''}>{item.icon}<span>{item.label}</span></NavLink>)}</nav></div>
        {user?.isAdmin && <div className="sidebar__workspace sidebar__workspace--admin"><span className="eyebrow"><Shield size={11} /> ADMIN</span><nav>{adminNav.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => isActive ? 'active' : ''}>{item.icon}<span>{item.label}</span><ChevronRight size={14} className="nav-chevron" /></NavLink>)}</nav></div>}
        <div className="sidebar__footer"><div className="sidebar-user"><span className="avatar avatar--warm">{user?.name.slice(0, 1).toUpperCase()}</span><div><strong>{user?.name}</strong><small>{user?.isAdmin ? '管理员' : '普通用户'}</small></div><button onClick={signOut} title="退出登录" aria-label="退出登录"><LogOut size={17} /></button></div><p>{site?.siteName || 'DocFlow'} · 私有文档工作台</p></div>
      </aside>
      {mobileOpen && <div className="sidebar-overlay" onClick={() => setMobileOpen(false)} />}
      <div className="app-main-wrap">
        <header className="topbar"><div className="topbar__left"><button className="mobile-menu" onClick={() => setMobileOpen(true)} aria-label="打开导航菜单"><Menu size={21} /></button><div className="topbar__crumb"><span>{site?.siteName || '页流工作台'}</span><ChevronRight size={13} /><strong>{routeTitle(location.pathname)}</strong></div></div><div className="topbar__right"><span className="topbar__status"><i /> 服务运行中</span><span className="topbar__user">{user?.email}</span></div></header>
        <main className="app-main">
          <Suspense fallback={<PageLoading label="正在加载页面" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <AppErrorBoundary>
      <BrowserRouter>
        <AuthProvider>
          <TitleSync />
          <Routes>
            <Route path="/login" element={<PublicOnly><LoginPage /></PublicOnly>} />
            <Route element={<RequireAuth />}>
              <Route element={<AppShell />}>
                <Route path="/app" element={<DashboardPage />} />
                <Route path="/app/new" element={<NewJobPage />} />
                <Route path="/app/jobs" element={<JobsPage />} />
                <Route path="/app/jobs/:id" element={<JobDetailPage />} />
                <Route path="/app/account" element={<AccountPage />} />
                <Route path="/app/tools" element={<ToolsPage />} />
                <Route path="/admin" element={<RequireAdmin><AdminLayout /></RequireAdmin>}>
                  <Route index element={<AdminOverviewPage />} />
                  <Route path="providers" element={<AdminProvidersPage />} />
                  <Route path="users" element={<AdminUsersPage />} />
                  <Route path="jobs" element={<AdminJobsPage />} />
                  <Route path="settings" element={<AdminSettingsPage />} />
                </Route>
              </Route>
            </Route>
            <Route path="/" element={<RootRedirect />} />
            <Route path="*" element={<RootRedirect />} />
          </Routes>
        </AuthProvider>
      </BrowserRouter>
    </AppErrorBoundary>
  );
}
