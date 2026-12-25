import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowDown, ArrowRight, ArrowUp, Combine, Crop, FileMinus, FileOutput, FileText, GripVertical, LayoutGrid,
  LoaderCircle, RotateCw, ScanText, Scissors, UploadCloud, X,
} from 'lucide-react';
import { pdfApi } from '../api';
import { PageHeader, formatBytes } from '../components/ui';
import type { PdfInspectResult } from '../types';
import ImageRecognizer from './ImageRecognizer';
import CropDesigner from './pdf/CropDesigner';
import DeleteDesigner from './pdf/DeleteDesigner';
import ExtractDesigner from './pdf/ExtractDesigner';
import OrganizeDesigner from './pdf/OrganizeDesigner';
import RotateDesigner from './pdf/RotateDesigner';
import { PdfPageImage, type DesignerConfig } from './pdf/shared';
import SplitDesigner from './pdf/SplitDesigner';

type OpId = 'merge' | 'split' | 'crop' | 'rotate' | 'extract' | 'delete_pages' | 'organize';
interface UploadItem { uid: string; file: File; inspection?: PdfInspectResult; error?: string }

const OPS: { id: OpId; name: string; desc: string; icon: JSX.Element; output: string; designerTitle: string; designerDesc: string }[] = [
  { id: 'merge', name: '合并 PDF', desc: '拖拽排列多个文件并合成一个 PDF', icon: <Combine size={21} />, output: 'merged.pdf', designerTitle: '调整合并队列', designerDesc: '拖动文件卡片或使用上下箭头排列合并顺序。' },
  { id: 'split', name: '可视化拆分', desc: '在页面之间点击插入剪刀分隔线', icon: <Scissors size={21} />, output: 'split.pdf', designerTitle: '可视化拆分工作台', designerDesc: '点击任意两页之间的位置插入或取消分隔线，像整理纸张一样拆分文档。' },
  { id: 'crop', name: '拖拽裁切', desc: '在真实 PDF 页面上拖动裁切框', icon: <Crop size={21} />, output: 'cropped.pdf', designerTitle: '拖拽裁切工作台', designerDesc: '直接拖动页面上的裁切框、四边或四角手柄，毫米数值会实时同步。' },
  { id: 'rotate', name: '旋转页面', desc: '点选页面并实时预览旋转方向', icon: <RotateCw size={21} />, output: 'rotated.pdf', designerTitle: '旋转页面工作台', designerDesc: '点击缩略图选择页面，右侧工具栏可切换 90°、180°、270°。' },
  { id: 'extract', name: '提取页面', desc: '点击页面并按选择顺序提取', icon: <FileOutput size={21} />, output: 'extracted-pages.pdf', designerTitle: '提取页面工作台', designerDesc: '点击页面加入底部输出序列，可自由调整先后顺序。' },
  { id: 'delete_pages', name: '删除页面', desc: '点击标记要移除的页面并预览结果', icon: <FileMinus size={21} />, output: 'pages-removed.pdf', designerTitle: '删除页面工作台', designerDesc: '红色标记的页面会被删除，其余页面保持原始顺序。' },
  { id: 'organize', name: '页面整理', desc: '拖动卡片重排、旋转、删除或插入空白页', icon: <LayoutGrid size={21} />, output: 'organized.pdf', designerTitle: '页面整理工作台', designerDesc: '拖动页面卡片直接调整顺序，并可逐页旋转或插入空白页。' },
];
const uid = () => Math.random().toString(36).slice(2, 10);
const emptyConfig: DesignerConfig = { options: {}, valid: false, summary: '' };
const isPdfFile = (file: File) => file.name.toLowerCase().endsWith('.pdf') || file.type === 'application/pdf';

