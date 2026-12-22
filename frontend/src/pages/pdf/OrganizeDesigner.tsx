import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, GripVertical, LayoutGrid, Plus, RotateCcw, RotateCw, Trash2 } from 'lucide-react';
import type { PdfInspectResult } from '../../types';
import { PdfPageImage, type DesignerConfig } from './shared';

interface OrgItem { uid: string; page?: number; blank?: boolean; rotation: number; widthMm: number; heightMm: number }
const uid = () => Math.random().toString(36).slice(2, 10);

export default function OrganizeDesigner({ info, onConfig }: { info: PdfInspectResult; onConfig: (config: DesignerConfig) => void }) {
  const makeInitial = () => info.pages.map((page) => ({ uid: uid(), page: page.index, rotation: 0, widthMm: page.widthMm, heightMm: page.heightMm }));
  const [items, setItems] = useState<OrgItem[]>(makeInitial);
  const [dragging, setDragging] = useState<number | null>(null);
  const [dropTarget, setDropTarget] = useState<number | null>(null);
  const dragIndexRef = useRef<number | null>(null);
  useEffect(() => { setItems(makeInitial()); setDragging(null); setDropTarget(null); }, [info.previewId]);

  useEffect(() => {
    const options = items.map((item) => item.blank
      ? { blank: true, width: item.widthMm * 72 / 25.4, height: item.heightMm * 72 / 25.4, rotation: item.rotation }
      : { page: item.page, rotation: item.rotation });
    const blankCount = items.filter((item) => item.blank).length;
    const removed = info.pageCount - items.filter((item) => !item.blank).length;
    onConfig({ options: { items: options }, valid: items.length > 0, summary: `输出 ${items.length} 页${blankCount ? ` · 空白页 ${blankCount}` : ''}${removed > 0 ? ` · 删除 ${removed} 页` : ''}` });
  }, [items, info.pageCount]);

  const move = (index: number, direction: -1 | 1) => setItems((prev) => {
    const target = index + direction; if (target < 0 || target >= prev.length) return prev;
    const copy = [...prev]; [copy[index], copy[target]] = [copy[target], copy[index]]; return copy;
  });
  const rotate = (index: number, delta = 90) => setItems((prev) => prev.map((item, i) => i === index ? { ...item, rotation: (item.rotation + delta) % 360 } : item));
  const rotateAll = () => setItems((prev) => prev.map((item) => ({ ...item, rotation: (item.rotation + 90) % 360 })));
  const remove = (index: number) => setItems((prev) => prev.filter((_, i) => i !== index));
  const addBlank = () => setItems((prev) => [...prev, { uid: uid(), blank: true, rotation: 0, widthMm: 210, heightMm: 297 }]);
  const reset = () => setItems(makeInitial());
  const onDrop = (targetIndex: number) => {
    const sourceIndex = dragIndexRef.current ?? dragging;
    setDropTarget(null); setDragging(null); dragIndexRef.current = null;
    if (sourceIndex === null || sourceIndex === targetIndex) return;
    setItems((prev) => {
      const copy = [...prev]; const [moved] = copy.splice(sourceIndex, 1); copy.splice(targetIndex, 0, moved); return copy;
    });
  };
  const summary = useMemo(() => ({ blank: items.filter((item) => item.blank).length, rotated: items.filter((item) => item.rotation !== 0).length }), [items]);
  return (
    <div className="pdf-visual-designer organize-designer">
      <div className="visual-toolbar">
        <div className="visual-toolbar__group"><span className="visual-toolbar__label"><LayoutGrid size={15} /> 整理操作</span><button onClick={rotateAll}><RotateCw size={14} /> 全部 +90°</button><button onClick={() => setItems((prev) => [...prev].reverse())}><ArrowUp size={14} /> 反转顺序</button><button onClick={addBlank}><Plus size={14} /> 插入空白页</button><button onClick={reset}><RotateCcw size={14} /> 重置</button></div>
        <div className="segment-result"><strong>{items.length}</strong><span>页输出</span></div>
      </div>
      <div className="selection-status"><span>可拖动卡片重新排序</span><em>空白页 {summary.blank} 个 · 已旋转 {summary.rotated} 页 · 点击卡片上的旋转、删除或左右箭头进行精细调整。</em></div>
      <div className="organizer-grid organizer-grid--visual">
        {items.map((item, index) => { const swapped = item.rotation % 180 !== 0; const ratio = item.blank ? (swapped ? '297 / 210' : '210 / 297') : (swapped ? `${item.heightMm} / ${item.widthMm}` : `${item.widthMm} / ${item.heightMm}`); return (
          <div
            className={`org-card org-card--visual ${dragging === index ? 'dragging' : ''} ${dropTarget === index ? 'drop-target' : ''}`}
            key={item.uid}
            draggable
            onDragStart={(event) => { dragIndexRef.current = index; setDragging(index); event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', String(index)); }}
            onDragEnd={() => { setDragging(null); setDropTarget(null); dragIndexRef.current = null; }}
            onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = 'move'; if (dropTarget !== index) setDropTarget(index); }}
            onDragLeave={() => { if (dropTarget === index) setDropTarget(null); }}
            onDrop={(event) => { event.preventDefault(); onDrop(index); }}
          >
            <div className="org-card__grip"><GripVertical size={14} /><span>输出第 {index + 1} 页</span></div>
            <div className="org-card__preview"><div className="org-sheet org-sheet--visual" style={{ aspectRatio: ratio }}>{item.blank ? <span className="org-blank-label">空白页</span> : <img src={`/api/pdf/previews/${info.previewId}/pages/${(item.page || 1) - 1}?size=thumb`} alt={`原第 ${item.page} 页`} loading="lazy" draggable={false} style={{ transform: `rotate(${item.rotation}deg) scale(${item.rotation % 180 === 0 ? 0.88 : 0.68})` }} />}{item.rotation > 0 && <em>{item.rotation}°</em>}</div></div>
            <div className="org-card__meta"><strong>{item.blank ? '插入的空白页' : `原第 ${item.page} 页`}</strong><small>{item.blank ? 'A4' : `${item.widthMm}×${item.heightMm} mm`}</small></div>
            <div className="org-card__actions"><button disabled={index === 0} onClick={() => move(index, -1)} title="前移"><ArrowLeft size={14} /></button><button onClick={() => rotate(index)} title="顺时针旋转 90°"><RotateCw size={14} /></button><button onClick={() => remove(index)} title="删除此页"><Trash2 size={14} /></button><button disabled={index === items.length - 1} onClick={() => move(index, 1)} title="后移"><ArrowRight size={14} /></button></div>
          </div>
        ); })}
      </div>
    </div>
  );
}
