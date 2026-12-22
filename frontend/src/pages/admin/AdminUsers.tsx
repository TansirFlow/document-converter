import { useEffect, useState } from 'react';
import { Search, UserCheck, UserX } from 'lucide-react';
import { adminApi } from '../../api';
import { PageLoading, formatDate } from '../../components/ui';

interface UserRow { id: number; email: string; name: string; role: string; isAdmin: boolean; isActive: boolean; createdAt: string; lastLoginAt?: string | null; jobCount: number; succeededCount: number }
export default function AdminUsersPage() {
  const [items, setItems] = useState<UserRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [input, setInput] = useState('');
  const [status, setStatus] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const load = () => { setLoading(true); adminApi.users({ page, page_size: 15, query, status }).then((res) => { setItems(res.items); setTotal(res.total); }).catch((err) => setError(err.message)).finally(() => setLoading(false)); };
  useEffect(() => { load(); }, [page, query, status]);
  const toggle = async (user: UserRow) => {
    if (!window.confirm(`${user.isActive ? '停用' : '启用'}账户 ${user.email}？${user.isActive ? '停用后该用户的全部会话会立即失效。' : ''}`)) return;
    try { await adminApi.updateUser(user.id, !user.isActive); load(); } catch (err) { setError(err instanceof Error ? err.message : '操作失败'); }
  };
  const pages = Math.max(1, Math.ceil(total / 15));
  return (
    <div className="admin-page-stack">
      <div className="filter-bar panel"><form className="search-box" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(input.trim()); }}><Search size={17} /><input value={input} onChange={(e) => setInput(e.target.value)} placeholder="搜索邮箱或姓名" /><button>搜索</button></form><select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">全部状态</option><option value="active">正常</option><option value="disabled">已停用</option></select></div>
      {error && <div className="form-error form-error--box">{error}</div>}
      {loading ? <PageLoading label="正在读取用户" /> : <div className="panel panel--flush table-wrap"><table className="data-table"><thead><tr><th>用户</th><th>角色</th><th>任务统计</th><th>注册时间</th><th>最近登录</th><th>状态</th><th /></tr></thead><tbody>{items.map((user) => <tr key={user.id}><td><span className="user-cell"><i className="avatar">{user.name.slice(0, 1).toUpperCase()}</i><span><strong>{user.name}</strong><small>{user.email}</small></span></span></td><td><span className={`role-badge ${user.isAdmin ? 'admin' : ''}`}>{user.isAdmin ? '管理员' : '普通用户'}</span></td><td><strong>{user.jobCount}</strong><small>成功 {user.succeededCount}</small></td><td className="muted-cell">{formatDate(user.createdAt, false)}</td><td className="muted-cell">{formatDate(user.lastLoginAt)}</td><td><span className={`status-dot ${user.isActive ? 'on' : 'off'}`}>{user.isActive ? '正常' : '已停用'}</span></td><td><button className={`button button--small ${user.isActive ? 'button--ghost-danger' : 'button--subtle'}`} onClick={() => toggle(user)}>{user.isActive ? <UserX size={14} /> : <UserCheck size={14} />}{user.isActive ? '停用' : '启用'}</button></td></tr>)}</tbody></table></div>}
      <div className="pagination"><span>共 {total} 位用户 · 第 {page}/{pages} 页</span><div><button disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button><button disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页</button></div></div>
    </div>
  );
}
