import { useEffect, useMemo, useState } from 'react';
import { FileMinus, RotateCcw, Trash2, X } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { compressPageSet, PdfPageImage, type DesignerConfig } from './shared';

export default function DeleteDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const total = info.pageCount;
  const [selected, setSelected] = useState<number[]>([]);
  useEffect(() => setSelected([]), [info.previewId]);
  const selectedSet = useMemo(() => new Set(selected), [selected]);
  const valid = selected.length > 0 && selected.length < total;
  useEffect(() => {
    onConfig({ options: { pages: compressPageSet(selected) }, valid, summary: selected.length === total ? '不能删除全部页面' : selected.length ? `删除 ${selected.length} 页，保留 ${total - selected.length} 页` : '请点击要删除的页面缩略图' });
  }, [selected, valid, total, onConfig]);
  const toggle = (page: number) => {
    if (total <= 1) return;
    setSelected((prev) => prev.includes(page) ? prev.filter((p) => p !== page) : [...prev, page].sort((a, b) => a - b));
  };
  const visiblePages = info.pages.slice(0, 240);
  return (
    <div className="pdf-visual-designer delete-designer">
      <div className="visual-toolbar">
        <div className="visual-toolbar__group">
          <span className="visual-toolbar__label"><FileMinus size={15} /> 批量选择删除</span>
          <button type="button" disabled={total <= 1} onClick={() => setSelected(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 1))}>选择奇数页</button>
          <button type="button" disabled={total <= 1} onClick={() => setSelected(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 0))}>选择偶数页</button>
          <button type="button" disabled={total <= 1} onClick={() => setSelected([])}><RotateCcw size={14} /> 清空选择</button>
        </div>
        <div className="segment-result segment-result--danger"><strong>{total - selected.length}</strong><span>页将被保留</span></div>
      </div>
      <div className="selection-status selection-status--danger"><span>已标记 <strong>{selected.length}</strong> 页待删除</span><em>红色叉号的页面会被移除，其余页面保持原始顺序。点击已标记页面可取消删除。</em></div>
      {total <= 1 && <div className="notice notice--warning">当前 PDF 仅有 1 页，至少需要保留 1 页，因此无法执行删除页面操作。</div>}
      <div className="page-select-grid">
        {visiblePages.map((page, index) => { const active = selectedSet.has(page.index); return (
          <button type="button" key={page.index} disabled={total <= 1} className={`page-select-card delete-card ${active ? 'marked' : ''}`} onClick={() => toggle(page.index)}>
            <span className="page-delete-overlay">{active ? <><X size={25} /><strong>将删除</strong></> : <Trash2 size={15} />}</span>
            <span className="page-select-visual"><PdfPageImage info={info} pageIndex={index} /></span>
            <span className="page-select-meta"><strong>第 {page.index} 页</strong><small>{active ? '点击恢复保留' : '保留在输出中'}</small></span>
          </button>
        ); })}
      </div>
      {total > visiblePages.length && <div className="visual-limit-note">为保证交互流畅，仅展示前 {visiblePages.length} 页。批量按钮作用于全部 {total} 页。</div>}
    </div>
  );
}
