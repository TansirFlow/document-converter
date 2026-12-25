import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, ClipboardList, RefreshCw, Save, Settings2, ShieldCheck, TriangleAlert } from 'lucide-react';
import { adminApi } from '../../api';
import { useAuth } from '../../auth';
import { EmptyState, PageLoading, formatDate } from '../../components/ui';
import type { AuditLogItem } from '../../types';

const AUDIT_PAGE_SIZE = 20;

const AUDIT_ACTION_LABEL: Record<string, string> = {
  'auth.login': '登录',
  'auth.register': '注册',
  'auth.logout': '退出登录',
  'job.create': '创建识别任务',
  'job.retry': '重新提交任务',
  'job.export_word': '导出 Word',
  'job.cancel': '取消任务',
  'job.delete': '删除任务',
  'job.pdf.create': 'PDF 处理',
  'admin.provider.update': '更新供应商配置',
  'admin.user.create': '创建用户',
  'admin.user.update': '更新用户状态/角色',
  'admin.user.status': '更新用户状态',
  'admin.user.reset_password': '重置用户密码',
  'admin.settings.update': '更新站点设置',
  'account.profile.update': '更新个人资料',
  'account.password.change': '修改密码',
  'account.session.revoke': '撤销会话',
  'account.sessions.revoke_others': '退出其他会话',
  'account.delete': '删除账户',
};

function formatActor(row: AuditLogItem): string {
  if (row.actorEmail) {
    return row.actorName ? `${row.actorName} (${row.actorEmail})` : row.actorEmail;
  }
  return row.actorUserId ? `用户 #${row.actorUserId}` : '系统';
}

