import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, Check, ChevronDown, FileText, Gauge, Globe2, Info, RefreshCw, Sparkles, UploadCloud, X,
} from 'lucide-react';
import { catalogApi, jobsApi } from '../api';
import {
  EmptyState, PageLoading, ProviderMark, featureLabel, formatBytes,
} from '../components/ui';
import type { FeatureDef, ModelDef, ModelOption, ProviderDef } from '../types';

function optionDefault(option: ModelOption) {
  return Array.isArray(option.default) ? [...option.default] : option.default;
}

function fileExt(name: string): string {
  return name.includes('.') ? name.split('.').pop()?.toLowerCase() || '' : '';
}

function mimeToImageExt(mime: string): string {
  const lower = mime.toLowerCase();
  if (lower === 'image/jpeg' || lower === 'image/jpg') return 'jpg';
  if (lower === 'image/webp') return 'webp';
  if (lower === 'image/bmp') return 'bmp';
  if (lower === 'image/gif') return 'gif';
  if (lower === 'image/tiff' || lower === 'image/tif') return 'tif';
  return 'png';
}

function normalizePastedImage(raw: File, allowedExtensions: string[]): File {
  const ext = fileExt(raw.name);
  if (raw.name && ext && allowedExtensions.includes(ext)) return raw;
  const fallbackExt = mimeToImageExt(raw.type);
  const name = `pasted-image-${Date.now()}.${fallbackExt}`;
  return new File([raw], name, {
    type: raw.type || `image/${fallbackExt === 'jpg' ? 'jpeg' : fallbackExt}`,
    lastModified: Date.now(),
  });
}

