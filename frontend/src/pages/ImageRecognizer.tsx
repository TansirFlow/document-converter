import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight, CheckCircle2, FileImage, FileText, ImagePlus, Info, RefreshCw, ScanText,
  Sparkles, Trash2, WandSparkles,
} from 'lucide-react';
import { catalogApi, jobsApi } from '../api';
import { PageLoading, ProviderMark, formatBytes } from '../components/ui';
import type { FeatureDef, ModelDef, ProviderDef } from '../types';

type Goal = 'text' | 'document' | 'word';
interface SelectedFile { uid: string; file: File; previewUrl?: string; previewFailed?: boolean }
interface RecognitionScheme { key: string; provider: ProviderDef; feature: FeatureDef }

const GOALS: { id: Goal; name: string; desc: string; output: string; icon: JSX.Element }[] = [
  { id: 'text', name: '文字提取', desc: '快速识别图中文字，输出纯文本与可复制的 Markdown。', output: 'TXT · Markdown · JSON', icon: <ScanText size={21} /> },
  { id: 'document', name: '文档结构识别', desc: '还原版面、标题、列表、表格、公式与图片位置。', output: 'Markdown · JSON · 图片', icon: <Sparkles size={21} /> },
  { id: 'word', name: '识别并转 Word', desc: '识别图片或 PDF 中的内容，并生成可编辑的 DOCX 文档。', output: 'Word (.docx)', icon: <WandSparkles size={21} /> },
];
const IMAGE_OR_PDF = ['pdf', 'png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff', 'gif'];
const FILE_ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.gif';
const uid = () => Math.random().toString(36).slice(2, 10);
const extOf = (name: string) => (name.includes('.') ? name.split('.').pop()?.toLowerCase() || '' : '');

function mimeToImageExt(mime: string): string {
  const lower = mime.toLowerCase();
  if (lower === 'image/jpeg' || lower === 'image/jpg') return 'jpg';
  if (lower === 'image/webp') return 'webp';
  if (lower === 'image/bmp') return 'bmp';
  if (lower === 'image/gif') return 'gif';
  if (lower === 'image/tiff' || lower === 'image/tif') return 'tif';
  return 'png';
}

function normalizeClipboardImage(file: File, index: number): File {
  const ext = extOf(file.name);
  if (file.name && IMAGE_OR_PDF.includes(ext)) return file;
  const fallbackExt = mimeToImageExt(file.type);
  const suffix = index > 0 ? `-${index + 1}` : '';
  const name = `pasted-image-${Date.now()}${suffix}.${fallbackExt}`;
  return new File([file], name, {
    type: file.type || `image/${fallbackExt === 'jpg' ? 'jpeg' : fallbackExt}`,
    lastModified: Date.now(),
  });
}

function defaultOptions(model: ModelDef): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  model.options.forEach((option) => {
    result[option.key] = Array.isArray(option.default) ? [...option.default] : option.default;
  });
  return result;
}

function eligibleModels(providerId: string, feature: FeatureDef, goal: Goal): ModelDef[] {
  return feature.models.filter((model) => {
    if (model.available === false || model.disabled) return false;
    if (!model.extensions.some((item) => IMAGE_OR_PDF.includes(item))) return false;
    if (goal !== 'word') return true;
    if (providerId === 'paddle') return model.options.some((option) => option.key === 'exportWord');
    if (providerId === 'mineru') {
      const extra = model.options.find((option) => option.key === 'extraFormats');
      return Boolean(extra?.choices?.some((choice) => choice.value === 'docx'));
    }
    return false;
  });
}