export default function AdminSettingsPage() {
  const { refreshSite } = useAuth();
  const [siteName, setSiteName] = useState('');
  const [tagline, setTagline] = useState('');
  const [allowRegistration, setAllowRegistration] = useState(true);
  const [maxUploadMb, setMaxUploadMb] = useState(200);
  const [serverMaxUploadMb, setServerMaxUploadMb] = useState(205);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [audit, setAudit] = useState<AuditLogItem[]>([]);
  const [auditPage, setAuditPage] = useState(1);
  const [auditTotal, setAuditTotal] = useState(0);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState('');

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    setAuditError('');
    try {
      const [settingsRes, auditRes] = await Promise.all([
        adminApi.settings(),
        adminApi.audit(1, AUDIT_PAGE_SIZE),
      ]);
      const s = settingsRes.settings;
      setSiteName(s.siteName);
      setTagline(s.siteTagline);
      setAllowRegistration(s.allowRegistration);
      setMaxUploadMb(s.maxUploadMb);
      setServerMaxUploadMb(s.serverMaxUploadMb ?? 205);
      setAudit(auditRes.items);
      setAuditPage(auditRes.page);
      setAuditTotal(auditRes.total);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : '读取站点设置失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void loadInitial(); }, [loadInitial]);

  const loadAudit = useCallback(async (page: number) => {
    setAuditLoading(true);
    setAuditError('');
    try {
      const res = await adminApi.audit(page, AUDIT_PAGE_SIZE);
      setAudit(res.items);
      setAuditPage(res.page);
      setAuditTotal(res.total);
    } catch (err) {
      setAuditError(err instanceof Error ? err.message : '读取操作日志失败');
    } finally {
      setAuditLoading(false);
    }
  }, []);

  if (loading) return <PageLoading label="正在读取站点设置" />;
  if (loadError) {
    return (
      <div className="panel">
        <EmptyState
          icon={<TriangleAlert size={27} />}
          title="无法加载站点设置"
          description={loadError}
          action={<button type="button" className="button button--primary" onClick={() => void loadInitial()}><RefreshCw size={15} /> 重试</button>}
        />
      </div>
    );
  }

  const effectiveMaxUploadMb = Math.min(500, serverMaxUploadMb);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setMessage(null);
    if (!Number.isInteger(maxUploadMb) || maxUploadMb < 10 || maxUploadMb > effectiveMaxUploadMb) {
      setMessage({ ok: false, text: `全局单文件上传上限必须为 10 到 ${effectiveMaxUploadMb} 之间的整数（MB）` });
      return;
    }
    setBusy(true);
    try {
      const res = await adminApi.updateSettings({ siteName, siteTagline: tagline, allowRegistration, maxUploadMb });
      setSiteName(res.settings.siteName);
      setTagline(res.settings.siteTagline);
      setAllowRegistration(res.settings.allowRegistration);
      setMaxUploadMb(res.settings.maxUploadMb);
      if (res.settings.serverMaxUploadMb != null) setServerMaxUploadMb(res.settings.serverMaxUploadMb);
      await refreshSite();
      await loadAudit(1);
      setMessage({ ok: true, text: '站点设置已保存' });
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : '保存失败' });
    } finally {
      setBusy(false);
    }
  };

  const auditPages = Math.max(1, Math.ceil(auditTotal / AUDIT_PAGE_SIZE));

  return (
    <div className="admin-page-stack">
      <div className="admin-two-col">
        <section className="panel">
          <div className="panel-title"><div><span className="eyebrow">SITE SETTINGS</span><h2><Settings2 size={18} /> 站点基础设置</h2></div></div>
          <form className="form-stack" onSubmit={save}>
            <label className="field"><span>站点名称</span><input value={siteName} onChange={(e) => setSiteName(e.target.value)} maxLength={80} required /></label>
            <label className="field"><span>站点标语</span><input value={tagline} onChange={(e) => setTagline(e.target.value)} maxLength={160} /></label>
            <label className="field">
              <span>全局单文件上传上限（MB）</span>
              <input
                type="number"
                min={10}
                max={effectiveMaxUploadMb}
                step={1}
                value={maxUploadMb}
                onChange={(e) => setMaxUploadMb(Number(e.target.value))}
              />
              <small>可配置范围 10–{effectiveMaxUploadMb} MB；实际限制还会受具体模型与服务器环境上限（{serverMaxUploadMb} MB）约束。</small>
            </label>
            <label className="switch-field"><div><strong>允许新用户注册</strong><p>关闭后只有现有用户可以登录；首个管理员仍可通过环境变量初始化。</p></div><input type="checkbox" checked={allowRegistration} onChange={(e) => setAllowRegistration(e.target.checked)} /><span className="switch" /></label>
            {message && (
              <div className={`provider-feedback ${message.ok ? 'ok' : 'error'}`}>
                {message.ok ? <CheckCircle2 size={17} /> : <TriangleAlert size={17} />}
                {message.text}
              </div>
            )}
            <button type="submit" className="button button--primary" disabled={busy}><Save size={16} />{busy ? '保存中…' : '保存站点设置'}</button>
          </form>
        </section>
        <section className="panel security-notes"><div className="panel-title"><div><span className="eyebrow">SECURITY MODEL</span><h2><ShieldCheck size={18} /> 安全说明</h2></div></div><ul><li>登录会话使用随机会话令牌与服务端哈希存储，Cookie 为 HttpOnly。</li><li>所有账户写操作都需要会话绑定的 CSRF Token。</li><li>供应商 API Key 使用随机主密钥加密，管理后台不回显明文。</li><li>上传文件与识别结果按任务隔离，资源接口校验任务归属。</li><li>公开仓库不包含任何生产凭证，部署密钥仅存于服务器环境。</li></ul></section>
      </div>
      <div className="section-block">
        <section className="panel panel--flush">
          <div className="panel-title panel-title--padded">
            <div><span className="eyebrow">AUDIT TRAIL</span><h2><ClipboardList size={18} /> 最近操作日志</h2></div>
            <span className="panel-meta">共 {auditTotal} 条记录</span>
          </div>
          {auditError && (
            <div style={{ padding: '0 24px 16px' }}>
              <div className="form-error" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                <span>{auditError}</span>
                <button type="button" className="button button--subtle button--small" onClick={() => void loadAudit(auditPage)}>
                  <RefreshCw size={14} /> 重试
                </button>
              </div>
            </div>
          )}
          {auditLoading ? (
            <PageLoading label="正在读取操作日志" />
          ) : audit.length === 0 ? (
            !auditError && <EmptyState icon={<ClipboardList size={26} />} title="暂无操作日志" description="关键管理与账户操作记录将显示在这里。" />
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>时间</th><th>操作</th><th>目标</th><th>操作者</th><th>IP</th></tr></thead>
                <tbody>
                  {audit.map((row) => (
                    <tr key={row.id}>
                      <td className="muted-cell">{formatDate(row.createdAt)}</td>
                      <td>
                        {AUDIT_ACTION_LABEL[row.action] ? (
                          <><strong>{AUDIT_ACTION_LABEL[row.action]}</strong><small>{row.action}</small></>
                        ) : (
                          <code className="inline-code">{row.action}</code>
                        )}
                      </td>
                      <td>{[row.targetType, row.targetId].filter(Boolean).join(' · ') || '—'}</td>
                      <td className="muted-cell">{formatActor(row)}</td>
                      <td className="muted-cell">{row.ipAddress || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        {auditTotal > 0 && (
          <div className="pagination">
            <span>共 {auditTotal} 条日志 · 第 {auditPage}/{auditPages} 页</span>
            <div>
              <button type="button" disabled={auditLoading || auditPage <= 1} onClick={() => void loadAudit(auditPage - 1)}>上一页</button>
              <button type="button" disabled={auditLoading || auditPage >= auditPages} onClick={() => void loadAudit(auditPage + 1)}>下一页</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
