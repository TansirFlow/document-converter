import { useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, Search, UserCheck, UserPlus, UserX, X } from 'lucide-react';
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
  const [success, setSuccess] = useState('');
  const [showCreate, setShowCreate] = useState(false);

  const load = () => {
    setLoading(true);
    adminApi.users({ page, page_size: 15, query, status })
      .then((res) => { setItems(res.items); setTotal(res.total); setError(''); })
      .catch((err) => setError(err instanceof Error ? err.message : '读取用户失败'))
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, [page, query, status]);

  const toggle = async (user: UserRow) => {
    if (!window.confirm(`${user.isActive ? '停用' : '启用'}账户 ${user.email}？${user.isActive ? '停用后该用户的全部会话会立即失效。' : ''}`)) return;
    try { await adminApi.updateUser(user.id, !user.isActive); load(); } catch (err) { setError(err instanceof Error ? err.message : '操作失败'); }
  };
  const pages = Math.max(1, Math.ceil(total / 15));

  return (
    <div className="admin-page-stack">
      <div className="filter-bar panel">
        <form className="search-box" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(input.trim()); }}><Search size={17} /><input value={input} onChange={(e) => setInput(e.target.value)} placeholder="搜索邮箱或姓名" /><button>搜索</button></form>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">全部状态</option><option value="active">正常</option><option value="disabled">已停用</option></select>
        <button className="button button--primary" onClick={() => { setShowCreate(true); setError(''); setSuccess(''); }}><UserPlus size={16} /> 添加用户</button>
      </div>
      {success && <div className="toast-inline success"><CheckCircle2 size={17} />{success}</div>}
      {error && <div className="form-error form-error--box">{error}</div>}
      {loading ? <PageLoading label="正在读取用户" /> : (
        <div className="panel panel--flush table-wrap"><table className="data-table"><thead><tr><th>用户</th><th>角色</th><th>任务统计</th><th>注册时间</th><th>最近登录</th><th>状态</th><th /></tr></thead><tbody>
          {items.map((user) => <tr key={user.id}><td><span className="user-cell"><i className="avatar">{user.name.slice(0, 1).toUpperCase()}</i><span><strong>{user.name}</strong><small>{user.email}</small></span></span></td><td><span className={`role-badge ${user.isAdmin ? 'admin' : ''}`}>{user.isAdmin ? '管理员' : '普通用户'}</span></td><td><strong>{user.jobCount}</strong><small>成功 {user.succeededCount}</small></td><td className="muted-cell">{formatDate(user.createdAt, false)}</td><td className="muted-cell">{formatDate(user.lastLoginAt)}</td><td><span className={`status-dot ${user.isActive ? 'on' : 'off'}`}>{user.isActive ? '正常' : '已停用'}</span></td><td><button className={`button button--small ${user.isActive ? 'button--ghost-danger' : 'button--subtle'}`} onClick={() => toggle(user)}>{user.isActive ? <UserX size={14} /> : <UserCheck size={14} />}{user.isActive ? '停用' : '启用'}</button></td></tr>)}
        </tbody></table></div>
      )}
      <div className="pagination"><span>共 {total} 位用户 · 第 {page}/{pages} 页</span><div><button disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button><button disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页</button></div></div>
      {showCreate && <CreateUserModal onClose={() => setShowCreate(false)} onCreated={(name) => { setShowCreate(false); setSuccess(`用户「${name}」已创建，可以使用邮箱和初始密码登录`); setPage(1); load(); window.setTimeout(() => setSuccess(''), 4500); }} />}
    </div>
  );
}

function CreateUserModal({ onClose, onCreated }: { onClose: () => void; onCreated: (name: string) => void }) {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'user' | 'admin'>('user');
  const [isActive, setIsActive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const res = await adminApi.createUser({ email: email.trim(), name: name.trim(), password, role, isActive });
      onCreated(res.user.name);
    } catch (err) { setError(err instanceof Error ? err.message : '创建用户失败'); } finally { setBusy(false); }
  };
  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-card" role="dialog" aria-modal="true" aria-label="手动添加用户">
        <div className="modal-card__head"><div><div className="eyebrow">CREATE USER</div><h2>手动添加用户</h2><p>管理员可设置用户的登录邮箱、初始密码与角色，无需经过公开注册。</p></div><button className="icon-button" onClick={onClose}><X size={18} /></button></div>
        <form className="form-stack" onSubmit={submit}>
          <div className="field-row"><label className="field"><span>邮箱</span><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required placeholder="user@example.com" autoFocus /></label><label className="field"><span>显示名称</span><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} placeholder="用户姓名" /></label></div>
          <label className="field"><span>初始密码</span><input type="text" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={8} placeholder="至少 8 位，包含字母和数字" autoComplete="new-password" /><small>请通过安全渠道将初始密码告知用户，并提醒其首次登录后修改。</small></label>
          <div className="field-row"><label className="field"><span>账户角色</span><select value={role} onChange={(e) => setRole(e.target.value as 'user' | 'admin')}><option value="user">普通用户</option><option value="admin">管理员</option></select></label><label className="switch-field modal-switch"><div><strong>立即启用账户</strong><p>关闭后用户无法登录，可稍后在列表中启用。</p></div><input type="checkbox" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} /><span className="switch" /></label></div>
          {error && <div className="form-error">{error}</div>}
          <div className="modal-actions"><button type="button" className="button button--secondary" onClick={onClose}>取消</button><button type="submit" className="button button--primary" disabled={busy}><UserPlus size={16} />{busy ? '正在创建…' : '创建用户'}</button></div>
        </form>
      </div>
    </div>
  );
}
