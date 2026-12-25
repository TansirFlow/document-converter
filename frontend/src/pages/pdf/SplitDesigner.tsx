import { useEffect, useMemo, useState } from 'react';
import { Scissors, Sparkles, X } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { PdfPageImage, type DesignerConfig } from './shared';

const SEGMENT_COLORS = ['#d65f43', '#2c7da0', '#b57a2a', '#277b57', '#8a5fb3', '#b85072', '#477a8c'];

export default function SplitDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const total = info.pageCount;
  const [cuts, setCuts] = useState<number[]>([]);
  const [interval, setInterval] = useState(2);
  const toggleCut = (position: number) => setCuts((prev) => prev.includes(position) ? prev.filter((x) => x !== position) : [...prev, position].sort((a, b) => a - b));
  const applyEvery = (n: number) => {
    const value = Math.max(1, Math.min(total, Math.round(n || 1)));
    setInterval(value);
    const next: number[] = [];
    for (let cut = value; cut < total; cut += value) next.push(cut);
    setCuts(next);
  };

  const segments = useMemo(() => {
    const sorted = Array.from(new Set(cuts)).filter((c) => c > 0 && c < total).sort((a, b) => a - b);
    const result: { start: number; end: number }[] = [];
    let start = 1;
    for (const cut of sorted) { result.push({ start, end: cut }); start = cut + 1; }
    result.push({ start, end: total });
    return result;
  }, [cuts, total]);
  const segmentByPage = useMemo(() => {
    const map = new Map<number, number>();
    segments.forEach((segment, index) => { for (let p = segment.start; p <= segment.end; p++) map.set(p, index); });
    return map;
  }, [segments]);

  useEffect(() => {
    const ranges = segments.map((segment) => segment.start === segment.end ? String(segment.start) : `${segment.start}-${segment.end}`).join('\n');
    onConfig({ options: { mode: 'ranges', ranges }, valid: segments.length >= 2, summary: `${segments.length} 个输出 PDF` });
  }, [segments]);

  const visiblePages = info.pages.slice(0, 240);
  return (
    <div className="pdf-visual-designer split-designer">
      <div className="visual-toolbar">
        <div className="visual-toolbar__group"><span className="visual-toolbar__label"><Sparkles size={15} /> 快速分隔</span><button onClick={() => applyEvery(interval)}>每 <input type="number" min={1} max={total} value={interval} onChange={(e) => setInterval(Number(e.target.value))} onClick={(e) => e.stopPropagation()} /> 页一份</button><button onClick={() => applyEvery(1)}>逐页拆分</button><button onClick={() => applyEvery(2)}>每 2 页</button><button onClick={() => applyEvery(5)}>每 5 页</button><button onClick={() => setCuts([])}><X size={14} /> 清除分隔</button></div>
        <div className="segment-result"><strong>{segments.length}</strong><span>个输出文件</span></div>
      </div>
      <div className="split-segment-chips">{segments.map((segment, index) => <span key={`${segment.start}-${segment.end}`} style={{ '--segment-color': SEGMENT_COLORS[index % SEGMENT_COLORS.length] } as React.CSSProperties}>分段 {index + 1}<b>{segment.start === segment.end ? `第 ${segment.start} 页` : `${segment.start}–${segment.end} 页`}</b></span>)}</div>
      {total <= 1 ? (
        <div className="notice notice--warning">当前 PDF 仅有 1 页，无法继续拆分；请上传至少 2 页的文档。</div>
      ) : (
        <p className="visual-hint"><Scissors size={15} /> 点击任意两页之间的“在此处分隔”按钮即可像使用剪刀一样插入或取消分隔线。</p>
      )}
      <div className="split-grid">
        {visiblePages.map((page, index) => {
          const segmentIndex = segmentByPage.get(page.index) || 0;
          const color = SEGMENT_COLORS[segmentIndex % SEGMENT_COLORS.length];
          const cutActive = cuts.includes(page.index);
          return (
            <div className="split-unit" key={page.index}>
              <div className="split-page-card" style={{ '--segment-color': color } as React.CSSProperties}>
                <div className="page-thumb-frame"><PdfPageImage info={info} pageIndex={index} /></div>
                <div className="split-page-card__meta"><span>第 {page.index} 页</span><em>分段 {segmentIndex + 1}</em></div>
              </div>
              {page.index < total && index < visiblePages.length - 1 && (
                <button className={`split-cut ${cutActive ? 'active' : ''}`} onClick={() => toggleCut(page.index)} title="点击插入或取消分隔">
                  <i /><Scissors size={15} /><span>{cutActive ? `已在此分隔（${page.index}/${page.index + 1}）` : '在此处分隔'}</span><i />
                </button>
              )}
            </div>
          );
        })}
      </div>
      {total > visiblePages.length && <div className="visual-limit-note">为保证交互流畅，仅展示前 {visiblePages.length} 页。上方“快速分隔”仍会按规则作用于全部 {total} 页。</div>}
    </div>
  );
}
