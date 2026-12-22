import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { ChevronLeft, ChevronRight, Crop, Move, RotateCcw } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { PdfPageImage, type DesignerConfig } from './shared';

interface Margins { top: number; right: number; bottom: number; left: number }
interface DragState { mode: string; startX: number; startY: number; initial: Margins; pageW: number; pageH: number; rect: DOMRect }
const ZERO: Margins = { top: 0, right: 0, bottom: 0, left: 0 };
const MIN_CROP_MM = 18;

export default function CropDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const [margins, setMargins] = useState<Margins>(ZERO);
  const [currentPage, setCurrentPage] = useState(1);
  const [scope, setScope] = useState<'all' | 'current' | 'custom'>('all');
  const [customPages, setCustomPages] = useState('');
  const stageRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<DragState | null>(null);
  const page = info.pages[Math.min(info.pages.length - 1, Math.max(0, currentPage - 1))];
  const pageCount = info.pageCount;
  const visiblePages = info.pages.slice(0, 160);
  useEffect(() => { setMargins(ZERO); setCurrentPage(1); setScope('all'); setCustomPages(''); }, [info.previewId]);

  const valid = useMemo(() => {
    if (!Object.values(margins).some((value) => value > 0)) return false;
    if (scope === 'custom' && !customPages.trim()) return false;
    if (scope === 'all') {
      const minW = Math.min(...info.pages.map((p) => p.widthMm));
      const minH = Math.min(...info.pages.map((p) => p.heightMm));
      if (margins.left + margins.right > minW - MIN_CROP_MM || margins.top + margins.bottom > minH - MIN_CROP_MM) return false;
    } else if (scope === 'current') {
      if (margins.left + margins.right > page.widthMm - MIN_CROP_MM || margins.top + margins.bottom > page.heightMm - MIN_CROP_MM) return false;
    }
    return true;
  }, [margins, scope, customPages, info.pages, page]);

  useEffect(() => {
    const pages = scope === 'all' ? '' : scope === 'current' ? String(currentPage) : customPages.trim();
    const scopeText = scope === 'all' ? `全部 ${pageCount} 页` : scope === 'current' ? `仅第 ${currentPage} 页` : `页码 ${customPages || '未填写'}`;
    onConfig({ options: { ...margins, pages, scope }, valid, summary: valid ? `${scopeText} · 上${margins.top} 右${margins.right} 下${margins.bottom} 左${margins.left} mm` : '请拖动裁切框或填写边距' });
  }, [margins, scope, currentPage, customPages, valid, pageCount]);

  const update = (key: keyof Margins, raw: number) => setMargins((prev) => ({ ...prev, [key]: Math.max(0, Math.min(200, Number.isFinite(raw) ? raw : 0)) }));
  const startDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    const handle = target.closest('[data-handle]')?.getAttribute('data-handle') || '';
    const mode = handle || (target.closest('.crop-selection') ? 'move' : '');
    if (!mode || !stageRef.current) return;
    event.preventDefault();
    stageRef.current.setPointerCapture(event.pointerId);
    dragRef.current = { mode, startX: event.clientX, startY: event.clientY, initial: { ...margins }, pageW: page.widthMm, pageH: page.heightMm, rect: stageRef.current.getBoundingClientRect() };
  };
  const moveDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const dx = (event.clientX - drag.startX) / Math.max(1, drag.rect.width) * drag.pageW;
    const dy = (event.clientY - drag.startY) / Math.max(1, drag.rect.height) * drag.pageH;
    const initial = drag.initial;
    const next = { ...initial };
    const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));
    if (drag.mode === 'move') {
      const moveX = clamp(dx, -initial.left, initial.right);
      const moveY = clamp(dy, -initial.top, initial.bottom);
      next.left = initial.left + moveX; next.right = initial.right - moveX;
      next.top = initial.top + moveY; next.bottom = initial.bottom - moveY;
    } else {
      if (drag.mode.includes('w')) next.left = clamp(initial.left + dx, 0, drag.pageW - initial.right - MIN_CROP_MM);
      if (drag.mode.includes('e')) next.right = clamp(initial.right - dx, 0, drag.pageW - initial.left - MIN_CROP_MM);
      if (drag.mode.includes('n')) next.top = clamp(initial.top + dy, 0, drag.pageH - initial.bottom - MIN_CROP_MM);
      if (drag.mode.includes('s')) next.bottom = clamp(initial.bottom - dy, 0, drag.pageH - initial.top - MIN_CROP_MM);
    }
    setMargins({ top: Math.round(next.top * 10) / 10, right: Math.round(next.right * 10) / 10, bottom: Math.round(next.bottom * 10) / 10, left: Math.round(next.left * 10) / 10 });
  };
  const endDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (stageRef.current?.hasPointerCapture(event.pointerId)) stageRef.current.releasePointerCapture(event.pointerId);
    dragRef.current = null;
  };
  const setPreset = (all: number | null, horizontal?: number) => {
    if (all !== null) setMargins({ top: all, right: all, bottom: all, left: all });
    else if (horizontal !== undefined) setMargins({ top: 0, right: horizontal, bottom: 0, left: horizontal });
  };
  const leftPct = Math.min(100, margins.left / page.widthMm * 100), rightPct = Math.min(100, margins.right / page.widthMm * 100);
  const topPct = Math.min(100, margins.top / page.heightMm * 100), bottomPct = Math.min(100, margins.bottom / page.heightMm * 100);
  const remainW = Math.max(0, page.widthMm - margins.left - margins.right), remainH = Math.max(0, page.heightMm - margins.top - margins.bottom);
  const stageMaxWidth = Math.max(280, Math.min(760, Math.round(630 * page.widthMm / Math.max(page.heightMm, 1))));

  return (
    <div className="pdf-visual-designer crop-designer">
      <div className="crop-workspace">
        <aside className="crop-thumb-rail">
          <div className="crop-thumb-rail__title">页面导航 <span>{currentPage} / {pageCount}</span></div>
          <div className="crop-thumb-list">{visiblePages.map((item, index) => <button key={item.index} className={currentPage === item.index ? 'active' : ''} onClick={() => setCurrentPage(item.index)}><PdfPageImage info={info} pageIndex={index} /><span>{item.index}</span></button>)}</div>
          {pageCount > visiblePages.length && <small>仅展示前 {visiblePages.length} 页缩略图</small>}
        </aside>

        <div className="crop-canvas-area">
          <div className="crop-canvas-top"><button onClick={() => setCurrentPage((p) => Math.max(1, p - 1))} disabled={currentPage <= 1}><ChevronLeft size={16} /> 上一页</button><span>第 {currentPage} 页 · {page.widthMm} × {page.heightMm} mm</span><button onClick={() => setCurrentPage((p) => Math.min(pageCount, p + 1))} disabled={currentPage >= pageCount}>下一页 <ChevronRight size={16} /></button></div>
          <div className="crop-stage-wrap">
            <div ref={stageRef} className="crop-stage" style={{ aspectRatio: `${page.widthMm} / ${page.heightMm}`, maxWidth: `${stageMaxWidth}px` }} onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}>
              <PdfPageImage info={info} pageIndex={currentPage - 1} size="large" className="crop-stage__image" />
              <div className="crop-shade crop-shade--top" style={{ height: `${topPct}%` }} />
              <div className="crop-shade crop-shade--bottom" style={{ height: `${bottomPct}%` }} />
              <div className="crop-shade crop-shade--left" style={{ top: `${topPct}%`, bottom: `${bottomPct}%`, width: `${leftPct}%` }} />
              <div className="crop-shade crop-shade--right" style={{ top: `${topPct}%`, bottom: `${bottomPct}%`, width: `${rightPct}%` }} />
              <div className="crop-selection" style={{ left: `${leftPct}%`, right: `${rightPct}%`, top: `${topPct}%`, bottom: `${bottomPct}%` }}>
                <span className="crop-selection__label"><Move size={12} /> {remainW.toFixed(1)} × {remainH.toFixed(1)} mm</span>
                {['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'].map((handle) => <i key={handle} data-handle={handle} className={`crop-handle crop-handle--${handle}`} />)}
                <span className="crop-grid-line crop-grid-line--v1" /><span className="crop-grid-line crop-grid-line--v2" /><span className="crop-grid-line crop-grid-line--h1" /><span className="crop-grid-line crop-grid-line--h2" />
              </div>
            </div>
          </div>
          <div className="crop-stage-tip"><Move size={14} /> 直接拖动裁切框内部可移动范围，拖动四边或四角手柄可调整裁切边界；右侧数值会实时同步。</div>
        </div>

        <aside className="crop-controls">
          <div className="crop-controls__head"><span><Crop size={16} /> 裁切边距</span><button onClick={() => setMargins(ZERO)}><RotateCcw size={14} /> 重置</button></div>
          <div className="margin-grid">
            {(['top', 'right', 'bottom', 'left'] as const).map((key) => <label key={key}><span>{{ top: '上', right: '右', bottom: '下', left: '左' }[key]}边距</span><div><input type="number" min={0} max={200} step={0.5} value={margins[key]} onChange={(e) => update(key, Number(e.target.value))} /><em>mm</em></div></label>)}
          </div>
          <div className="preset-row"><span>常用预设</span><button onClick={() => setPreset(5)}>四周 5 mm</button><button onClick={() => setPreset(null, 10)}>左右 10 mm</button><button onClick={() => setPreset(8)}>对称 8 mm</button></div>
          <div className="scope-block"><span>应用范围</span><div className="scope-toggle"><button className={scope === 'all' ? 'active' : ''} onClick={() => setScope('all')}>全部 {pageCount} 页</button><button className={scope === 'current' ? 'active' : ''} onClick={() => setScope('current')}>当前页</button><button className={scope === 'custom' ? 'active' : ''} onClick={() => setScope('custom')}>自定义</button></div>{scope === 'current' && <small>将仅裁切第 {currentPage} 页，拖动时当前页尺寸为 {page.widthMm} × {page.heightMm} mm。</small>}{scope === 'custom' && <input value={customPages} onChange={(e) => setCustomPages(e.target.value)} placeholder="例如 1-3,5,8" />}{scope === 'all' && <small>所有页面使用同一组毫米边距，切换页面可预览不同纸张上的裁切效果。</small>}</div>
        </aside>
      </div>
    </div>
  );
}
