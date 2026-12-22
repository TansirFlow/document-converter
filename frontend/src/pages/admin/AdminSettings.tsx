import { useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, ClipboardList, Save, Settings2, ShieldCheck } from 'lucide-react';
import { adminApi } from '../../api';
import { PageLoading, formatDate } from '../../components/ui';

export default function AdminSettingsPage() {
  const [siteName, setSiteName] = useState(''); const [tagline, setTagline] = useState(''); const [allowRegistration, setAllowRegistration] = useState(true); const [maxUploadMb, setMaxUploadMb] = useState(200);
  const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [audit, setAudit] = useState<{ id: number; actorUserId?: number; action: string; targetType: string; targetId: string; ipAddress: string; createdAt: string }[]>([]);
  useEffect(() => {
    Promise.all([adminApi.settings(), adminApi.audit(1, 20)]).then(([settingsRes, auditRes]) => {
      const s = settingsRes.settings; setSiteName(s.siteName); setTagline(s.siteTagline); setAllowRegistration(s.allowRegistration); setMaxUploadMb(s.maxUploadMb); setAudit(auditRes.items);
    }).finally(() => setLoading(false));
  }, []);
  if (loading) return <PageLoading label="正在读取站点设置" />;
  const save = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setMessage(null);
    try { await adminApi.updateSettings({ siteName, siteTagline: tagline, allowRegistration, maxUploadMb }); setMessage({ ok: true, text: '站点设置已保存' }); }
    catch (err) { setMessage({ ok: false, text: err instanceof Error ? err.message : '保存失败' }); } finally { setBusy(false); }
  };
  return (
    <div className="admin-page-stack">
      <div className="admin-two-col">
        <section className="panel">
          <div className="panel-title"><div><span className="eyebrow">SITE SETTINGS</span><h2><Settings2 size={18} /> 站点基础设置</h2></div></div>
          <form className="form-stack" onSubmit={save}>
            <label className="field"><span>站点名称</span><input value={siteName} onChange={(e) => setSiteName(e.target.value)} maxLength={80} required /></label>
            <label className="field"><span>站点标语</span><input value={tagline} onChange={(e) => setTagline(e.target.value)} maxLength={160} /></label>
            <label className="field"><span>全局单文件上传上限（MB）</span><input type="number" min={10} max={200} value={maxUploadMb} onChange={(e) => setMaxUploadMb(Number(e.target.value))} /><small>实际限制还会受具体模型限制约束，服务器环境上限为部署配置中的值。</small></label>
            <label className="switch-field"><div><strong>允许新用户注册</strong><p>关闭后只有现有用户可以登录；首个管理员仍可通过环境变量初始化。</p></div><input type="checkbox" checked={allowRegistration} onChange={(e) => setAllowRegistration(e.target.checked)} /><span className="switch" /></label>
            {message && <div className={`provider-feedback ${message.ok ? 'ok' : 'error'}`}>{message.ok ? <CheckCircle2 size={17} /> : <ShieldCheck size={17} />}{message.text}</div>}
            <button className="button button--primary" disabled={busy}><Save size={16} />{busy ? '保存中…' : '保存站点设置'}</button>
          </form>
        </section>
        <section className="panel security-notes"><div className="panel-title"><div><span className="eyebrow">SECURITY MODEL</span><h2><ShieldCheck size={18} /> 安全说明</h2></div></div><ul><li>登录会话使用随机会话令牌与服务端哈希存储，Cookie 为 HttpOnly。</li><li>所有账户写操作都需要会话绑定的 CSRF Token。</li><li>供应商 API Key 使用随机主密钥加密，管理后台不回显明文。</li><li>上传文件与识别结果按任务隔离，资源接口校验任务归属。</li><li>公开仓库不包含任何生产凭证，部署密钥仅存于服务器环境。</li></ul></section>
      </div>
      <section className="panel panel--flush">
        <div className="panel-title panel-title--padded"><div><span className="eyebrow">AUDIT TRAIL</span><h2><ClipboardList size={18} /> 最近操作日志</h2></div></div>
        <div className="table-wrap"><table className="data-table"><thead><tr><th>时间</th><th>操作</th><th>目标</th><th>操作者 ID</th><th>IP</th></tr></thead><tbody>{audit.map((row) => <tr key={row.id}><td className="muted-cell">{formatDate(row.createdAt)}</td><td><code className="inline-code">{row.action}</code></td><td>{row.targetType} · {row.targetId}</td><td className="muted-cell">{row.actorUserId ?? '系统'}</td><td className="muted-cell">{row.ipAddress}</td></tr>)}</tbody></table></div>
      </section>
    </div>
  );
}
