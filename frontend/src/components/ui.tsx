import type { ReactNode } from 'react';
import { CheckCircle2, CircleDashed, Clock3, LoaderCircle, XCircle } from 'lucide-react';
import type { Job } from '../types';

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`brand ${compact ? 'brand--compact' : ''}`}>
      <span className="brand__mark" aria-hidden="true">
        <span className="brand__sheet" />
      </span>
      {!compact && (
        <span className="brand__type">
          <strong>页流</strong>
          <small>DOCFLOW</small>
        </span>
      )}
    </div>
  );
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: string; description?: string; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="page-head__actions">{actions}</div>}
    </div>
  );
}

export function Spinner({ label = '加载中' }: { label?: string }) {
  return <div className="spinner-wrap"><LoaderCircle className="spin" size={22} /><span>{label}</span></div>;
}

export function PageLoading({ label = '正在加载' }: { label?: string }) {
  return <div className="page-loading"><Spinner label={label} /></div>;
}

export function EmptyState({ icon, title, description, action }: { icon?: ReactNode; title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <div className="empty-state__icon">{icon || <CircleDashed size={28} />}</div>
      <h3>{title}</h3>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}

export function ProviderMark({ provider, size = 'md' }: { provider: string; size?: 'sm' | 'md' }) {
  const known = ['mineru', 'paddle', 'local'].includes(provider) ? provider : 'local';
  return (
    <span className={`provider-mark provider-mark--${known} provider-mark--${size}`} aria-hidden="true">
      {known === 'mineru' ? <img src="/brands/mineru.svg" alt="" draggable={false} /> : known === 'paddle' ? <img src="/brands/paddleocr.png" alt="" draggable={false} /> : 'PDF'}
    </span>
  );
}

export function ProviderName({ provider }: { provider: string }) {
  return (
    <span className="provider-name"><ProviderMark provider={provider} size="sm" />{provider === 'mineru' ? 'MinerU' : provider === 'paddle' ? 'PaddleOCR' : '文档工具箱'}</span>
  );
}

const STATUS_LABEL: Record<string, string> = {
  queued: '排队中', submitting: '提交中', processing: '识别中', succeeded: '已完成', failed: '失败', cancelled: '已取消',
};
const STATUS_CLASS: Record<string, string> = {
  queued: 'waiting', submitting: 'waiting', processing: 'running', succeeded: 'success', failed: 'danger', cancelled: 'muted',
};

export function statusLabel(status: string): string {
  return STATUS_LABEL[status] || status;
}

export async function copyText(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fall back to execCommand below
    }
  }
  if (typeof document === 'undefined' || !document.body) return false;
  const textarea = document.createElement('textarea');
  try {
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '0';
    textarea.style.left = '0';
    textarea.style.width = '1px';
    textarea.style.height = '1px';
    textarea.style.padding = '0';
    textarea.style.border = '0';
    textarea.style.opacity = '0';
    textarea.style.pointerEvents = 'none';
    document.body.appendChild(textarea);
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    return Boolean(document.execCommand('copy'));
  } catch {
    return false;
  } finally {
    if (textarea.parentNode) textarea.parentNode.removeChild(textarea);
  }
}

export function StatusBadge({ status }: { status: Job['status'] | string }) {
  const Icon = status === 'succeeded' ? CheckCircle2 : status === 'failed' ? XCircle : status === 'processing' || status === 'submitting' ? LoaderCircle : status === 'cancelled' ? XCircle : Clock3;
  return <span className={`status-badge status-badge--${STATUS_CLASS[status] || 'muted'}`}><Icon size={13} className={status === 'processing' || status === 'submitting' ? 'spin' : ''} />{statusLabel(status)}</span>;
}

export function formatBytes(bytes = 0) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
  return `${value >= 10 || i === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[i]}`;
}

export function formatDuration(ms?: number | null) {
  if (!ms) return '—';
  if (ms < 1000) return `${ms} ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(sec < 10 ? 1 : 0)} 秒`;
  const mins = Math.floor(sec / 60);
  const rest = Math.round(sec % 60);
  return `${mins} 分 ${rest} 秒`;
}

export function formatDate(value?: string | null, withTime = true) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString('zh-CN', withTime ? { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false } : { year: 'numeric', month: '2-digit', day: '2-digit' });
}

export function featureLabel(provider: string, feature: string) {
  const labels: Record<string, string> = {
    precise: '精准解析', agent: 'Agent 轻量解析', document_parsing: '文档解析', ocr: '文字识别 OCR',
    merge: '合并 PDF', split: '拆分 PDF', crop: '裁切 PDF', rotate: '旋转页面', extract: '提取页面', delete_pages: '删除页面', organize: '页面整理',
  };
  return labels[feature] || feature;
}
