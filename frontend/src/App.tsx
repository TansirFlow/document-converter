import { useEffect, useState, type ReactNode } from 'react';
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity, Bot, ChevronRight, FileClock, FilePlus2, FolderKanban, LayoutDashboard, LogOut, Menu, Scissors, Settings2, Shield, UserRound, UsersRound, X,
} from 'lucide-react';
import { AuthProvider, useAuth } from './auth';
import { Logo, PageLoading } from './components/ui';
import LoginPage from './pages/Login';
import DashboardPage from './pages/Dashboard';
import NewJobPage from './pages/NewJob';
import JobsPage from './pages/Jobs';
import JobDetailPage from './pages/JobDetail';
import AccountPage from './pages/Account';
import ToolsPage from './pages/Tools';
import AdminLayout from './pages/admin/AdminLayout';
import AdminOverviewPage from './pages/admin/AdminOverview';
import AdminProvidersPage from './pages/admin/AdminProviders';
import AdminUsersPage from './pages/admin/AdminUsers';
import AdminJobsPage from './pages/admin/AdminJobs';
import AdminSettingsPage from './pages/admin/AdminSettings';

function RequireAuth() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="boot-screen"><Logo /><PageLoading label="正在进入页流工作台" /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user?.isAdmin) return <Navigate to="/app" replace />;
  return <>{children}</>;
}

function PublicOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="boot-screen"><Logo /><PageLoading label="正在验证登录状态" /></div>;
  if (user) return <Navigate to="/app" replace />;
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
  { to: '/app/tools', label: 'PDF 工具箱', icon: <Scissors size={18} />, suffix: 'Soon' },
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
  const signOut = async () => { await logout(); navigate('/login', { replace: true }); };
  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileOpen ? 'open' : ''}`}>
        <div className="sidebar__brand"><Logo /><button className="sidebar__close" onClick={() => setMobileOpen(false)}><X size={20} /></button></div>
        <div className="sidebar__workspace"><span className="eyebrow">WORKSPACE</span><nav>{userNav.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => isActive ? 'active' : ''}>{item.icon}<span>{item.label}</span>{item.suffix && <em>{item.suffix}</em>}</NavLink>)}</nav></div>
        {user?.isAdmin && <div className="sidebar__workspace sidebar__workspace--admin"><span className="eyebrow"><Shield size={11} /> ADMIN</span><nav>{adminNav.map((item) => <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => isActive ? 'active' : ''}>{item.icon}<span>{item.label}</span><ChevronRight size={14} className="nav-chevron" /></NavLink>)}</nav></div>}
        <div className="sidebar__footer"><div className="sidebar-user"><span className="avatar avatar--warm">{user?.name.slice(0, 1).toUpperCase()}</span><div><strong>{user?.name}</strong><small>{user?.isAdmin ? '管理员' : '普通用户'}</small></div><button onClick={signOut} title="退出登录"><LogOut size={17} /></button></div><p>{site?.siteName || 'DocFlow'} · 私有文档工作台</p></div>
      </aside>
      {mobileOpen && <div className="sidebar-overlay" onClick={() => setMobileOpen(false)} />}
      <div className="app-main-wrap">
        <header className="topbar"><div className="topbar__left"><button className="mobile-menu" onClick={() => setMobileOpen(true)}><Menu size={21} /></button><div className="topbar__crumb"><span>页流工作台</span><ChevronRight size={13} /><strong>{location.pathname.startsWith('/admin') ? '管理后台' : location.pathname === '/app/new' ? '新建识别' : location.pathname.startsWith('/app/jobs') ? '任务记录' : location.pathname.startsWith('/app/account') ? '账户中心' : location.pathname.startsWith('/app/tools') ? 'PDF 工具箱' : '工作台'}</strong></div></div><div className="topbar__right"><span className="topbar__status"><i /> 服务运行中</span><span className="topbar__user">{user?.email}</span></div></header>
        <main className="app-main"><Outlet /></main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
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
  );
}
