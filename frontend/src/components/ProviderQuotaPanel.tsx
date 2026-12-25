import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, CircleAlert, Clock3, ExternalLink, Gauge, LoaderCircle, RefreshCw } from 'lucide-react';
import { adminApi } from '../api';
import type { ProviderQuotaItem, QuotaSnapshot } from '../types';
import { ProviderMark, formatDate } from './ui';

const STATUS_LABEL: Record<string, string> = {
  ok: '官方接口已连通',
  manual: '管理员手动配置',
  unsupported: '官方 API 未开放查询',
  unconfigured: '尚未配置凭证',
  error: '额度查询失败',
};

export default function ProviderQuotaPanel({ refreshSignal = 0 }: { refreshSignal?: number }) {
  const [snapshot, setSnapshot] = useState<QuotaSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const reqIdRef = useRef(0);

  const load = useCallback(async (force = false) => {
    const reqId = ++reqIdRef.current;
    if (force) setRefreshing(true); else setLoading(true);
    setError('');
    try {
      const next = await adminApi.quotas(force);
      if (reqId !== reqIdRef.current) return;
      setSnapshot(next);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setError(err instanceof Error ? err.message : '无法读取额度信息');
    } finally {
      if (reqId === reqIdRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => { void load(false); }, [load]);
  useEffect(() => { if (refreshSignal > 0) void load(true); }, [refreshSignal, load]);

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
      {loading && !snapshot ? (
        <div className="quota-loading"><LoaderCircle size={20} className="spin" /> 正在向供应商查询最新额度…</div>
      ) : (
        <>
          {error && (
            <div className="form-error form-error--box quota-error">
              <span>{snapshot ? `刷新额度失败（当前展示上次结果）：${error}` : error}</span>
              <button type="button" className="button button--subtle button--small" onClick={() => void load(true)} disabled={refreshing}>重试</button>
            </div>
          )}
          {snapshot && (
            <div className="quota-grid">
              {snapshot.items.map((item) => <QuotaCard key={item.provider} item={item} />)}
            </div>
          )}
        </>
      )}
      <div className="quota-footnote">MinerU 的 1,000 页/日是最高优先级解析额度，并非每日只能处理 1,000 页；超出后仍可继续，但优先级降低，用量通过官方 <code>/api/v4/extract/status</code> 读取。PaddleOCR 使用管理员手动配置的每日额度，估算仅统计本站已完成任务，不包含官网或其他工具消耗。</div>
    </section>
  );
}

function QuotaCard({ item }: { item: ProviderQuotaItem }) {
  const official = item.official;
  const manual = item.manual;
  const manualMode = !official && Boolean(manual);
  const total = official?.dailyTotal || manual?.dailyTotal || 0;
  const used = official ? official.dailyUsed : manual ? manual.siteTodayUsed : 0;
  const remaining = official ? official.dailyRemaining : manual ? manual.siteTodayRemaining : 0;
  const percent = manual ? Math.min(100, Math.round(manual.siteUsagePercent)) : total > 0 ? Math.min(100, Math.round(used * 100 / total)) : 0;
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
      ) : manualMode && manual ? (
        <>
          <div className="quota-meter">
            <div className="quota-meter__top"><span>本站今日用量 / 手动每日额度</span><strong>{used.toLocaleString()} <small>/ {total.toLocaleString()} 页</small></strong></div>
            <div className="quota-track"><i style={{ width: `${percent}%` }} /></div>
            <div className="quota-meter__bottom"><span>按站内任务估算已用 {percent}%</span><span className={remaining === 0 ? 'danger' : ''}>估算剩余 {remaining.toLocaleString()} 页</span></div>
          </div>
          <div className="quota-metrics">
            <div><small>管理员配置额度</small><strong>{total.toLocaleString()} 页/日</strong></div>
            <div><small>本站今日已完成</small><strong>{used.toLocaleString()} 页</strong></div>
            <div><small>统计范围</small><strong>仅本站任务</strong></div>
          </div>
          <div className="quota-alert">官方接口不提供实时用量；估算剩余只扣除本站今日已完成页数，不包含官网在线解析、其他工具或其他服务器消耗。</div>
          {item.externalUrl && <div className="quota-external"><a href={item.externalUrl} target="_blank" rel="noreferrer">在 AI Studio 查看官方用量 <ExternalLink size={12} /></a></div>}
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