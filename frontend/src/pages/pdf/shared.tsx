import { useState } from 'react';
import type { PdfInspectResult } from '../../types';

export interface DesignerConfig {
  options: Record<string, unknown>;
  valid: boolean;
  summary: string;
}

export function pdfPageUrl(info: PdfInspectResult, pageIndex: number, size: 'thumb' | 'large' = 'thumb') {
  return `/api/pdf/previews/${info.previewId}/pages/${pageIndex}?size=${size}`;
}

export function PdfPageImage({ info, pageIndex, size = 'thumb', alt, className = '' }: { info: PdfInspectResult; pageIndex: number; size?: 'thumb' | 'large'; alt?: string; className?: string }) {
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <span className={`pdf-page-image ${className}`}>
      {!loaded && !failed && <i className="pdf-page-image__loading" />}
      {failed ? <span className="pdf-page-image__failed">预览失败</span> : (
        <img src={pdfPageUrl(info, pageIndex, size)} alt={alt || `第 ${pageIndex + 1} 页`} loading="lazy" draggable={false} onLoad={() => setLoaded(true)} onError={() => setFailed(true)} />
      )}
    </span>
  );
}

export function compressPageSet(values: number[]): string {
  const pages = Array.from(new Set(values)).sort((a, b) => a - b);
  if (!pages.length) return '';
  const parts: string[] = [];
  let start = pages[0];
  let previous = pages[0];
  for (let index = 1; index <= pages.length; index++) {
    const current = pages[index];
    if (current === previous + 1) { previous = current; continue; }
    parts.push(start === previous ? String(start) : `${start}-${previous}`);
    start = current;
    previous = current;
  }
  return parts.join(',');
}

export function segmentPageExpression(pages: number[]): string {
  return pages.join(',');
}
