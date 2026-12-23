import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, CircleAlert, Clock3, ExternalLink, Gauge, LoaderCircle, RefreshCw } from 'lucide-react';
import { adminApi } from '../api';
import type { ProviderQuotaItem, QuotaSnapshot } from '../types';
import { ProviderMark, formatDate } from './ui';

const STATUS_LABEL: Record<string, string> = {
  ok: '官方接口已连通',
  unsupported: '官方 API 未开放查询',
  unconfigured: '尚未配置凭证',
  error: '额度查询失败',
};

export default function ProviderQuotaPanel() {
  const [snapshot, setSnapshot] = useState<QuotaSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (force = false) => {
    if (force) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      setSnapshot(await adminApi.quotas(force));
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取额度信息');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { void load(false); }, [load]);

  return (
    <section className="panel quota-panel">
      <div className="panel-title quota-panel__head">
        <div><span className="eyebrow">PROVIDER QUOTAS</span><h2><Gauge size={19} /> 每日额度与用量</h2></div>
        <div className="quota-panel__actions">
          {snapshot && <span className="panel-meta">更新于 {formatDate(snapshot.checkedAt)}</span>}
          <button className="button button--subtle button--small" onClick={() => void load(true)} disabled={refreshing || loading}>
            <RefreshCw size={14} className={refreshing ? 'spin' : ''} />{refreshing ? '查询中…' : '刷新额度'}
          </button>
        </div>
      </div>
      {loading ? (
        <div className="quota-loading"><LoaderCircle size={20} className="spin" /> 正在向供应商查询最新额度…</div>
      ) : error ? (
        <div className="form-error form-error--box quota-error">{error}<button className="button button--subtle button--small" onClick={() => void load(true)}>重试</button></div>
      ) : snapshot ? (
        <div className="quota-grid">
          {snapshot.items.map((item) => <QuotaCard key={item.provider} item={item} />)}
        </div>
      ) : null}
      <div className="quota-footnote">MinerU 的 1,000 页/日是最高优先级解析额度，并非每日只能处理 1,000 页；超出后仍可继续，但优先级降低。用量通过官方 <code>/api/v4/extract/status</code> 实时读取。PaddleOCR 当前仅显示本站任务统计，不推测或伪造官方余额。</div>
    </section>
  );
}

function QuotaCard({ item }: { item: ProviderQuotaItem }) {
  const official = item.official;
  const total = official?.dailyTotal || 0;
  const used = official?.dailyUsed || 0;
  const percent = total > 0 ? Math.min(100, Math.round(used * 100 / total)) : 0;
  const remaining = official?.dailyRemaining || 0;
  const versions = Object.entries(official?.versions || {});
  const low = total > 0 && remaining <= Math.max(20, Math.round(total * 0.1));
  return (
    <article className={`quota-card quota-card--${item.status} ${low ? 'quota-card--low' : ''}`}>
      <div className="quota-card__head">
        <div className="quota-card__identity"><ProviderMark provider={item.provider} /><div><strong>{item.name}</strong><span>{STATUS_LABEL[item.status] || item.status}</span></div></div>
        <span className="quota-status-pill">{item.status === 'ok' ? <CheckCircle2 size={13} /> : item.status === 'error' ? <CircleAlert size={13} /> : <Clock3 size={13} />}{item.cached ? '缓存结果' : item.status === 'ok' ? '实时' : STATUS_LABEL[item.status]}</span>
      </div>

      {official ? (
        <>
          <div className="quota-meter">
            <div className="quota-meter__top"><span>今日最高优先级解析额度</span><strong>{used.toLocaleString()} <small>/ {total.toLocaleString()} 页</small></strong></div>
            <div className="quota-track"><i style={{ width: `${percent}%` }} /></div>
            <div className="quota-meter__bottom"><span>已使用 {percent}%</span><span className={remaining === 0 ? 'danger' : ''}>高优先级剩余 {remaining.toLocaleString()} 页</span></div>
          </div>
          <div className="quota-metrics">
            <div><small>今日文件数</small><strong>{(official.dailyFileUsed || 0).toLocaleString()} / {(official.dailyFileLimit || 0).toLocaleString()}</strong></div>
            <div><small>累计解析页数</small><strong>{official.totalUsed.toLocaleString()}</strong></div>
            <div><small>当前权益</small><strong>{official.isPro ? 'Pro 优先额度' : '基础优先级'}</strong></div>
          </div>
          {official.overQuota && <div className="quota-alert">今日已超出最高优先级额度 {official.overQuotaPages.toLocaleString()} 页。MinerU 仍可继续解析，但新任务会按官方策略进入普通队列。</div>}
          {versions.length > 0 && <div className="quota-version">{versions.map(([key, value]) => <span key={key}><b>{key}</b>{value}</span>)}</div>}
        </>
      ) : (
        <div className={`quota-message ${item.status === 'error' ? 'quota-message--error' : ''}`}>
          <CircleAlert size={17} /><span>{item.message}</span>
          {item.externalUrl && <a href={item.externalUrl} target="_blank" rel="noreferrer">打开 AI Studio <ExternalLink size={12} /></a>}
        </div>
      )}

      <div className="quota-local">
        <div><span>本站今日</span><strong>{item.local.todayJobs.toLocaleString()} <small>任务</small> · {item.local.todayPages.toLocaleString()} <small>页</small></strong></div>
        <div><span>站内累计</span><strong>{item.local.totalJobs.toLocaleString()} <small>任务</small> · {item.local.totalPages.toLocaleString()} <small>页</small></strong></div>
      </div>
    </article>
  );
}