export default function ToolsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const inputRef = useRef<HTMLInputElement>(null);
  const fileDragRef = useRef<number | null>(null);
  const inspectControllersRef = useRef<Map<string, AbortController>>(new Map());
  const initialOp = OPS.some((item) => item.id === searchParams.get('op')) ? (searchParams.get('op') as OpId) : 'merge';
  const initialMode: 'pdf' | 'recognition' = searchParams.get('mode') === 'recognition' ? 'recognition' : 'pdf';
  const [operation, setOperation] = useState<OpId>(initialOp);
  const operationRef = useRef<OpId>(operation);
  operationRef.current = operation;
  const [files, setFiles] = useState<UploadItem[]>([]);
  const [toolConfig, setToolConfig] = useState<DesignerConfig>(emptyConfig);
  const [dragging, setDragging] = useState(false);
  const [fileDrag, setFileDrag] = useState<number | null>(null);
  const [fileDrop, setFileDrop] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [outputName, setOutputName] = useState(OPS.find((item) => item.id === initialOp)!.output);
  const [toolboxMode, setToolboxMode] = useState<'pdf' | 'recognition'>(initialMode);
  const currentOp = OPS.find((item) => item.id === operation)!;
  const firstInspection = files[0]?.inspection;
  const inspecting = files.some((item) => !item.inspection && !item.error);
  const totalPages = files.reduce((sum, item) => sum + (item.inspection?.pageCount || 0), 0);

  const abortInspection = useCallback((id: string) => {
    const controller = inspectControllersRef.current.get(id);
    if (controller) {
      controller.abort();
      inspectControllersRef.current.delete(id);
    }
  }, []);

  const abortAllInspections = useCallback(() => {
    inspectControllersRef.current.forEach((controller) => controller.abort());
    inspectControllersRef.current.clear();
  }, []);

  useEffect(() => () => abortAllInspections(), [abortAllInspections]);

  useEffect(() => {
    const paramMode: 'pdf' | 'recognition' = searchParams.get('mode') === 'recognition' ? 'recognition' : 'pdf';
    const rawOp = searchParams.get('op');
    const paramOp: OpId = OPS.some((item) => item.id === rawOp) ? (rawOp as OpId) : 'merge';
    setToolboxMode((prev) => (prev === paramMode ? prev : paramMode));
    if (paramMode === 'pdf' && paramOp !== operationRef.current) {
      abortAllInspections();
      setOperation(paramOp);
      setFiles([]);
      setToolConfig(emptyConfig);
      setError('');
      setDragging(false);
      setFileDrag(null);
      setFileDrop(null);
      setOutputName(OPS.find((item) => item.id === paramOp)!.output);
    }
  }, [searchParams, abortAllInspections]);

  const switchMode = (nextMode: 'pdf' | 'recognition') => {
    if (busy) return;
    setToolboxMode(nextMode);
    const next = new URLSearchParams(searchParams);
    if (nextMode === 'recognition') {
      next.set('mode', 'recognition');
      next.delete('op');
    } else {
      next.delete('mode');
      next.set('op', operation);
    }
    setSearchParams(next, { replace: true });
  };

  const resetForOperation = (next: OpId) => {
    if (busy) return;
    abortAllInspections();
    setOperation(next); setFiles([]); setToolConfig(emptyConfig); setError(''); setDragging(false); setFileDrag(null); setFileDrop(null);
    setOutputName(OPS.find((item) => item.id === next)!.output);
    const params = new URLSearchParams(searchParams);
    params.delete('mode');
    params.set('op', next);
    setSearchParams(params, { replace: true });
  };

  const addFiles = async (incoming: File[]) => {
    if (!incoming.length || busy) return;
    setError('');
    const pdfOnly = incoming.filter(isPdfFile);
    const warnings: string[] = [];
    if (pdfOnly.length !== incoming.length) {
      warnings.push('仅支持 PDF 文件（.pdf），已忽略非 PDF 文件');
    }
    if (!pdfOnly.length) {
      setError('请选择有效的 PDF 文件（.pdf）');
      return;
    }
    const room = operation === 'merge' ? Math.max(0, 20 - files.length) : 1;
    if (operation === 'merge' && room === 0) {
      setError('一次最多合并 20 个 PDF 文件');
      return;
    }
    if (operation === 'merge' && pdfOnly.length > room) {
      warnings.push(`一次最多合并 20 个 PDF 文件，已忽略超出上限的 ${pdfOnly.length - room} 个文件`);
    }
    const limited = pdfOnly.slice(0, room);
    if (warnings.length) setError(warnings.join('；'));
    if (operation !== 'merge') abortAllInspections();
    const base = operation === 'merge' ? files : [];
    const newItems: UploadItem[] = limited.map((file) => ({ uid: uid(), file }));
    setFiles(operation === 'merge' ? [...base, ...newItems] : newItems);
    setToolConfig(emptyConfig);
    await Promise.all(newItems.map(async (item) => {
      const controller = new AbortController();
      inspectControllersRef.current.set(item.uid, controller);
      try {
        const inspection = await pdfApi.inspect(item.file, controller.signal);
        if (controller.signal.aborted) return;
        setFiles((prev) => prev.map((x) => x.uid === item.uid ? { ...x, inspection } : x));
      } catch (err) {
        if (controller.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')) return;
        const message = err instanceof Error ? err.message : '无法读取 PDF';
        setFiles((prev) => prev.map((x) => x.uid === item.uid ? { ...x, error: message } : x));
      } finally {
        if (inspectControllersRef.current.get(item.uid) === controller) {
          inspectControllersRef.current.delete(item.uid);
        }
      }
    }));
  };

  const onDropFiles = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (busy) return;
    void addFiles(Array.from(event.dataTransfer.files || []));
  };

  const removeFile = (id: string) => {
    if (busy) return;
    abortInspection(id);
    setFiles((prev) => prev.filter((item) => item.uid !== id));
    setToolConfig(emptyConfig);
  };

  const moveFile = (index: number, direction: -1 | 1) => {
    if (busy) return;
    setFiles((prev) => {
      const target = index + direction; if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev]; [copy[index], copy[target]] = [copy[target], copy[index]]; return copy;
    });
  };

  const dropFileAt = (target: number) => {
    const source = fileDragRef.current ?? fileDrag; setFileDrag(null); setFileDrop(null); fileDragRef.current = null;
    if (busy || source === null || source === target) return;
    setFiles((prev) => { const copy = [...prev]; const [moved] = copy.splice(source, 1); copy.splice(target, 0, moved); return copy; });
  };

  const canSubmit = useMemo(() => {
    if (busy || inspecting || files.length === 0 || files.some((item) => !item.inspection || item.error)) return false;
    if (operation === 'merge') return files.length >= 2;
    return toolConfig.valid;
  }, [busy, inspecting, files, operation, toolConfig.valid]);

  const submit = async () => {
    if (!canSubmit) { setError(operation === 'merge' ? '合并至少需要两个有效 PDF 文件' : '请先在上方工作台完成可视化设置'); return; }
    setBusy(true); setError('');
    try {
      const options = operation === 'merge' ? { outputName } : { ...toolConfig.options, outputName };
      const res = await pdfApi.createJob(operation, options, files.map((item) => item.file));
      navigate(`/app/jobs/${res.job.id}`);
    } catch (err) { setError(err instanceof Error ? err.message : 'PDF 处理失败'); } finally { setBusy(false); }
  };

  const renderDesigner = () => {
    if (!firstInspection) return null;
    const key = `${operation}-${firstInspection.previewId}`;
    if (operation === 'split') return <SplitDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    if (operation === 'crop') return <CropDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    if (operation === 'rotate') return <RotateDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    if (operation === 'extract') return <ExtractDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    if (operation === 'delete_pages') return <DeleteDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    if (operation === 'organize') return <OrganizeDesigner key={key} info={firstInspection} onConfig={setToolConfig} />;
    return null;
  };

  return (
    <div className="page-stack pdf-tools-page">
      <PageHeader eyebrow="DOCUMENT WORKBENCH" title="文档工具箱" description="既可以在真实 PDF 页面上可视化编辑，也可以上传图片或 PDF，选择 MinerU / PaddleOCR 完成文字提取、文档解析与 Word 导出。" />
      <div className="toolbox-mode-switch">
        <button type="button" disabled={busy} className={toolboxMode === 'pdf' ? 'active' : ''} onClick={() => switchMode('pdf')}><Scissors size={18} /><div><strong>PDF 编辑与整理</strong><small>合并、拆分、裁切、旋转、提取、删除与页面整理</small></div></button>
        <button type="button" disabled={busy} className={toolboxMode === 'recognition' ? 'active' : ''} onClick={() => switchMode('recognition')}><ScanText size={18} /><div><strong>图片识别与文字提取</strong><small>PNG / JPG / PDF → OCR 文字、Markdown 或 Word</small></div></button>
      </div>
      {toolboxMode === 'recognition' ? <ImageRecognizer /> : <>
      <div className="tool-op-grid">
        {OPS.map((item) => <button type="button" disabled={busy} key={item.id} className={`tool-op ${operation === item.id ? 'active' : ''}`} onClick={() => resetForOperation(item.id)}><span>{item.icon}</span><div><strong>{item.name}</strong><small>{item.desc}</small></div></button>)}
      </div>

      <div className="pdf-tool-layout pdf-tool-layout--visual">
        <div className="pdf-tool-main">
          <section className="panel pdf-step">
            <div className="pdf-step__title"><span>01</span><div><h2>{operation === 'merge' ? '添加并排列 PDF 文件' : '选择 PDF 文件'}</h2><p>{operation === 'merge' ? '最多添加 20 个文件，拖动卡片或上下箭头即可调整合并顺序。' : '选择后会生成真实页面缩略图与高清预览，画布操作不会把文件发送给第三方。'}</p></div></div>
            <div
              className={`dropzone dropzone--pdf ${dragging ? 'dragging' : ''} ${busy ? 'disabled' : ''}`}
              aria-disabled={busy}
              onClick={() => { if (!busy) inputRef.current?.click(); }}
              onDragOver={(e) => { e.preventDefault(); if (!busy) setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDropFiles}
            >
              <input ref={inputRef} type="file" accept=".pdf,application/pdf" multiple={operation === 'merge'} hidden disabled={busy} onChange={(e) => { void addFiles(Array.from(e.target.files || [])); e.target.value = ''; }} />
              <span className="dropzone__icon"><UploadCloud size={26} /></span><strong>{files.length && operation === 'merge' ? '继续添加 PDF，或把文件拖到这里' : '拖拽 PDF 到这里，或点击选择文件'}</strong><p>{operation === 'merge' ? '支持一次选择多个 PDF，单个文件不超过服务器上限' : '选择后将进入可视化交互工作台；加密 PDF 请先解除密码'}</p>
            </div>

            {operation === 'merge' && files.length > 0 && (
              <div className="merge-queue">
                {files.map((item, index) => (
                  <div
                    key={item.uid}
                    className={`merge-file-card ${fileDrag === index ? 'dragging' : ''} ${fileDrop === index ? 'drop-target' : ''}`}
                    draggable={!busy}
                    onDragStart={(event) => { if (busy) { event.preventDefault(); return; } fileDragRef.current = index; setFileDrag(index); event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', String(index)); }}
                    onDragEnd={() => { setFileDrag(null); setFileDrop(null); fileDragRef.current = null; }}
                    onDragOver={(event) => { if (busy) return; event.preventDefault(); event.dataTransfer.dropEffect = 'move'; if (fileDrop !== index) setFileDrop(index); }}
                    onDragLeave={() => { if (fileDrop === index) setFileDrop(null); }}
                    onDrop={(event) => { event.preventDefault(); dropFileAt(index); }}
                  >
                    <span className="merge-file-card__handle"><GripVertical size={16} /></span>
                    <span className="merge-file-card__order">{index + 1}</span>
                    <div className="merge-file-card__thumb">{item.inspection ? <PdfPageImage info={item.inspection} pageIndex={0} /> : item.error ? <span className="thumb-error">!</span> : <LoaderCircle className="spin" size={19} />}</div>
                    <div className="merge-file-card__info"><strong>{item.file.name}</strong><small>{formatBytes(item.file.size)}{item.inspection ? ` · ${item.inspection.pageCount} 页` : item.error ? '' : ' · 正在生成预览…'}</small>{item.error && <em>{item.error}</em>}</div>
                    <div className="order-buttons">
                      <button type="button" disabled={busy || index === 0} onClick={() => moveFile(index, -1)} aria-label="上移" title="上移"><ArrowUp size={15} /></button>
                      <button type="button" disabled={busy || index === files.length - 1} onClick={() => moveFile(index, 1)} aria-label="下移" title="下移"><ArrowDown size={15} /></button>
                    </div>
                    <button type="button" className="icon-button" disabled={busy} onClick={() => removeFile(item.uid)} aria-label="移除文件" title="移除文件"><X size={17} /></button>
                  </div>
                ))}
              </div>
            )}

            {operation !== 'merge' && files.length > 0 && (
              <div className="pdf-file-list">
                {files.map((item) => (
                  <div className="pdf-file-row" key={item.uid}>
                    <div className="pdf-file-row__icon">{item.inspection ? <PdfPageImage info={item.inspection} pageIndex={0} /> : <FileText size={21} />}</div>
                    <div className="pdf-file-row__info"><strong>{item.file.name}</strong><small>{formatBytes(item.file.size)}{item.inspection ? ` · ${item.inspection.pageCount} 页 · ${item.inspection.pages[0].widthMm}×${item.inspection.pages[0].heightMm} mm` : item.error ? '' : ' · 正在读取页面并生成缩略图…'}</small>{item.error && <em>{item.error}</em>}</div>
                    {!item.inspection && !item.error && <LoaderCircle className="spin" size={18} />}
                    <button type="button" className="icon-button" disabled={busy} onClick={() => removeFile(item.uid)} aria-label="移除文件" title="移除文件"><X size={17} /></button>
                  </div>
                ))}
              </div>
            )}
          </section>

          {operation !== 'merge' && firstInspection && (
            <section className="panel pdf-step visual-step">
              <div className="pdf-step__title"><span>02</span><div><h2>{currentOp.designerTitle}</h2><p>{currentOp.designerDesc}</p></div></div>
              {renderDesigner()}
            </section>
          )}
          {error && <div className="form-error form-error--box">{error}</div>}
        </div>

        <aside className="pdf-tool-aside">
          <div className="summary-card pdf-visual-summary">
            <div className="eyebrow">LIVE WORKSPACE</div>
            <h3>{currentOp.name}</h3>
            <p className="pdf-tool-aside__desc">{currentOp.desc}</p>
            <dl>
              <div><dt>已选文件</dt><dd>{files.length} 个</dd></div>
              <div><dt>输入页数</dt><dd>{totalPages || '—'}</dd></div>
              <div><dt>处理位置</dt><dd>本站本地引擎</dd></div>
              <div><dt>当前方案</dt><dd>{operation === 'merge' ? (files.length >= 2 ? `按队列合并 ${files.length} 个文件` : '至少添加两个文件') : toolConfig.summary || '等待可视化设置'}</dd></div>
            </dl>
            {operation !== 'split' && <label className="field summary-output-field"><span>输出文件名</span><input value={outputName} disabled={busy} onChange={(e) => setOutputName(e.target.value)} placeholder={currentOp.output} /></label>}
            {operation === 'split' && <div className="summary-auto-name">拆分文件会按分段自动命名，并额外生成 ZIP 打包下载。</div>}
            <div className="summary-divider" />
            <div className={`summary-ready ${canSubmit ? '' : 'summary-ready--pending'}`}><span><ArrowRight size={16} /></span><div><strong>{canSubmit ? '方案已就绪' : '等待完成设置'}</strong><span>{operation === 'merge' ? '可拖动文件卡片调整合并顺序。' : toolConfig.valid ? '页面中的交互结果会直接转换为处理参数。' : '请先在可视化工作台完成选择或拖动。'}</span></div></div>
            <button type="button" className="button button--primary button--wide button--lg" disabled={!canSubmit} onClick={submit}>{busy ? <><span className="button-spinner" />正在生成 PDF…</> : <>开始{currentOp.name} <ArrowRight size={18} /></>}</button>
          </div>
          <div className="visual-safety-note"><strong>本地处理</strong><span>预览由服务器 pdfium 渲染，PDF 操作由本地 pypdf 完成；文件不会发送给 MinerU 或 PaddleOCR。</span></div>
        </aside>
      </div>
      </>}
    </div>
  );
}