export default function NewJobPage() {
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const urlProvider = search.get('provider') || '';
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [providers, setProviders] = useState<ProviderDef[]>([]);
  const [loading, setLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [providerId, setProviderId] = useState(urlProvider || 'mineru');
  const [featureId, setFeatureId] = useState('');
  const [modelId, setModelId] = useState('');
  const [inputMode, setInputMode] = useState<'upload' | 'url'>('upload');
  const [file, setFile] = useState<File | null>(null);
  const [sourceUrl, setSourceUrl] = useState('');
  const [options, setOptions] = useState<Record<string, unknown>>({});
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setCatalogError('');
    try {
      const res = await catalogApi.get();
      setProviders(res.providers);
      const nextProviderId =
        res.providers.find((p) => p.id === urlProvider && p.enabled)?.id ||
        res.providers.find((p) => p.enabled)?.id ||
        res.providers[0]?.id ||
        '';
      setProviderId(nextProviderId);
    } catch (err) {
      setCatalogError(err instanceof Error ? err.message : '无法加载识别引擎列表');
    } finally {
      setLoading(false);
    }
  }, [urlProvider]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  const provider = useMemo(() => providers.find((p) => p.id === providerId) || null, [providers, providerId]);
  const feature = useMemo<FeatureDef | null>(() => provider?.features.find((f) => f.id === featureId) || null, [provider, featureId]);
  const model = useMemo<ModelDef | null>(() => feature?.models.find((m) => m.id === modelId) || null, [feature, modelId]);

  useEffect(() => {
    if (!provider) return;
    const desired = provider.features.find((f) => f.id === featureId) || provider.features.find((f) => f.models.some((m) => m.available)) || provider.features[0];
    if (desired && desired.id !== featureId) setFeatureId(desired.id);
  }, [provider, featureId]);

  useEffect(() => {
    if (!feature) return;
    const desired = feature.models.find((m) => m.id === modelId) || feature.models.find((m) => m.available) || feature.models[0];
    if (desired && desired.id !== modelId) setModelId(desired.id);
    if (!feature.input_modes.includes(inputMode)) setInputMode(feature.input_modes[0] as 'upload' | 'url');
  }, [feature, modelId, inputMode]);

  const fileRef = useRef<File | null>(null);
  fileRef.current = file;

  const maxBytes = (feature?.max_file_mb || 1) * 1024 * 1024;
  const supportsImagePaste = Boolean(
    model?.extensions.some((ext) => ext === 'png' || ext === 'jpg' || ext === 'jpeg'),
  );

  const pickFile = useCallback((next: File | null) => {
    setError('');
    if (!next || !model) { setFile(next); return; }
    const ext = fileExt(next.name);
    if (!model.extensions.includes(ext)) {
      setError(`当前模型仅支持：${model.extensions.join('、')}`);
      return;
    }
    if (next.size > maxBytes) {
      setError(`文件超过 ${feature?.max_file_mb} MB 限制`);
      return;
    }
    setFile(next);
  }, [model, feature, maxBytes]);

  useEffect(() => {
    if (!model || !feature) return;
    const defaults: Record<string, unknown> = {};
    model.options.forEach((opt) => { defaults[opt.key] = optionDefault(opt); });
    setOptions(defaults);

    const currentFile = fileRef.current;
    if (currentFile) {
      const ext = fileExt(currentFile.name);
      const limitBytes = (feature.max_file_mb || 1) * 1024 * 1024;
      if (!model.extensions.includes(ext)) {
        setFile(null);
        setError(`已移除之前选择的文件「${currentFile.name}」：当前模型仅支持 ${model.extensions.join('、')}`);
      } else if (currentFile.size > limitBytes) {
        setFile(null);
        setError(`已移除之前选择的文件「${currentFile.name}」：超过当前功能 ${feature.max_file_mb} MB 限制`);
      }
    }
  }, [modelId, featureId, providerId, model, feature]);

  useEffect(() => {
    if (inputMode !== 'upload' || !supportsImagePaste || busy) return;
    const handlePaste = (event: ClipboardEvent) => {
      if (busy) return;
      if (event.target instanceof HTMLElement && event.target.closest('input, textarea, [contenteditable="true"]') !== null) return;
      const clipboardItems = Array.from(event.clipboardData?.items || []);
      const fromItems = clipboardItems
        .filter((item) => item.kind === 'file' && item.type.startsWith('image/'))
        .map((item) => item.getAsFile())
        .filter((item): item is File => Boolean(item));
      const imageFiles = fromItems.length
        ? fromItems
        : Array.from(event.clipboardData?.files || []).filter((item) => item.type.startsWith('image/'));
      if (!imageFiles.length) return;
      event.preventDefault();
      pickFile(normalizePastedImage(imageFiles[0], model?.extensions || []));
    };
    window.addEventListener('paste', handlePaste);
    return () => window.removeEventListener('paste', handlePaste);
  }, [inputMode, supportsImagePaste, busy, pickFile, model]);

  if (loading) return <PageLoading label="正在加载识别引擎" />;
  if (catalogError) {
    return (
      <div className="panel" style={{ padding: 24 }}>
        <div className="error-banner" style={{ marginTop: 0 }}>
          <Info size={20} />
          <div style={{ flex: 1 }}>
            <strong>识别引擎加载失败</strong>
            <p>{catalogError}</p>
          </div>
          <button type="button" className="button button--secondary button--small" onClick={() => void loadCatalog()}>
            <RefreshCw size={14} /> 重试
          </button>
        </div>
      </div>
    );
  }
  if (!provider) return <EmptyState title="没有可用供应商" description="请联系管理员启用供应商。" />;

  const selectedFeature = feature;
  const selectedModel = model;
  const activeOptions = (selectedModel?.options || []).filter((opt) => !opt.modes || opt.modes.includes(inputMode));
  const basicOptions = activeOptions.filter((o) => !o.advanced);
  const advancedOptions = activeOptions.filter((o) => o.advanced);
  const hasInput = inputMode === 'upload' ? Boolean(file) : Boolean(sourceUrl.trim());

  const selectProvider = (id: string) => {
    setProviderId(id);
    setFeatureId('');
    setModelId('');
    setError('');
  };
  const selectFeature = (id: string) => {
    setFeatureId(id);
    setModelId('');
    setError('');
  };
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    pickFile(event.dataTransfer.files?.[0] || null);
  };
  const setOption = (key: string, value: unknown) => setOptions((prev) => ({ ...prev, [key]: value }));

  const submit = async () => {
    setError('');
    if (!selectedFeature || !selectedModel) return;
    if (!selectedModel.available) { setError(selectedModel.unavailableReason || '当前模型不可用'); return; }
    if (inputMode === 'upload' && !file) { setError('请先选择要识别的文件'); return; }
    if (inputMode === 'url') {
      try {
        const parsed = new URL(sourceUrl);
        if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error();
      } catch { setError('请输入有效的 http / https 文件地址'); return; }
    }
    const payloadOptions: Record<string, unknown> = {};
    activeOptions.forEach((opt) => { payloadOptions[opt.key] = options[opt.key]; });
    const form = new FormData();
    form.set('provider', providerId);
    form.set('feature', selectedFeature.id);
    form.set('model', selectedModel.id);
    form.set('input_mode', inputMode);
    form.set('options', JSON.stringify(payloadOptions));
    if (inputMode === 'upload' && file) form.set('file', file);
    if (inputMode === 'url') form.set('source_url', sourceUrl.trim());
    setBusy(true);
    try {
      const res = await jobsApi.create(form);
      navigate(`/app/jobs/${res.job.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '提交任务失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="new-job-page">
      <div className="page-head">
        <div><div className="eyebrow"><Sparkles size={14} /> NEW RECOGNITION</div><h1>创建识别任务</h1><p>按步骤选择供应商、识别类型与模型，再提交文档。</p></div>
      </div>

      <div className="workflow-steps">
        <span className="done"><i>1</i> 供应商</span><b /><span className={featureId ? 'done' : 'active'}><i>2</i> 识别类型</span><b /><span className={selectedModel?.available ? 'done' : 'active'}><i>3</i> 模型与参数</span><b /><span className={hasInput ? 'done' : selectedModel?.available ? 'active' : ''}><i>4</i> 提交解析</span>
      </div>

      <div className="workspace-grid">
        <main className="workspace-main">
          <section className="form-card">
            <div className="form-card__title"><span>01</span><div><h2>选择供应商</h2><p>不同供应商在版面理解、OCR 与输出格式上各有侧重。</p></div></div>
            <div className="choice-grid choice-grid--2">
              {providers.map((item) => (
                <button type="button" key={item.id} disabled={!item.enabled} className={`provider-choice provider-choice--${item.id} ${providerId === item.id ? 'selected' : ''}`} onClick={() => selectProvider(item.id)}>
                  <ProviderMark provider={item.id} />
                  <div><strong>{item.name}</strong><small>{item.eyebrow}</small></div>
                  {providerId === item.id && <span className="choice-check"><Check size={14} /></span>}
                  {!item.enabled && <span className="choice-disabled">管理员已停用</span>}
                </button>
              ))}
            </div>
          </section>

          <section className="form-card">
            <div className="form-card__title"><span>02</span><div><h2>选择识别功能</h2><p>{provider.name} 提供以下不同定位的识别能力。</p></div></div>
            <div className="feature-choice-grid">
              {provider.features.map((item) => {
                const availableCount = item.models.filter((m) => m.available).length;
                return (
                  <button type="button" key={item.id} className={`feature-choice ${featureId === item.id ? 'selected' : ''}`} onClick={() => selectFeature(item.id)}>
                    <div className="feature-choice__top"><div><strong>{item.name}</strong>{item.tag && <em>{item.tag}</em>}</div><span>{availableCount}/{item.models.length} 个模型可用</span></div>
                    <p>{item.description}</p>
                    <div className="feature-choice__meta"><span>≤ {item.max_file_mb} MB</span>{item.max_pages && <span>≤ {item.max_pages} 页</span>}<span>{item.output_formats.map((x) => x.toUpperCase()).join(' / ')}</span></div>
                  </button>
                );
              })}
            </div>
          </section>

          {selectedFeature && (
            <section className="form-card">
              <div className="form-card__title"><span>03</span><div><h2>选择模型与引擎</h2><p>同一识别功能下可以选择不同模型版本。</p></div></div>
              <div className="model-choice-grid">
                {selectedFeature.models.map((item) => (
                  <button type="button" disabled={!item.available} key={item.id} className={`model-choice ${modelId === item.id ? 'selected' : ''} ${!item.available ? 'unavailable' : ''}`} onClick={() => { setModelId(item.id); setError(''); }} title={item.unavailableReason || ''}>
                    <div className="model-choice__head"><strong>{item.name}</strong>{item.tag && <em>{item.tag}</em>}{modelId === item.id && <span className="model-radio"><i /></span>}</div>
                    <p>{item.description}</p>
                    {!item.available && <small className="model-reason">{item.unavailableReason}</small>}
                  </button>
                ))}
              </div>
            </section>
          )}

          {selectedFeature && selectedModel && (
            <section className="form-card">
              <div className="form-card__title"><span>04</span><div><h2>添加文档</h2><p>从本地上传文件，或粘贴可被供应商访问的文件 URL。</p></div></div>
              <div className="segmented">
                <button type="button" className={inputMode === 'upload' ? 'active' : ''} onClick={() => setInputMode('upload')}><UploadCloud size={16} /> 本地上传</button>
                <button type="button" className={inputMode === 'url' ? 'active' : ''} onClick={() => setInputMode('url')}><Globe2 size={16} /> 远程 URL</button>
              </div>
              {inputMode === 'upload' ? (
                file ? (
                  <div className="selected-file">
                    <div className="selected-file__icon"><FileText size={24} /></div>
                    <div><strong>{file.name}</strong><span>{formatBytes(file.size)} · {(file.name.split('.').pop() || '').toUpperCase()}</span></div>
                    <button type="button" className="icon-button" aria-label="移除文件" onClick={() => pickFile(null)}><X size={18} /></button>
                  </div>
                ) : (
                  <div className={`dropzone ${dragging ? 'dragging' : ''}`} onClick={() => fileInputRef.current?.click()} onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
                    <input ref={fileInputRef} type="file" hidden accept={selectedModel.extensions.map((x) => `.${x}`).join(',')} onChange={(e) => { pickFile(e.target.files?.[0] || null); e.target.value = ''; }} />
                    <span className="dropzone__icon"><UploadCloud size={26} /></span>
                    <strong>拖拽文件到这里，或点击选择文件</strong>
                    <p>支持 {selectedModel.extensions.join(' / ')}，单个文件不超过 {selectedFeature.max_file_mb} MB</p>
                    {supportsImagePaste && <span className="paste-hint">支持 Ctrl+V 直接粘贴截图</span>}
                  </div>
                )
              ) : (
                <div className="url-input-wrap"><Globe2 size={18} /><input value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://example.com/document.pdf" /><button type="button" onClick={() => navigator.clipboard?.readText().then(setSourceUrl).catch(() => undefined)}>粘贴</button></div>
              )}
              {inputMode === 'url' && <p className="field-hint"><Info size={14} /> URL 必须能够从公网被识别服务访问；私有地址或需要登录的链接无法解析。</p>}
            </section>
          )}

          {selectedFeature && selectedModel && selectedModel.available && (
            <section className="form-card">
              <div className="form-card__title"><span>05</span><div><h2>识别参数</h2><p>默认值适合大多数文档，可按需调整。</p></div></div>
              <div className="options-grid">
                {basicOptions.map((opt) => <OptionControl key={opt.key} option={opt} value={options[opt.key]} onChange={(v) => setOption(opt.key, v)} />)}
              </div>
              {advancedOptions.length > 0 && (
                <details className="advanced-options"><summary><span><Gauge size={16} /> 高级参数</span><ChevronDown size={16} /></summary><div className="options-grid">{advancedOptions.map((opt) => <OptionControl key={opt.key} option={opt} value={options[opt.key]} onChange={(v) => setOption(opt.key, v)} />)}</div></details>
              )}
            </section>
          )}
          {error && <div className="form-error form-error--box">{error}</div>}
        </main>

        <aside className="workspace-summary">
          <div className="summary-card">
            <div className="eyebrow">TASK SUMMARY</div>
            <h3>任务摘要</h3>
            <div className="summary-provider"><ProviderMark provider={providerId} /><div><strong>{provider.name}</strong><span>{featureId ? featureLabel(providerId, featureId) : '请选择识别功能'}</span></div></div>
            <dl>
              <div><dt>模型</dt><dd>{selectedModel?.name || '—'}</dd></div>
              <div><dt>输入方式</dt><dd>{inputMode === 'upload' ? '本地上传' : '远程 URL'}</dd></div>
              <div><dt>文件限制</dt><dd>{selectedFeature ? `${selectedFeature.max_file_mb} MB${selectedFeature.max_pages ? ` / ${selectedFeature.max_pages} 页` : ''}` : '—'}</dd></div>
              <div><dt>输出格式</dt><dd>{selectedFeature ? [...selectedFeature.output_formats, ...(options.exportWord ? ['docx'] : [])].map((x) => x.toUpperCase()).join(' · ') : '—'}</dd></div>
            </dl>
            <div className="summary-divider" />
            {selectedModel?.available ? (
              <div className="summary-ready"><Check size={16} /><div><strong>引擎已就绪</strong><span>提交后将在后台自动轮询直到完成。</span></div></div>
            ) : (
              <div className="summary-unavailable"><Info size={16} />{selectedModel?.unavailableReason || '请选择可用模型'}</div>
            )}
            <button className="button button--primary button--wide button--lg" disabled={busy || !selectedModel?.available || (inputMode === 'upload' ? !file : !sourceUrl.trim())} onClick={submit}>
              {busy ? <><span className="button-spinner" />正在提交…</> : <>提交识别任务 <ArrowRight size={18} /></>}
            </button>
            <p className="summary-note">提交即表示你确认该文档可发送给所选第三方识别服务处理。</p>
          </div>
          <button className="back-link" type="button" onClick={() => navigate('/app')}><ArrowLeft size={15} /> 返回工作台</button>
        </aside>
      </div>
    </div>
  );
}

function OptionControl({ option, value, onChange }: { option: ModelOption; value: unknown; onChange: (value: unknown) => void }) {
  if (option.type === 'boolean') {
    const checked = Boolean(value);
    return (
      <label className="switch-field">
        <div><strong>{option.label}</strong>{option.help && <p>{option.help}</p>}</div>
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /><span className="switch" />
      </label>
    );
  }
  if (option.type === 'select') {
    return <label className="field"><span>{option.label}</span><select value={String(value ?? '')} onChange={(e) => onChange(e.target.value)}>{option.choices?.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select>{option.help && <small>{option.help}</small>}</label>;
  }
  if (option.type === 'multi_select') {
    const selected = Array.isArray(value) ? value as string[] : [];
    return <div className="field field--wide"><span>{option.label}</span><div className="chip-checks">{option.choices?.map((c) => <label key={c.value} className={selected.includes(c.value) ? 'checked' : ''}><input type="checkbox" checked={selected.includes(c.value)} onChange={(e) => onChange(e.target.checked ? [...selected, c.value] : selected.filter((x) => x !== c.value))} /><span>{c.label}</span></label>)}</div>{option.help && <small>{option.help}</small>}</div>;
  }
  if (option.type === 'number') {
    return <label className="field"><span>{option.label}</span><input type="number" value={String(value ?? option.default ?? '')} min={option.min} max={option.max} step={option.step} onChange={(e) => onChange(e.target.value === '' ? option.default : Number(e.target.value))} />{option.help && <small>{option.help}</small>}</label>;
  }
  return <label className="field"><span>{option.label}</span><input value={String(value ?? '')} placeholder={option.placeholder} onChange={(e) => onChange(e.target.value)} />{option.help && <small>{option.help}</small>}</label>;
}