export default function ImageRecognitionStudio() {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const previewUrlsRef = useRef<string[]>([]);
  const [providers, setProviders] = useState<ProviderDef[]>([]);
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [goal, setGoal] = useState<Goal>('text');
  const [schemeKey, setSchemeKey] = useState('');
  const [modelId, setModelId] = useState('');
  const [items, setItems] = useState<SelectedFile[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progressText, setProgressText] = useState('');
  const [error, setError] = useState('');
  const [submittedIds, setSubmittedIds] = useState<string[]>([]);

  const loadCatalog = useCallback(async () => {
    setLoadingCatalog(true);
    setCatalogError('');
    try {
      const res = await catalogApi.get();
      setProviders(res.providers);
    } catch (err) {
      setCatalogError(err instanceof Error ? err.message : '无法读取识别模型');
    } finally {
      setLoadingCatalog(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
    return () => {
      previewUrlsRef.current.forEach((url) => URL.revokeObjectURL(url));
      previewUrlsRef.current = [];
    };
  }, [loadCatalog]);

  const schemes = useMemo<RecognitionScheme[]>(() => {
    const providerMap = new Map(providers.map((provider) => [provider.id, provider]));
    const order: [string, string][] = goal === 'text'
      ? [['paddle', 'ocr'], ['mineru', 'precise'], ['mineru', 'agent']]
      : goal === 'document'
        ? [['mineru', 'precise'], ['paddle', 'document_parsing'], ['mineru', 'agent']]
        : [['mineru', 'precise'], ['paddle', 'document_parsing']];
    const result: RecognitionScheme[] = [];
    order.forEach(([providerId, featureId]) => {
      const provider = providerMap.get(providerId);
      const feature = provider?.features.find((item) => item.id === featureId);
      if (!provider || !feature || eligibleModels(providerId, feature, goal).length === 0) return;
      result.push({ key: `${providerId}:${featureId}`, provider, feature });
    });
    return result;
  }, [providers, goal]);

  const activeScheme = schemes.find((item) => item.key === schemeKey) || schemes[0] || null;
  const models = useMemo(
    () => activeScheme ? eligibleModels(activeScheme.provider.id, activeScheme.feature, goal) : [],
    [activeScheme, goal],
  );
  const activeModel = models.find((item) => item.id === modelId) || models[0] || null;

  useEffect(() => {
    if (schemes.length && !schemes.some((item) => item.key === schemeKey)) {
      setSchemeKey(schemes[0].key);
      setModelId('');
    }
  }, [schemes, schemeKey]);

  useEffect(() => {
    if (models.length && !models.some((item) => item.id === modelId)) setModelId(models[0].id);
  }, [models, modelId]);

  const activeGoal = GOALS.find((item) => item.id === goal)!;
  const maxMb = activeScheme?.feature.max_file_mb || 200;
  const incompatible = useMemo(
    () => items.filter((item) => activeModel && !activeModel.extensions.includes(extOf(item.file.name))),
    [items, activeModel],
  );
  const tooLarge = useMemo(
    () => items.filter((item) => item.file.size > maxMb * 1024 * 1024),
    [items, maxMb],
  );

  const addFiles = useCallback((incoming: File[]) => {
    if (busy) return;
    setError('');
    setSubmittedIds([]);
    const accepted = incoming.filter((file) => IMAGE_OR_PDF.includes(extOf(file.name)));
    if (accepted.length !== incoming.length) setError('仅支持 PDF 与常见图片格式：PNG、JPG、WEBP、BMP、TIF、GIF。');
    const room = Math.max(0, 5 - items.length);
    if (accepted.length > room) setError('一次最多提交 5 个文件，每个文件会创建独立任务。');
    const next = accepted.slice(0, room).map((file) => {
      const ext = extOf(file.name);
      const mime = file.type.toLowerCase();
      const canPreview = ext !== 'pdf'
        && ext !== 'tif'
        && ext !== 'tiff'
        && mime !== 'image/tiff'
        && mime !== 'image/tif'
        && (mime.startsWith('image/') || IMAGE_OR_PDF.includes(ext));
      const previewUrl = canPreview ? URL.createObjectURL(file) : undefined;
      if (previewUrl) previewUrlsRef.current.push(previewUrl);
      return { uid: uid(), file, previewUrl };
    });
    if (next.length) setItems((prev) => [...prev, ...next]);
  }, [busy, items.length]);

  useEffect(() => {
    if (loadingCatalog || Boolean(catalogError) || busy) return;
    const handlePaste = (event: ClipboardEvent) => {
      if (busy) return;
      if (event.target instanceof HTMLElement && event.target.closest('input, textarea, [contenteditable="true"]') !== null) return;
      const clipboardItems = Array.from(event.clipboardData?.items || []);
      const fromItems = clipboardItems
        .filter((item) => item.kind === 'file' && item.type.startsWith('image/'))
        .map((item) => item.getAsFile())
        .filter((file): file is File => Boolean(file));
      const rawFiles = fromItems.length
        ? fromItems
        : Array.from(event.clipboardData?.files || []).filter((file) => file.type.startsWith('image/'));
      if (!rawFiles.length) return;
      event.preventDefault();
      addFiles(rawFiles.map((file, index) => normalizeClipboardImage(file, index)));
    };
    window.addEventListener('paste', handlePaste);
    return () => window.removeEventListener('paste', handlePaste);
  }, [loadingCatalog, catalogError, busy, addFiles]);

  const removeItem = (id: string) => {
    if (busy) return;
    const target = items.find((item) => item.uid === id);
    if (target?.previewUrl) {
      URL.revokeObjectURL(target.previewUrl);
      previewUrlsRef.current = previewUrlsRef.current.filter((url) => url !== target.previewUrl);
    }
    setItems((prev) => prev.filter((item) => item.uid !== id));
    setSubmittedIds([]);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (busy) return;
    addFiles(Array.from(event.dataTransfer.files || []));
  };

  const canSubmit = Boolean(activeScheme && activeModel && items.length > 0 && !incompatible.length && !tooLarge.length && !busy);

  const submit = async () => {
    if (!canSubmit || !activeScheme || !activeModel) return;
    const batch = [...items];
    const priorSubmitted = submittedIds.length;
    setBusy(true);
    setError('');
    const created: string[] = [];
    try {
      for (let index = 0; index < batch.length; index += 1) {
        const current = batch[index];
        setProgressText(`正在提交 ${index + 1} / ${batch.length}：${current.file.name}`);
        const options = defaultOptions(activeModel);
        if (goal === 'text' && activeScheme.provider.id === 'paddle' && activeScheme.feature.id === 'ocr') {
          options.visualize = false;
        }
        if (goal === 'word') {
          if ('exportWord' in options) options.exportWord = true;
          if ('extraFormats' in options) options.extraFormats = ['docx'];
        }
        const form = new FormData();
        form.set('provider', activeScheme.provider.id);
        form.set('feature', activeScheme.feature.id);
        form.set('model', activeModel.id);
        form.set('input_mode', 'upload');
        form.set('options', JSON.stringify(options));
        form.set('file', current.file);
        const response = await jobsApi.create(form);
        created.push(response.job.id);
        if (current.previewUrl) {
          URL.revokeObjectURL(current.previewUrl);
          previewUrlsRef.current = previewUrlsRef.current.filter((url) => url !== current.previewUrl);
        }
        setItems((prev) => prev.filter((item) => item.uid !== current.uid));
      }
      setSubmittedIds((prev) => [...prev, ...created]);
      if (created.length === 1 && priorSubmitted === 0) navigate(`/app/jobs/${created[0]}`);
      else navigate('/app/jobs');
    } catch (err) {
      if (created.length) setSubmittedIds((prev) => [...prev, ...created]);
      const totalCreated = priorSubmitted + created.length;
      setError(totalCreated > 0
        ? `已提交 ${totalCreated} 个任务，剩余文件提交失败：${err instanceof Error ? err.message : '未知错误'}（可直接重试剩余文件）`
        : (err instanceof Error ? err.message : '图片识别任务提交失败'));
    } finally {
      setBusy(false);
      setProgressText('');
    }
  };

  if (loadingCatalog) return <div className="panel"><PageLoading label="正在加载识别与文字提取模型" /></div>;
  if (catalogError) {
    return (
      <div className="panel" style={{ padding: 24 }}>
        <div className="error-banner" style={{ marginTop: 0 }}>
          <Info size={20} />
          <div style={{ flex: 1 }}>
            <strong>识别模型加载失败</strong>
            <p>{catalogError}</p>
          </div>
          <button type="button" className="button button--secondary button--small" onClick={() => void loadCatalog()}>
            <RefreshCw size={14} /> 重试
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="recognition-layout">
      <main className="recognition-main">
        <section className="panel recognition-step">
          <div className="pdf-step__title"><span>01</span><div><h2>选择识别用途</h2><p>同一个文件可做纯文字提取、保留版面的文档解析，或直接转换成 Word。</p></div></div>
          <div className="recognition-goal-grid">
            {GOALS.map((item) => (
              <button type="button" key={item.id} disabled={busy} className={`recognition-goal ${goal === item.id ? 'active' : ''}`} onClick={() => { setGoal(item.id); setSchemeKey(''); setModelId(''); setError(''); setSubmittedIds([]); }}>
                <span>{item.icon}</span><div><strong>{item.name}</strong><small>{item.desc}</small><em>{item.output}</em></div>
              </button>
            ))}
          </div>
        </section>

        <section className="panel recognition-step">
          <div className="pdf-step__title"><span>02</span><div><h2>上传 PDF 或图片</h2><p>支持 PDF、PNG、JPG、WEBP、BMP、TIF；一次最多 5 个文件，每个文件创建独立识别任务。</p></div></div>
          <div
            className={`recognition-dropzone ${dragging ? 'dragging' : ''} ${busy ? 'disabled' : ''}`}
            aria-disabled={busy}
            onClick={() => { if (!busy) inputRef.current?.click(); }}
            onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <input ref={inputRef} type="file" accept={FILE_ACCEPT} multiple hidden disabled={busy} onChange={(event) => { addFiles(Array.from(event.target.files || [])); event.target.value = ''; }} />
            <span className="dropzone__icon"><ImagePlus size={26} /></span>
            <strong>拖拽图片或 PDF 到这里</strong>
            <p>也可以点击选择文件；不会在浏览器内修改原文件。</p>
            <span className="paste-hint">支持 Ctrl+V 直接粘贴截图</span>
          </div>
          {items.length > 0 && (
            <div className="recognition-files">
              {items.map((item) => {
                const ext = extOf(item.file.name);
                const supported = !activeModel || activeModel.extensions.includes(ext);
                const sizeOk = item.file.size <= maxMb * 1024 * 1024;
                return (
                  <div className={`recognition-file ${!supported || !sizeOk ? 'invalid' : ''}`} key={item.uid}>
                    <div className="recognition-file__preview">
                      {item.previewUrl && !item.previewFailed ? (
                        <img
                          src={item.previewUrl}
                          alt={item.file.name}
                          onError={() => setItems((prev) => prev.map((x) => (x.uid === item.uid ? { ...x, previewFailed: true } : x)))}
                        />
                      ) : ext === 'pdf' ? (
                        <FileText size={25} />
                      ) : (
                        <FileImage size={25} />
                      )}
                    </div>
                    <div className="recognition-file__info"><strong>{item.file.name}</strong><small>{formatBytes(item.file.size)} · {ext.toUpperCase()}</small>{!supported && <em>当前模型不支持此格式</em>}{!sizeOk && <em>超过 {maxMb} MB 限制</em>}</div>
                    <button type="button" className="icon-button" aria-label="移除文件" onClick={() => removeItem(item.uid)} disabled={busy}><Trash2 size={16} /></button>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="panel recognition-step">
          <div className="pdf-step__title"><span>03</span><div><h2>选择识别引擎与模型</h2><p>PaddleOCR 适合通用 OCR 与文档解析；MinerU 适合复杂版面、公式与表格。</p></div></div>
          <div className="recognition-scheme-grid">
            {schemes.map((scheme) => (
              <button type="button" key={scheme.key} disabled={busy} className={`recognition-scheme ${activeScheme?.key === scheme.key ? 'active' : ''}`} onClick={() => { setSchemeKey(scheme.key); setModelId(''); setError(''); }}>
                <ProviderMark provider={scheme.provider.id} /><div><span>{scheme.provider.name}</span><strong>{scheme.feature.name}</strong><small>{scheme.feature.description}</small></div>
                {scheme.feature.tag && <em>{scheme.feature.tag}</em>}
              </button>
            ))}
          </div>
          {schemes.length === 0 && <div className="form-error form-error--box">当前没有可用识别接口，请管理员检查供应商启用状态与凭证配置。</div>}
          {models.length > 0 && (
            <>
              <div className="recognition-subtitle"><CheckCircle2 size={15} /><span>选择模型</span><small>{activeScheme?.provider.name} · {activeScheme?.feature.name}</small></div>
              <div className="model-choice-grid recognition-model-grid">
                {models.map((model) => (
                  <button type="button" key={model.id} disabled={busy} className={`model-choice ${activeModel?.id === model.id ? 'selected' : ''}`} onClick={() => { setModelId(model.id); setError(''); }}>
                    <div className="model-choice__head"><strong>{model.name}</strong>{model.tag && <em>{model.tag}</em>}<span className="model-radio">{activeModel?.id === model.id && <i />}</span></div>
                    <p>{model.description}</p>
                  </button>
                ))}
              </div>
            </>
          )}
        </section>

        {error && <div className="form-error form-error--box">{error}{submittedIds.length > 0 && <button type="button" className="button button--subtle button--small" onClick={() => navigate('/app/jobs')}>查看已提交任务</button>}</div>}
      </main>

      <aside className="recognition-aside">
        <div className="summary-card">
          <div className="eyebrow">RECOGNITION SUMMARY</div>
          <h3>识别任务摘要</h3>
          <div className="summary-provider">
            {activeScheme && <ProviderMark provider={activeScheme.provider.id} />}
            <div><strong>{activeScheme?.provider.name || '请选择识别引擎'}</strong><span>{activeScheme ? `${activeScheme.feature.name} · ${activeModel?.name || '—'}` : '等待选择'}</span></div>
          </div>
          <dl>
            <div><dt>使用场景</dt><dd>{activeGoal.name}</dd></div>
            <div><dt>待处理文件</dt><dd>{items.length} 个 · {items.length ? `${items.length} 个任务` : '—'}</dd></div>
            <div><dt>单文件限制</dt><dd>{maxMb} MB{activeScheme?.feature.max_pages ? ` · ${activeScheme.feature.max_pages} 页` : ''}</dd></div>
            <div><dt>预计输出</dt><dd>{goal === 'word' ? 'Word (.docx)' : activeGoal.output}</dd></div>
          </dl>
          <div className="summary-divider" />
          <div className={`summary-ready ${canSubmit ? '' : 'summary-ready--pending'}`}>
            <span>{canSubmit ? <CheckCircle2 size={16} /> : <Info size={16} />}</span>
            <div><strong>{canSubmit ? '识别方案已就绪' : busy ? '正在提交任务' : '等待选择文件与模型'}</strong><span>{canSubmit ? '提交后会自动轮询识别进度，完成后可预览并下载结果。' : busy ? progressText : '请上传图片或 PDF，并选择可用的识别模型。'}</span></div>
          </div>
          <button type="button" className="button button--primary button--wide button--lg" disabled={!canSubmit} onClick={() => void submit()}>
            {busy ? <><span className="button-spinner" />{progressText || '正在提交…'}</> : <>开始识别 <ArrowRight size={18} /></>}
          </button>
          <p className="summary-note">提交后文件会发送给你选择的第三方识别服务处理；每个文件单独计为一次识别任务。</p>
        </div>
        <div className="recognition-pipeline-note">
          <strong><FileImage size={15} /> 图片与 PDF 都能识别</strong>
          <p>识别服务会按页将 PDF 渲染为图像后执行 OCR 或版面分析；上传的图片则直接进入识别流程。不同模型的中文、公式、表格和手写能力有所差异。</p>
        </div>
      </aside>
    </div>
  );
}