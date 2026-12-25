import { useEffect, useRef, useState } from 'react';
import { notifyUnauthorized } from '../../api';
import type { PdfInspectResult } from '../../types';

export interface DesignerConfig {
  options: Record<string, unknown>;
  valid: boolean;
  summary: string;
}

const PREVIEW_CONCURRENCY = 4;
const PREVIEW_RETRIES = 2;

interface PreviewWaiter {
  grant: () => void;
  cancel: () => void;
}

const previewQueue: PreviewWaiter[] = [];
let activePreviewLoads = 0;

function abortError() {
  return new DOMException('Aborted', 'AbortError');
}

function releasePreviewSlot() {
  activePreviewLoads = Math.max(0, activePreviewLoads - 1);
  while (activePreviewLoads < PREVIEW_CONCURRENCY && previewQueue.length > 0) {
    previewQueue.shift()?.grant();
  }
}

function acquirePreviewSlot(signal: AbortSignal): Promise<() => void> {
  return new Promise((resolve, reject) => {
    let settled = false;
    const grant = () => {
      if (settled) return;
      if (signal.aborted) {
        settled = true;
        reject(abortError());
        return;
      }
      settled = true;
      activePreviewLoads += 1;
      signal.removeEventListener('abort', cancel);
      let released = false;
      resolve(() => {
        if (released) return;
        released = true;
        releasePreviewSlot();
      });
    };
    const cancel = () => {
      if (settled) return;
      settled = true;
      const index = previewQueue.indexOf(waiter);
      if (index >= 0) previewQueue.splice(index, 1);
      signal.removeEventListener('abort', cancel);
      reject(abortError());
    };
    const waiter: PreviewWaiter = { grant, cancel };
    if (signal.aborted) {
      cancel();
      return;
    }
    if (activePreviewLoads < PREVIEW_CONCURRENCY) {
      grant();
    } else {
      previewQueue.push(waiter);
      signal.addEventListener('abort', cancel, { once: true });
    }
  });
}

function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(abortError());
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

function isRetryableStatus(status: number) {
  return ![400, 401, 403, 404, 413].includes(status);
}

async function fetchPreviewBlob(url: string, signal: AbortSignal, forceReload = false): Promise<string> {
  const release = await acquirePreviewSlot(signal);
  try {
    let lastError: unknown = new Error('preview request failed');
    for (let attempt = 0; attempt <= PREVIEW_RETRIES; attempt += 1) {
      if (signal.aborted) throw abortError();
      const bypassCache = forceReload || attempt > 0;
      const requestUrl = !bypassCache
        ? url
        : `${url}${url.includes('?') ? '&' : '?'}retry=${attempt}-${Date.now()}`;
      try {
        const response = await fetch(requestUrl, {
          signal,
          credentials: 'same-origin',
          cache: bypassCache ? 'no-store' : 'force-cache',
        });
        if (response.status === 401) {
          notifyUnauthorized();
        }
        if (!response.ok) {
          lastError = new Error(String(response.status));
          if (!isRetryableStatus(response.status) || attempt === PREVIEW_RETRIES) throw lastError;
        } else {
          const blob = await response.blob();
          if (!blob.type.startsWith('image/') || blob.size < 50) throw new Error('invalid preview response');
          return URL.createObjectURL(blob);
        }
      } catch (error) {
        if (signal.aborted) throw abortError();
        lastError = error;
        if (error instanceof Error && /^(400|401|403|404|413)$/.test(error.message)) throw error;
        if (attempt === PREVIEW_RETRIES) throw lastError;
      }
      await pause(320 * (attempt + 1), signal);
    }
    throw lastError;
  } finally {
    release();
  }
}

export function pdfPageUrl(info: PdfInspectResult, pageIndex: number, size: 'thumb' | 'large' = 'thumb') {
  return `/api/pdf/previews/${info.previewId}/pages/${pageIndex}?size=${size}`;
}

export function PdfPageImage({ info, pageIndex, size = 'thumb', alt, className = '' }: { info: PdfInspectResult; pageIndex: number; size?: 'thumb' | 'large'; alt?: string; className?: string }) {
  const containerRef = useRef<HTMLSpanElement>(null);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<'idle' | 'loading' | 'loaded' | 'error'>('idle');
  const [source, setSource] = useState('');
  const [errorLabel, setErrorLabel] = useState('\u9884\u89c8\u5931\u8d25');

  useEffect(() => {
    setStatus('idle');
    setSource('');
    setErrorLabel('\u9884\u89c8\u5931\u8d25');
    const element = containerRef.current;
    if (!element) return;
    const controller = new AbortController();
    let objectUrl = '';
    let started = false;
    const start = () => {
      if (started) return;
      started = true;
      setStatus('loading');
      fetchPreviewBlob(pdfPageUrl(info, pageIndex, size), controller.signal, attempt > 0)
        .then((url) => {
          if (controller.signal.aborted) {
            URL.revokeObjectURL(url);
            return;
          }
          objectUrl = url;
          setSource(url);
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError')) return;
          if (error instanceof Error && error.message === '401') {
            setErrorLabel('请重新登录');
          } else if (error instanceof Error && error.message === '403') {
            setErrorLabel('无权访问预览');
          } else {
            setErrorLabel('预览失败');
          }
          setStatus('error');
        });
    };
    if (typeof IntersectionObserver === 'undefined') {
      start();
    } else {
      const observer = new IntersectionObserver((entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect();
          start();
        }
      }, { rootMargin: '360px 0px', threshold: 0.01 });
      observer.observe(element);
      return () => {
        controller.abort();
        observer.disconnect();
        if (objectUrl) URL.revokeObjectURL(objectUrl);
      };
    }
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [info.previewId, pageIndex, size, attempt]);

  const retry = (event: { preventDefault: () => void; stopPropagation: () => void }) => {
    event.preventDefault();
    event.stopPropagation();
    setAttempt((value) => value + 1);
  };

  return (
    <span ref={containerRef} className={`pdf-page-image pdf-page-image--${status} ${className}`}>
      {!source && status !== 'error' && <i className="pdf-page-image__loading" />}
      {source && status !== 'error' && (
        <img
          src={source}
          alt={alt || `\u7b2c ${pageIndex + 1} \u9875`}
          draggable={false}
          decoding="async"
          onLoad={() => setStatus('loaded')}
          onError={() => { setErrorLabel('\u9884\u89c8\u5931\u8d25'); setStatus('error'); }}
        />
      )}
      {status === 'error' && (
        <span className="pdf-page-image__failed">
          <span>{errorLabel}</span>
          <span
            className="pdf-page-image__retry"
            role="button"
            tabIndex={0}
            onClick={retry}
            onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') retry(event); }}
          >{'\u91cd\u8bd5'}</span>
        </span>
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
