import { NavLink, Outlet } from 'react-router-dom';
import { Activity, Bot, FileClock, Settings2, UsersRound } from 'lucide-react';

const links = [
  { to: '/admin', end: true, label: '数据总览', icon: <Activity size={17} /> },
  { to: '/admin/providers', label: '供应商与凭证', icon: <Bot size={17} /> },
  { to: '/admin/users', label: '用户管理', icon: <UsersRound size={17} /> },
  { to: '/admin/jobs', label: '全站任务', icon: <FileClock size={17} /> },
  { to: '/admin/settings', label: '站点设置', icon: <Settings2 size={17} /> },
];
export default function AdminLayout() {
  return (
    <div className="admin-shell">
      <header className="admin-head"><div><div className="eyebrow">OPERATIONS CONSOLE</div><h1>管理后台</h1><p>查看站点运行数据，管理供应商凭证与用户权限。</p></div></header>
      <nav className="admin-tabs">{links.map((link) => <NavLink key={link.to} to={link.to} end={link.end} className={({ isActive }) => isActive ? 'active' : ''}>{link.icon}{link.label}</NavLink>)}</nav>
      <Outlet />
    </div>
  );
}
