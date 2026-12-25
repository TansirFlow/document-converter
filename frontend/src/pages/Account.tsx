import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { CheckCircle2, KeyRound, Laptop2, LogOut, RefreshCw, Save, ShieldAlert, Trash2, UserRound } from 'lucide-react';
import { accountApi } from '../api';
import { useAuth } from '../auth';
import { PageHeader, PageLoading, formatDate } from '../components/ui';
import type { AccountOverview } from '../types';

interface SessionItem { id: number; current: boolean; ipAddress: string; userAgent: string; createdAt: string; lastSeenAt: string; expiresAt: string }

export default function AccountPage() {
  const { user, refreshMe, clearLocalAuth } = useAuth();
  const [overview, setOverview] = useState<AccountOverview | null>(null);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [name, setName] = useState(user?.name || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [deletePassword, setDeletePassword] = useState('');
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const toastTimerRef = useRef<number | null>(null);

  const loadSessions = useCallback(() => accountApi.sessions().then((res) => setSessions(res.items)), []);

  const loadAccount = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const [overviewData, sessionData] = await Promise.all([accountApi.overview(), accountApi.sessions()]);
      setOverview(overviewData);
      setSessions(sessionData.items);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : '无法读取账户信息');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAccount();
  }, [loadAccount]);

  useEffect(() => {
    if (user) setName(user.name);
  }, [user?.name]);

  useEffect(() => () => {
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
  }, []);

  if (loading) return <PageLoading label="正在读取账户信息" />;
  if (loadError || !overview) {
    return (
      <div className="panel" style={{ padding: 24 }}>
        <div className="error-banner" style={{ marginTop: 0 }}>
          <ShieldAlert size={20} />
          <div style={{ flex: 1 }}>
            <strong>账户信息加载失败</strong>
            <p>{loadError || '请求失败，请检查网络后重试'}</p>
          </div>
          <button type="button" className="button button--secondary button--small" onClick={() => void loadAccount()}>
            <RefreshCw size={14} /> 重试
          </button>
        </div>
      </div>
    );
  }

  const otherSessionCount = sessions.filter((s) => !s.current).length;

  const notify = (type: 'success' | 'error', text: string) => {
    setMessage({ type, text });
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => {
      setMessage(null);
      toastTimerRef.current = null;
    }, type === 'error' ? 5500 : 3500);
  };

  const saveProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || name.trim() === user?.name) return;
    setBusy('profile');
    try {
      await accountApi.updateProfile(name.trim());
      await refreshMe();
      notify('success', '显示名称已更新');
    } catch (err) {
      notify('error', err instanceof Error ? err.message : '更新失败');
    } finally {
      setBusy('');
    }
  };

  const changePassword = async (e: FormEvent) => {
    e.preventDefault();
    if (newPassword !== confirmPassword) { notify('error', '两次输入的新密码不一致'); return; }
    setBusy('password');
    try {
      const res = await accountApi.changePassword(currentPassword, newPassword, true);
      setCurrentPassword(''); setNewPassword(''); setConfirmPassword(''); await loadSessions();
      notify('success', `密码已更新${res.revokedOtherSessions ? `，并退出其他 ${res.revokedOtherSessions} 个会话` : ''}`);
    } catch (err) { notify('error', err instanceof Error ? err.message : '修改失败'); } finally { setBusy(''); }
  };

  const revokeSession = async (id: number) => {
    if (busy) return;
    setBusy(`revoke:${id}`);
    try {
      await accountApi.revokeSession(id);
      await loadSessions();
      notify('success', '该设备已退出');
    } catch (err) {
      notify('error', err instanceof Error ? err.message : '操作失败');
    } finally {
      setBusy('');
    }
  };

  const revokeOthers = async () => {
    if (busy || otherSessionCount === 0) return;
    setBusy('revoke-others');
    try {
      const res = await accountApi.revokeOthers();
      await loadSessions();
      notify('success', `已退出其他 ${res.revoked} 个会话`);
    } catch (err) {
      notify('error', err instanceof Error ? err.message : '操作失败');
    } finally {
      setBusy('');
    }
  };

  const deleteAccount = async (e: FormEvent) => {
    e.preventDefault();
    if (!deletePassword || busy === 'delete') return;
    if (!window.confirm('此操作会永久删除账号、全部任务记录和结果文件，且无法恢复。确定继续吗？')) return;
    setBusy('delete');
    try {
      await accountApi.deleteAccount(deletePassword);
      clearLocalAuth();
    } catch (err) {
      notify('error', err instanceof Error ? err.message : '删除失败');
      setBusy('');
    }
  };

  return (
    <div className="page-stack">
      <PageHeader eyebrow="ACCOUNT & SECURITY" title="账户中心" description="管理个人资料、登录安全与活跃会话。" />
      {message && <div className={`toast-inline ${message.type}`}>{message.type === 'success' ? <CheckCircle2 size={17} /> : <ShieldAlert size={17} />}{message.text}</div>}
      <div className="account-stats">
        <div><span>累计任务</span><strong>{overview.stats.totalJobs}</strong></div><div><span>成功率</span><strong>{overview.stats.successRate}%</strong></div><div><span>已完成</span><strong>{overview.stats.succeeded}</strong></div><div><span>正在处理</span><strong>{overview.stats.active}</strong></div>
      </div>

      <div className="account-grid">
        <section className="panel account-card">
          <div className="panel-title"><div><span className="eyebrow">PROFILE</span><h2><UserRound size={19} /> 个人资料</h2></div></div>
          <form className="form-stack" onSubmit={saveProfile}>
            <label className="field"><span>邮箱</span><input value={user?.email || ''} disabled /><small>邮箱是登录凭证，当前版本不支持更改。</small></label>
            <label className="field"><span>显示名称</span><input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} required /></label>
            <button type="submit" className="button button--primary" disabled={busy === 'profile' || !name.trim() || name.trim() === user?.name}><Save size={16} />{busy === 'profile' ? '保存中…' : '保存资料'}</button>
          </form>
        </section>

        <section className="panel account-card">
          <div className="panel-title"><div><span className="eyebrow">PASSWORD</span><h2><KeyRound size={19} /> 修改密码</h2></div></div>
          <form className="form-stack" onSubmit={changePassword}>
            <label className="field"><span>当前密码</span><input type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required autoComplete="current-password" /></label>
            <div className="field-row"><label className="field"><span>新密码</span><input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required minLength={8} autoComplete="new-password" /></label><label className="field"><span>确认新密码</span><input type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} required minLength={8} autoComplete="new-password" /></label></div>
            <button type="submit" className="button button--primary" disabled={busy === 'password'}><KeyRound size={16} />{busy === 'password' ? '更新中…' : '更新密码并退出其他设备'}</button>
          </form>
        </section>
      </div>

      <section className="panel sessions-panel">
        <div className="panel-title">
          <div><span className="eyebrow">ACTIVE SESSIONS</span><h2><Laptop2 size={19} /> 登录会话</h2></div>
          <button type="button" className="button button--subtle" disabled={busy !== '' || otherSessionCount === 0} onClick={() => void revokeOthers()}>
            <LogOut size={15} /> {busy === 'revoke-others' ? '处理中…' : '退出其他设备'}
          </button>
        </div>
        <div className="session-list">
          {sessions.map((item) => (
            <div className="session-item" key={item.id}>
              <div className="session-icon"><Laptop2 size={19} /></div>
              <div className="session-info">
                <strong>{item.current ? '当前设备' : '其他设备'} <span>{item.ipAddress || '未知 IP'}</span></strong>
                <small>{item.userAgent || '未知客户端'}</small>
                <small>最近活跃 {formatDate(item.lastSeenAt)} · 到期 {formatDate(item.expiresAt)}</small>
              </div>
              {item.current ? (
                <span className="badge badge--success">当前会话</span>
              ) : (
                <button type="button" className="button button--subtle" disabled={busy !== ''} onClick={() => void revokeSession(item.id)}>
                  {busy === `revoke:${item.id}` ? '退出中…' : '退出'}
                </button>
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="panel danger-zone">
        <div><div className="eyebrow">DANGER ZONE</div><h2><Trash2 size={19} /> 删除账户</h2><p>永久删除个人资料、任务历史、上传文件与全部结果产物。</p></div>
        <form className="danger-form" onSubmit={deleteAccount}>
          <input type="password" placeholder="输入密码确认" value={deletePassword} onChange={(e) => setDeletePassword(e.target.value)} autoComplete="current-password" />
          <button type="submit" className="button button--danger" disabled={!deletePassword || busy === 'delete'}><Trash2 size={16} />{busy === 'delete' ? '删除中…' : '永久删除'}</button>
        </form>
      </section>
    </div>
  );
}
