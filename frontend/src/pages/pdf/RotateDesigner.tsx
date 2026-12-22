import { useEffect, useMemo, useState } from 'react';
import { Check, CheckSquare, RotateCcw, RotateCw } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { compressPageSet, PdfPageImage, type DesignerConfig } from './shared';

export default function RotateDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const total = info.pageCount;
  const [selected, setSelected] = useState<number[]>(() => Array.from({ length: total }, (_, i) => i + 1));
  const [angle, setAngle] = useState(90);
  useEffect(() => { setSelected(Array.from({ length: total }, (_, i) => i + 1)); setAngle(90); }, [info.previewId]);
  const selectedSet = useMemo(() => new Set(selected), [selected]);
  const toggle = (page: number) => setSelected((prev) => prev.includes(page) ? prev.filter((p) => p !== page) : [...prev, page].sort((a, b) => a - b));
  const selectOdd = () => setSelected(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 1));
  const selectEven = () => setSelected(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 0));
  const allSelected = selected.length === total;
  useEffect(() => {
    const pages = allSelected ? '' : compressPageSet(selected);
    onConfig({ options: { angle, pages }, valid: selected.length > 0, summary: selected.length > 0 ? `顺时针旋转 ${angle}° · ${selected.length} 页` : '请至少选择一页' });
  }, [selected, angle, allSelected]);
  const visiblePages = info.pages.slice(0, 240);
  return (
    <div className="pdf-visual-designer page-pick-designer">
      <div className="visual-toolbar">
        <div className="visual-toolbar__group"><span className="visual-toolbar__label"><RotateCw size={15} /> 旋转角度</span>{[90, 180, 270].map((value) => <button key={value} className={angle === value ? 'active' : ''} onClick={() => setAngle(value)}><RotateCw size={14} style={{ transform: `rotate(${value === 180 ? 90 : value === 270 ? 180 : 0}deg)` }} /> {value}° 顺时针</button>)}</div>
        <div className="visual-toolbar__group"><span className="visual-toolbar__label"><CheckSquare size={15} /> 选择页面</span><button onClick={() => setSelected(Array.from({ length: total }, (_, i) => i + 1))}>全部</button><button onClick={selectOdd}>奇数页</button><button onClick={selectEven}>偶数页</button><button onClick={() => setSelected([])}><RotateCcw size={14} /> 清空</button></div>
      </div>
      <div className="selection-status"><span>已选择 <strong>{selected.length}</strong> / {total} 页</span><em>点击页面卡片可单独加入或移出旋转范围，缩略图会实时预览旋转方向。</em></div>
      <div className="page-select-grid">
        {visiblePages.map((page, index) => { const active = selectedSet.has(page.index); const scale = active ? (angle % 180 === 0 ? 0.86 : 0.7) : 1; return (
          <button key={page.index} className={`page-select-card ${active ? 'selected' : ''}`} onClick={() => toggle(page.index)}>
            <span className="page-select-check">{active && <Check size={14} />}</span>
            <span className="page-select-visual"><span className="page-select-rotator" style={{ transform: `rotate(${active ? angle : 0}deg) scale(${scale})` }}><PdfPageImage info={info} pageIndex={index} /></span></span>
            <span className="page-select-meta"><strong>第 {page.index} 页</strong><small>{active ? `旋转 ${angle}°` : '不旋转'}</small></span>
          </button>
        ); })}
      </div>
      {total > visiblePages.length && <div className="visual-limit-note">为保证交互流畅，仅展示前 {visiblePages.length} 页。批量选择按钮仍会作用于全部 {total} 页。</div>}
    </div>
  );
}
