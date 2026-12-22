import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Combine, Crop, FileMinus, FileOutput, FileText,
  LayoutGrid, LoaderCircle, Plus, RotateCcw, RotateCw, Scissors, Trash2, UploadCloud, X,
} from 'lucide-react';
import { pdfApi } from '../api';
import { PageHeader, formatBytes } from '../components/ui';
import type { PdfInspectResult } from '../types';

type OpId = 'merge' | 'split' | 'crop' | 'rotate' | 'extract' | 'delete_pages' | 'organize';
interface UploadItem { uid: string; file: File; inspection?: PdfInspectResult; error?: string }
interface OrganizeItem { uid: string; page?: number; blank?: boolean; rotation: number; widthMm: number; heightMm: number }

const OPS: { id: OpId; name: string; desc: string; icon: JSX.Element; output: string }[] = [
  { id: 'merge', name: '合并 PDF', desc: '多个文件按顺序合成一个 PDF', icon: <Combine size={21} />, output: 'merged.pdf' },
  { id: 'split', name: '拆分 PDF', desc: '按范围、固定页数或逐页拆分', icon: <Scissors size={21} />, output: 'split.pdf' },
  { id: 'crop', name: '裁切页面', desc: '按四边毫米边距裁切版面', icon: <Crop size={21} />, output: 'cropped.pdf' },
  { id: 'rotate', name: '旋转页面', desc: '将全部或指定页面旋转 90° 等', icon: <RotateCw size={21} />, output: 'rotated.pdf' },
  { id: 'extract', name: '提取页面', desc: '按自定义顺序抽取需要的页面', icon: <FileOutput size={21} />, output: 'extracted-pages.pdf' },
  { id: 'delete_pages', name: '删除页面', desc: '移除指定页面并生成新 PDF', icon: <FileMinus size={21} />, output: 'pages-removed.pdf' },
  { id: 'organize', name: '页面整理', desc: '重排、旋转、删除或插入空白页', icon: <LayoutGrid size={21} />, output: 'organized.pdf' },
];
const uid = () => Math.random().toString(36).slice(2, 10);

