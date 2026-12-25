import { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, CheckSquare, FileOutput, ListOrdered, RotateCcw, X } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { PdfPageImage, type DesignerConfig } from './shared';

const VISIBLE_CHIPS = 80;

export default function ExtractDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const total = info.pageCount;
  const [order, setOrder] = useState<number[]>([]);
  useEffect(() => setOrder([]), [info.previewId]);
  useEffect(() => {
    onConfig({ options: { pages: order.join(',') }, valid: order.length > 0, summary: order.length ? `按选择顺序提取 ${order.length} 页` : '请点击页面缩略图选择要提取的页面' });
  }, [order, onConfig]);
  const toggle = (page: number) => setOrder((prev) => prev.includes(page) ? prev.filter((p) => p !== page) : [...prev, page]);
  const move = (index: number, direction: -1 | 1) => setOrder((prev) => {
    const target = index + direction; if (target < 0 || target >= prev.length) return prev;
    const copy = [...prev]; [copy[index], copy[target]] = [copy[target], copy[index]]; return copy;
  });
  const visiblePages = info.pages.slice(0, 240);
  const visibleOrder = order.slice(0, VISIBLE_CHIPS);
  return (
    <div className="pdf-visual-designer extract-designer">
      <div className="visual-toolbar">
        <div className="visual-toolbar__group"><span className="visual-toolbar__label"><CheckSquare size={15} /> 批量选择</span><button type="button" onClick={() => setOrder(Array.from({ length: total }, (_, i) => i + 1))}>全部页面</button><button type="button" onClick={() => setOrder(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 1))}>奇数页</button><button type="button" onClick={() => setOrder(Array.from({ length: total }, (_, i) => i + 1).filter((p) => p % 2 === 0))}>偶数页</button><button type="button" onClick={() => setOrder((prev) => [...prev].reverse())}><ListOrdered size={14} /> 反转顺序</button><button type="button" onClick={() => setOrder([])}><RotateCcw size={14} /> 清空</button></div>
        <div className="segment-result"><strong>{order.length}</strong><span>页将被提取</span></div>
      </div>
      <div className="extract-tray">
        <div className="extract-tray__title"><FileOutput size={16} /><strong>输出顺序</strong><span>点击页面加入，再次点击移除；可在下方调整先后顺序。</span></div>
        {order.length === 0 ? (
          <div className="extract-empty">尚未选择页面。点击下方任意页面缩略图，它会按点击顺序出现在这里。</div>
        ) : (
          <div className="extract-sequence">
            {visibleOrder.map((pageNumber, index) => (
              <div className="extract-chip" key={pageNumber}>
                <div className="extract-chip__thumb"><PdfPageImage info={info} pageIndex={pageNumber - 1} /></div>
                <strong>第 {index + 1} 个<small>原第 {pageNumber} 页</small></strong>
                <div>
                  <button type="button" disabled={index === 0} onClick={() => move(index, -1)}><ArrowLeft size={13} /></button>
                  <button type="button" onClick={() => setOrder((prev) => prev.filter((_, i) => i !== index))}><X size={13} /></button>
                  <button type="button" disabled={index === order.length - 1} onClick={() => move(index, 1)}><ArrowRight size={13} /></button>
                </div>
              </div>
            ))}
            {order.length > visibleOrder.length && (
              <div className="extract-chip extract-chip--overflow">
                <strong>另有 {order.length - visibleOrder.length} 页已加入队列</strong>
              </div>
            )}
          </div>
        )}
      </div>
      <div className="page-select-grid extract-grid">
        {visiblePages.map((page, index) => { const selectedIndex = order.indexOf(page.index); const selected = selectedIndex >= 0; return (
          <button type="button" key={page.index} className={`page-select-card extract-card ${selected ? 'selected' : ''}`} onClick={() => toggle(page.index)}>
            <span className="page-order-badge">{selected ? selectedIndex + 1 : <span>+</span>}</span>
            <span className="page-select-visual"><PdfPageImage info={info} pageIndex={index} /></span>
            <span className="page-select-meta"><strong>第 {page.index} 页</strong><small>{selected ? `输出第 ${selectedIndex + 1} 位` : '点击加入提取'}</small></span>
          </button>
        ); })}
      </div>
      {total > visiblePages.length && <div className="visual-limit-note">为保证交互流畅，仅展示前 {visiblePages.length} 页；“全部页面 / 奇数页 / 偶数页”按钮会作用于全部 {total} 页。</div>}
    </div>
  );
}
