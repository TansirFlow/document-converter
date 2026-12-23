import { useEffect, useState } from 'react';
import { CheckCircle2, Eye, EyeOff, KeyRound, PlugZap, Save, ShieldCheck, TriangleAlert } from 'lucide-react';
import { adminApi } from '../../api';
import ProviderQuotaPanel from '../../components/ProviderQuotaPanel';
import { PageLoading, ProviderMark } from '../../components/ui';
import type { ProviderAdmin } from '../../types';

export default function AdminProvidersPage() {
  const [items, setItems] = useState<ProviderAdmin[]>([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => { adminApi.providers().then((res) => setItems(res.items)).finally(() => setLoading(false)); }, []);
  if (loading) return <PageLoading label="正在读取供应商配置" />;
  return (
    <div className="admin-page-stack">
      <div className="notice notice--info"><ShieldCheck size={18} /><span>供应商密钥使用服务端主密钥加密保存，页面只显示掩码。更新密钥时留空即可保留原值，任何明文都不会返回给浏览器。</span></div>
      <ProviderQuotaPanel />
      {items.map((item) => <ProviderEditor key={item.provider} initial={item} />)}
    </div>
  );
}

function ProviderEditor({ initial }: { initial: ProviderAdmin }) {
  const [enabled, setEnabled] = useState(initial.enabled);
  const [baseUrl, setBaseUrl] = useState(initial.baseUrl);
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [manualDailyQuota, setManualDailyQuota] = useState(initial.provider === 'paddle' ? String(initial.manualDailyQuotaPages ?? 20000) : '');
  const [clearKey, setClearKey] = useState(false);
  const [disabled, setDisabled] = useState<string[]>(initial.disabledModels);
  const [maskedKey, setMaskedKey] = useState(initial.maskedKey);
  const [hasKey, setHasKey] = useState(initial.hasKey);
  const [busy, setBusy] = useState('');
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const toggleModel = (key: string) => setDisabled((prev) => prev.includes(key) ? prev.filter((x) => x !== key) : [...prev, key]);
  const save = async () => {
    setBusy('save'); setFeedback(null);
    try {
      const manualQuota = Number(manualDailyQuota);
      if (initial.provider === 'paddle' && (!Number.isFinite(manualQuota) || manualQuota < 1)) {
        setFeedback({ ok: false, text: '请输入有效的每日额度（至少 1 页）' }); return;
      }
      const res = await adminApi.updateProvider(initial.provider, { enabled, baseUrl, apiKey: apiKey.trim() || undefined, clearApiKey: clearKey, disabledModels: disabled, manualDailyQuotaPages: initial.provider === 'paddle' ? manualQuota : undefined });
      if (initial.provider === 'paddle') setManualDailyQuota(res.provider.manualDailyQuotaPages != null ? String(res.provider.manualDailyQuotaPages) : String(manualQuota));
      setMaskedKey(res.provider.maskedKey); setHasKey(res.provider.hasKey); setApiKey(''); setClearKey(false);
      setFeedback({ ok: true, text: '配置已保存并立即生效' });
    } catch (err) { setFeedback({ ok: false, text: err instanceof Error ? err.message : '保存失败' }); } finally { setBusy(''); }
  };
  const test = async () => {
    setBusy('test'); setFeedback(null);
    try {
      const res = await adminApi.testProvider(initial.provider, baseUrl, apiKey.trim() || undefined);
      setFeedback({ ok: res.ok, text: res.message });
    } catch (err) { setFeedback({ ok: false, text: err instanceof Error ? err.message : '测试失败' }); } finally { setBusy(''); }
  };

  return (
    <section className="panel provider-editor">
      <div className="provider-editor__head">
        <div className="provider-editor__identity"><ProviderMark provider={initial.provider} /><div><div className="eyebrow">{initial.eyebrow}</div><h2>{initial.name}</h2><p>{initial.description}</p></div></div>
        <label className="status-switch"><span>{enabled ? '供应商已启用' : '供应商已停用'}</span><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /><i /></label>
      </div>
      <div className="provider-editor__body">
        <div className="provider-fields">
          <label className="field"><span>API Base URL</span><input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://..." spellCheck={false} /><small>用于调整供应商接口地址。除非供应商变更域名，否则不要修改。</small></label>
          <label className="field"><span>API Key / Token {hasKey && <em className="configured-pill"><CheckCircle2 size={12} /> 已加密保存</em>}</span><div className="secret-input"><KeyRound size={16} /><input type={showKey ? 'text' : 'password'} value={apiKey} onChange={(e) => { setApiKey(e.target.value); setClearKey(false); }} placeholder={hasKey ? `当前：${maskedKey}（留空保持不变）` : '尚未配置，请输入密钥'} autoComplete="new-password" /><button type="button" onClick={() => setShowKey((v) => !v)}>{showKey ? <EyeOff size={16} /> : <Eye size={16} />}</button></div>{hasKey && <label className="check-line"><input type="checkbox" checked={clearKey} onChange={(e) => { setClearKey(e.target.checked); if (e.target.checked) setApiKey(''); }} />清空已保存的密钥</label>}</label>
          {initial.provider === 'paddle' && <label className="field field--wide"><span>每日额度（页） <em className="configured-pill">手动配置</em></span><input type="number" min={1} max={10000000} step={1} value={manualDailyQuota} onChange={(e) => setManualDailyQuota(e.target.value)} placeholder="20000" /><small>官方 API 不返回实时额度；后台会用该额度与本站今日已完成页数计算用量比例和估算剩余，不包含官网或其他工具的消耗。</small></label>}
        </div>
        <div className="provider-actions"><button className="button button--secondary" onClick={test} disabled={busy !== '' || clearKey}><PlugZap size={16} />{busy === 'test' ? '测试中…' : '测试连接与鉴权'}</button><button className="button button--primary" onClick={save} disabled={busy !== ''}><Save size={16} />{busy === 'save' ? '保存中…' : '保存配置'}</button></div>
      </div>
      {feedback && <div className={`provider-feedback ${feedback.ok ? 'ok' : 'error'}`}>{feedback.ok ? <CheckCircle2 size={17} /> : <TriangleAlert size={17} />}{feedback.text}</div>}
      <div className="provider-models"><div className="provider-models__title"><h3>可用模型开关</h3><p>关闭后，用户端将无法选择该模型，但不会删除历史任务。</p></div><div className="model-toggles">{initial.models.map((m) => { const active = !disabled.includes(m.key); return <button type="button" key={m.key} className={`model-toggle ${active ? 'on' : 'off'}`} onClick={() => toggleModel(m.key)}><div><strong>{m.modelName}</strong><small>{m.featureName}{m.requiresToken ? ' · 需要 Token' : ' · 无需 Token'}</small></div><span><i /></span></button>; })}</div></div>
    </section>
  );
}
