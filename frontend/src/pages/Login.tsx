import { useState, type FormEvent } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { ArrowRight, Check, Eye, EyeOff, FileText, LockKeyhole, ScanText, Sparkles } from 'lucide-react';
import { sanitizeRedirect, useAuth } from '../auth';
import { Logo, ProviderMark } from '../components/ui';

export default function LoginPage() {
  const { site, login, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const from = sanitizeRedirect((location.state as { from?: unknown } | null)?.from);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      if (mode === 'login') await login(email, password);
      else await register(email, name, password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败，请稍后重试');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <section className="auth-story">
        <div className="auth-story__noise" />
        <header><Logo /></header>
        <div className="auth-story__content">
          <div className="eyebrow eyebrow--light"><Sparkles size={14} /> DOCUMENT INTELLIGENCE WORKSPACE</div>
          <h1>{site?.siteName || '页流 DocFlow'}<br /><em>把 PDF，变成可用数据。</em></h1>
          <p className="auth-story__lead">{site?.tagline || '一个入口，连接 MinerU 与 PaddleOCR 的多模型识别能力。'}</p>
          <div className="auth-provider-row">
            <div className="auth-provider"><ProviderMark provider="mineru" /><div><strong>MinerU</strong><small>精准解析 · Agent 轻量解析</small></div></div>
            <div className="auth-provider"><ProviderMark provider="paddle" /><div><strong>PaddleOCR</strong><small>PP-StructureV3 · OCR · VL</small></div></div>
          </div>
          <div className="auth-features">
            <div><span><ScanText size={18} /></span><div><strong>多引擎识别</strong><p>按文档复杂度自由切换供应商与模型。</p></div></div>
            <div><span><FileText size={18} /></span><div><strong>结果可沉淀</strong><p>Markdown、JSON、图片与原始结果统一保存。</p></div></div>
            <div><span><LockKeyhole size={18} /></span><div><strong>私有任务空间</strong><p>每个账户独立管理文件、记录与下载产物。</p></div></div>
          </div>
        </div>
        <footer className="auth-story__foot"><span>Built for documents that matter.</span><span>© {new Date().getFullYear()} {site?.siteName || 'DocFlow'}</span></footer>
      </section>

      <section className="auth-panel">
        <div className="auth-card">
          <div className="auth-card__head">
            <div className="eyebrow">{mode === 'login' ? 'WELCOME BACK' : 'CREATE ACCOUNT'}</div>
            <h2>{mode === 'login' ? '登录工作台' : '创建你的账号'}</h2>
            <p>{mode === 'login' ? '登录后即可提交文档并使用全部识别能力。' : '注册后拥有独立的任务记录与结果空间。'}</p>
          </div>
          <div className="auth-tabs" role="tablist">
            <button type="button" role="tab" aria-selected={mode === 'login'} className={mode === 'login' ? 'active' : ''} onClick={() => { setMode('login'); setError(''); }}>登录</button>
            {site?.allowRegistration !== false && <button type="button" role="tab" aria-selected={mode === 'register'} className={mode === 'register' ? 'active' : ''} onClick={() => { setMode('register'); setError(''); }}>注册</button>}
          </div>
          {mode === 'register' && site?.allowRegistration === false ? (
            <div className="notice notice--warning">站点暂未开放公开注册，请联系管理员创建账户。</div>
          ) : (
            <form className="form-stack" onSubmit={submit}>
              {mode === 'register' && (
                <label className="field"><span>显示名称</span><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} placeholder="例如：张明" autoComplete="name" /></label>
              )}
              <label className="field"><span>邮箱</span><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required placeholder="name@example.com" autoComplete="email" /></label>
              <label className="field">
                <span>密码</span>
                <div className="password-toggle-field">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    minLength={mode === 'register' ? 8 : undefined}
                    placeholder={mode === 'register' ? '至少 8 位，包含字母和数字' : '输入登录密码'}
                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  >
                    {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </label>
              {error && <div className="form-error">{error}</div>}
              <button className="button button--primary button--wide button--lg" disabled={busy}>
                {busy ? <span className="button-spinner" /> : mode === 'login' ? '登录并进入工作台' : '注册并开始使用'}
                {!busy && <ArrowRight size={18} />}
              </button>
            </form>
          )}
          <div className="auth-assurance"><Check size={15} /> 会话采用 HttpOnly Cookie 保护，供应商密钥仅保存在服务端。</div>
        </div>
      </section>
    </div>
  );
}