export default function ToolsPage() {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [operation, setOperation] = useState<OpId>('merge');
  const [files, setFiles] = useState<UploadItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [outputName, setOutputName] = useState('merged.pdf');
  const [splitMode, setSplitMode] = useState<'every_n' | 'ranges' | 'each'>('every_n');
  const [pagesPerFile, setPagesPerFile] = useState(5);
  const [ranges, setRanges] = useState('');
  const [marginTop, setMarginTop] = useState(0);
  const [marginRight, setMarginRight] = useState(0);
  const [marginBottom, setMarginBottom] = useState(0);
  const [marginLeft, setMarginLeft] = useState(0);
  const [pages, setPages] = useState('');
  const [angle, setAngle] = useState(90);
  const [organizeItems, setOrganizeItems] = useState<OrganizeItem[]>([]);

  const currentOp = OPS.find((item) => item.id === operation)!;
  const inspecting = files.some((item) => !item.inspection && !item.error);
  const firstInspection = files[0]?.inspection;
  const firstPage = firstInspection?.pages[0];

  useEffect(() => {
    const inspection = files[0]?.inspection;
    if (operation === 'organize' && inspection) {
      setOrganizeItems(inspection.pages.map((p) => ({ uid: uid(), page: p.index, rotation: 0, widthMm: p.widthMm, heightMm: p.heightMm })));
    }
  }, [operation, files[0]?.uid, files[0]?.inspection?.pageCount]);

  const resetForOperation = (next: OpId) => {
    setOperation(next); setFiles([]); setError(''); setDragging(false);
    const preset = OPS.find((item) => item.id === next)!;
    setOutputName(preset.output); setSplitMode('every_n'); setPagesPerFile(5); setRanges(''); setPages(''); setAngle(90);
    setMarginTop(0); setMarginRight(0); setMarginBottom(0); setMarginLeft(0); setOrganizeItems([]);
  };

  const addFiles = async (incoming: File[]) => {
    if (!incoming.length) return;
    setError('');
    const limited = operation === 'merge' ? incoming.slice(0, Math.max(0, 20 - files.length)) : incoming.slice(0, 1);
    if (!limited.length) { setError('一次最多合并 20 个 PDF 文件'); return; }
    const base = operation === 'merge' ? files : [];
    const newItems: UploadItem[] = limited.map((file) => ({ uid: uid(), file }));
    setFiles([...base, ...newItems]);
    await Promise.all(newItems.map(async (item) => {
      try {
        const inspection = await pdfApi.inspect(item.file);
        setFiles((prev) => prev.map((x) => x.uid === item.uid ? { ...x, inspection } : x));
      } catch (err) {
        const message = err instanceof Error ? err.message : '无法读取 PDF';
        setFiles((prev) => prev.map((x) => x.uid === item.uid ? { ...x, error: message } : x));
      }
    }));
  };
  const onDrop = (event: DragEvent<HTMLDivElement>) => { event.preventDefault(); setDragging(false); void addFiles(Array.from(event.dataTransfer.files || [])); };
  const removeFile = (id: string) => setFiles((prev) => prev.filter((item) => item.uid !== id));
  const moveFile = (index: number, direction: -1 | 1) => setFiles((prev) => {
    const target = index + direction; if (target < 0 || target >= prev.length) return prev;
    const copy = [...prev]; [copy[index], copy[target]] = [copy[target], copy[index]]; return copy;
  });

  const moveOrg = (index: number, direction: -1 | 1) => setOrganizeItems((prev) => {
    const target = index + direction; if (target < 0 || target >= prev.length) return prev;
    const copy = [...prev]; [copy[index], copy[target]] = [copy[target], copy[index]]; return copy;
  });
  const updateOrg = (id: string, patch: Partial<OrganizeItem>) => setOrganizeItems((prev) => prev.map((item) => item.uid === id ? { ...item, ...patch } : item));
  const rotateAll = () => setOrganizeItems((prev) => prev.map((item) => ({ ...item, rotation: (item.rotation + 90) % 360 })));
  const addBlank = () => setOrganizeItems((prev) => [...prev, { uid: uid(), blank: true, rotation: 0, widthMm: 210, heightMm: 297 }]);
  const resetOrganize = () => {
    const inspection = files[0]?.inspection;
    if (inspection) setOrganizeItems(inspection.pages.map((p) => ({ uid: uid(), page: p.index, rotation: 0, widthMm: p.widthMm, heightMm: p.heightMm })));
  };

  const canSubmit = useMemo(() => {
    if (busy || inspecting || files.length === 0 || files.some((item) => !item.inspection || item.error)) return false;
    if (operation === 'merge' && files.length < 2) return false;
    if (operation === 'organize' && organizeItems.length === 0) return false;
    if (['extract', 'delete_pages'].includes(operation) && !pages.trim()) return false;
    if (operation === 'split' && splitMode === 'ranges' && !ranges.trim()) return false;
    return true;
  }, [busy, inspecting, files, operation, organizeItems.length, pages, splitMode, ranges]);

  const submit = async () => {
    setError('');
    if (!canSubmit) { setError('请先完成文档上传和必要参数设置'); return; }
    const options: Record<string, unknown> = {};
    if (operation === 'merge') options.outputName = outputName;
    if (operation === 'split') Object.assign(options, { mode: splitMode, pagesPerFile, ranges });
    if (operation === 'crop') Object.assign(options, { top: marginTop, right: marginRight, bottom: marginBottom, left: marginLeft, pages, outputName });
    if (operation === 'rotate') Object.assign(options, { angle, pages, outputName });
    if (operation === 'extract' || operation === 'delete_pages') Object.assign(options, { pages, outputName });
    if (operation === 'organize') options.items = organizeItems.map((item) => item.blank ? { blank: true, width: item.widthMm * 72 / 25.4, height: item.heightMm * 72 / 25.4, rotation: item.rotation } : { page: item.page, rotation: item.rotation });
    if (operation !== 'split') options.outputName = outputName || currentOp.output;
    setBusy(true);
    try {
      const res = await pdfApi.createJob(operation, options, files.map((item) => item.file));
      navigate(`/app/jobs/${res.job.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PDF 处理失败');
    } finally { setBusy(false); }
  };

  const cropPreview = () => {
    if (!firstPage) return null;
    const w = Math.max(firstPage.widthMm, 1), h = Math.max(firstPage.heightMm, 1);
    const left = Math.min(42, marginLeft / w * 100), right = Math.min(42, marginRight / w * 100);
    const top = Math.min(42, marginTop / h * 100), bottom = Math.min(42, marginBottom / h * 100);
    return { aspectRatio: `${w} / ${h}`, left: `${left}%`, right: `${right}%`, top: `${top}%`, bottom: `${bottom}%`, remainWidth: Math.max(0, w - marginLeft - marginRight).toFixed(1), remainHeight: Math.max(0, h - marginTop - marginBottom).toFixed(1) };
  };
  const preview = cropPreview();

  return (
    <div className="page-stack pdf-tools-page">
      <PageHeader eyebrow="PDF TOOLBOX" title="PDF 工具箱" description="合并、拆分、裁切与页面整理全部在服务器本地完成，文件与结果仍归入你的任务记录。" />
      <div className="tool-op-grid">
        {OPS.map((item) => <button key={item.id} className={`tool-op ${operation === item.id ? 'active' : ''}`} onClick={() => resetForOperation(item.id)}><span>{item.icon}</span><div><strong>{item.name}</strong><small>{item.desc}</small></div></button>)}
      </div>

      <div className="pdf-tool-layout">
        <main className="pdf-tool-main">
          <section className="panel pdf-step">
            <div className="pdf-step__title"><span>01</span><div><h2>{operation === 'merge' ? '选择并排序 PDF 文件' : '选择 PDF 文件'}</h2><p>{operation === 'merge' ? '可一次添加最多 20 个 PDF，并通过上下按钮调整合并顺序。' : '一次处理一个 PDF，选择后会自动读取页数与页面尺寸。'}</p></div></div>
            <div className={`dropzone dropzone--pdf ${dragging ? 'dragging' : ''}`} onClick={() => inputRef.current?.click()} onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
              <input ref={inputRef} type="file" accept=".pdf,application/pdf" multiple={operation === 'merge'} hidden onChange={(e) => { void addFiles(Array.from(e.target.files || [])); e.target.value = ''; }} />
              <span className="dropzone__icon"><UploadCloud size={26} /></span><strong>拖拽 PDF 到这里，或点击选择文件</strong><p>{operation === 'merge' ? '可一次选择多个文件，单个文件不超过服务器上限' : '支持标准 PDF；加密 PDF 请先解除密码'}</p>
            </div>
            {files.length > 0 && <div className="pdf-file-list">{files.map((item, index) => <div className="pdf-file-row" key={item.uid}><div className="pdf-file-row__icon"><FileText size={21} /></div><div className="pdf-file-row__info"><strong>{item.file.name}</strong><small>{formatBytes(item.file.size)}{item.inspection ? ` · ${item.inspection.pageCount} 页` : item.error ? '' : ' · 正在读取页面信息…'}</small>{item.error && <em>{item.error}</em>}</div>{operation === 'merge' && <div className="order-buttons"><button disabled={index === 0} onClick={() => moveFile(index, -1)}><ArrowUp size={15} /></button><button disabled={index === files.length - 1} onClick={() => moveFile(index, 1)}><ArrowDown size={15} /></button><span>{index + 1}</span></div>}{!item.inspection && !item.error && <LoaderCircle className="spin" size={18} />}<button className="icon-button" onClick={() => removeFile(item.uid)}><X size={17} /></button></div>)}</div>}
          </section>

          {files[0]?.inspection && operation !== 'organize' && files[0].inspection.pages.length > 0 && (
            <section className="panel pdf-step">
              <div className="pdf-step__title"><span>02</span><div><h2>文档概览</h2><p>第 1 页尺寸 {files[0].inspection.pages[0].widthMm} × {files[0].inspection.pages[0].heightMm} mm，共 {files[0].inspection.pageCount} 页。</p></div></div>
              <div className="pdf-page-strip">{files[0].inspection.pages.slice(0, 24).map((p) => <div className="mini-page" key={p.index}><div className="mini-page__sheet" style={{ aspectRatio: `${p.widthMm} / ${p.heightMm}` }}><span>{p.index}</span></div><small>{p.widthMm}×{p.heightMm} mm</small></div>)}{files[0].inspection.pageCount > 24 && <div className="mini-page mini-page--more">+{files[0].inspection.pageCount - 24}<small>更多页</small></div>}</div>
            </section>
          )}

          {operation === 'organize' && files[0]?.inspection && (
            <section className="panel pdf-step">
              <div className="pdf-step__title"><span>02</span><div><h2>逐页整理</h2><p>调整顺序、单独旋转或删除页面，也可以插入空白页。</p></div></div>
              <div className="organizer-toolbar"><button onClick={rotateAll}><RotateCw size={15} /> 全部旋转 +90°</button><button onClick={() => setOrganizeItems((prev) => [...prev].reverse())}><ArrowUp size={15} /> 反转顺序</button><button onClick={addBlank}><Plus size={15} /> 插入空白页</button><button onClick={resetOrganize}><RotateCcw size={15} /> 重置</button><span>输出 {organizeItems.length} 页</span></div>
              <div className="organizer-grid">{organizeItems.map((item, index) => { const swapped = item.rotation % 180 !== 0; const ratio = item.blank ? (swapped ? '297 / 210' : '210 / 297') : (swapped ? `${item.heightMm} / ${item.widthMm}` : `${item.widthMm} / ${item.heightMm}`); return <div className="org-card" key={item.uid}><div className="org-card__preview"><div className="org-sheet" style={{ aspectRatio: ratio, transform: item.rotation ? `rotate(${item.rotation}deg)` : undefined }}><span>{item.blank ? '空白' : item.page}</span></div></div><div className="org-card__meta"><strong>{item.blank ? '空白页' : `原第 ${item.page} 页`}</strong><small>旋转 {item.rotation}°</small></div><div className="org-card__actions"><button disabled={index === 0} onClick={() => moveOrg(index, -1)}><ArrowLeft size={14} /></button><button onClick={() => updateOrg(item.uid, { rotation: (item.rotation + 90) % 360 })}><RotateCw size={14} /></button><button onClick={() => setOrganizeItems((prev) => prev.filter((x) => x.uid !== item.uid))}><Trash2 size={14} /></button><button disabled={index === organizeItems.length - 1} onClick={() => moveOrg(index, 1)}><ArrowRight size={14} /></button></div></div>; })}</div>
            </section>
          )}

          {operation === 'split' && <section className="panel pdf-step"><div className="pdf-step__title"><span>02</span><div><h2>拆分方式</h2><p>选择拆分策略，结果会分别输出为独立 PDF。</p></div></div><div className="split-mode-grid"><button className={splitMode === 'every_n' ? 'active' : ''} onClick={() => setSplitMode('every_n')}><strong>每 N 页一份</strong><small>均匀分段，如每 5 页</small></button><button className={splitMode === 'ranges' ? 'active' : ''} onClick={() => setSplitMode('ranges')}><strong>自定义分段</strong><small>每行定义一个输出文件</small></button><button className={splitMode === 'each' ? 'active' : ''} onClick={() => setSplitMode('each')}><strong>逐页拆分</strong><small>每页输出一个 PDF</small></button></div>{splitMode === 'every_n' && <label className="field narrow-field"><span>每份页数</span><input type="number" min={1} max={5000} value={pagesPerFile} onChange={(e) => setPagesPerFile(Number(e.target.value))} /></label>}{splitMode === 'ranges' && <label className="field"><span>分段规则（每行一个输出文件）</span><textarea rows={5} value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder={'1-3\n4-8\n9-12'} /><small>第一行 1-3 会生成包含第 1–3 页的文件，第二行生成包含第 4–8 页的文件。</small></label>}</section>}

          {operation === 'crop' && <section className="panel pdf-step"><div className="pdf-step__title"><span>02</span><div><h2>裁切边距</h2><p>单位为毫米（mm）。可以只裁切部分页面，留空页码范围表示全部页面。</p></div></div><div className="crop-layout"><div className="crop-form"><div className="margin-grid"><label><span>上边距</span><input type="number" min={0} max={200} step={0.5} value={marginTop} onChange={(e) => setMarginTop(Number(e.target.value))} /></label><label><span>右边距</span><input type="number" min={0} max={200} step={0.5} value={marginRight} onChange={(e) => setMarginRight(Number(e.target.value))} /></label><label><span>下边距</span><input type="number" min={0} max={200} step={0.5} value={marginBottom} onChange={(e) => setMarginBottom(Number(e.target.value))} /></label><label><span>左边距</span><input type="number" min={0} max={200} step={0.5} value={marginLeft} onChange={(e) => setMarginLeft(Number(e.target.value))} /></label></div><div className="preset-row"><span>常用预设：</span><button onClick={() => { setMarginTop(5); setMarginRight(5); setMarginBottom(5); setMarginLeft(5); }}>四周 5 mm</button><button onClick={() => { setMarginTop(0); setMarginRight(10); setMarginBottom(0); setMarginLeft(10); }}>左右 10 mm</button><button onClick={() => { setMarginTop(8); setMarginRight(8); setMarginBottom(8); setMarginLeft(8); }}>对称 8 mm</button></div><label className="field"><span>作用页码（留空 = 全部）</span><input value={pages} onChange={(e) => setPages(e.target.value)} placeholder="例如 1-5,8" /></label></div>{preview && <div className="crop-visual"><div className="crop-page" style={{ aspectRatio: preview.aspectRatio }}><span className="crop-page__paper">页面 1</span><span className="crop-frame" style={{ top: preview.top, right: preview.right, bottom: preview.bottom, left: preview.left }}><em>保留 {preview.remainWidth} × {preview.remainHeight} mm</em></span></div><small>裁切后预计尺寸（第 1 页）</small></div>}</div></section>}

          {operation === 'rotate' && <section className="panel pdf-step"><div className="pdf-step__title"><span>02</span><div><h2>旋转设置</h2><p>顺时针旋转页面；页码留空表示旋转全部页面。</p></div></div><div className="angle-options">{[90, 180, 270].map((value) => <button key={value} className={angle === value ? 'active' : ''} onClick={() => setAngle(value)}><RotateCw size={19} style={{ transform: `rotate(${value === 180 ? 90 : value === 270 ? 180 : 0}deg)` }} /><strong>{value}° 顺时针</strong></button>)}</div><label className="field"><span>作用页码（留空 = 全部）</span><input value={pages} onChange={(e) => setPages(e.target.value)} placeholder="例如 1,3-5" /></label></section>}

          {(operation === 'extract' || operation === 'delete_pages') && <section className="panel pdf-step"><div className="pdf-step__title"><span>02</span><div><h2>{operation === 'extract' ? '提取规则' : '删除规则'}</h2><p>{operation === 'extract' ? '按你填写的顺序提取页面，支持单页、范围、倒序范围、奇偶页。' : '选择需要移除的页面，其余页面保持原始顺序。'}</p></div></div><label className="field"><span>{operation === 'extract' ? '要提取的页码' : '要删除的页码'}</span><input value={pages} onChange={(e) => setPages(e.target.value)} placeholder="例如 1-3,5,8-10" /><small>支持 1-3、5、8-10、3-1、odd、even；多个条件用逗号分隔。</small></label></section>}

          {files.length > 0 && operation !== 'split' && <section className="panel pdf-step compact-step"><div className="inline-output-name"><label className="field"><span>输出文件名</span><input value={outputName} onChange={(e) => setOutputName(e.target.value)} placeholder={currentOp.output} /></label></div></section>}
          {error && <div className="form-error form-error--box">{error}</div>}
        </main>

        <aside className="pdf-tool-aside"><div className="summary-card"><div className="eyebrow">PDF OPERATION</div><h3>{currentOp.name}</h3><p className="pdf-tool-aside__desc">{currentOp.desc}</p><dl><div><dt>已选文件</dt><dd>{files.length} 个</dd></div><div><dt>输入页数</dt><dd>{files.reduce((sum, item) => sum + (item.inspection?.pageCount || 0), 0) || '—'}</dd></div><div><dt>处理位置</dt><dd>本站服务器本地</dd></div><div><dt>输出形式</dt><dd>{operation === 'split' ? '多个 PDF + ZIP' : operation === 'organize' ? `${organizeItems.length} 页 PDF` : '单个 PDF'}</dd></div></dl><div className="summary-divider" /><div className="summary-ready"><span><ArrowRight size={16} /></span><div><strong>文件不会发送给第三方</strong><span>PDF 操作由服务器内的 pypdf 引擎完成。</span></div></div><button className="button button--primary button--wide button--lg" disabled={!canSubmit} onClick={submit}>{busy ? <><span className="button-spinner" />正在处理…</> : <>开始{currentOp.name} <ArrowRight size={18} /></>}</button></div></aside>
      </div>
    </div>
  );
}
