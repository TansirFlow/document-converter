import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, ArrowRight, CheckCircle2, Clock3, Database, FileStack, RefreshCw, TriangleAlert, UsersRound } from 'lucide-react';
import { adminApi } from '../../api';
import ProviderQuotaPanel from '../../components/ProviderQuotaPanel';
import { EmptyState, PageLoading, ProviderMark, StatusBadge, featureLabel, formatBytes, formatDate, formatDuration } from '../../components/ui';
import type { AdminOverview } from '../../types';

const STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  submitting: '提交中',
  processing: '识别中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

export default function AdminOverviewPage() {
  const [data, setData] = useState<AdminOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(() => {
    setLoading(true);
    setError('');
    adminApi.overview()
      .then((res) => setData(res))
      .catch((err) => setError(err instanceof Error ? err.message : '无法读取站点总览数据'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { load(); }, [load]);

  if (loading) return <PageLoading label="正在汇总站点数据" />;
  if (error || !data) {
    return (
      <div className="panel">
        <EmptyState
          icon={<TriangleAlert size={27} />}
          title="无法加载站点总览"
          description={error || '站点统计数据暂时不可用，请稍后重试。'}
          action={<button type="button" className="button button--primary" onClick={load}><RefreshCw size={15} /> 重试</button>}
        />
      </div>
    );
  }

  const maxTimeline = Math.max(1, ...data.timeline.map((d) => d.total));
  const kpis = [
    { label: '注册用户', value: data.users.total, hint: `${data.users.active} 个可用 · 近 7 天 +${data.users.new7d}`, icon: <UsersRound size={20} />, tone: 'pine' },
    { label: '累计任务', value: data.jobs.totalJobs, hint: `今日 ${data.jobs.jobsToday} · 进行中 ${data.jobs.active}`, icon: <FileStack size={20} />, tone: 'blue' },
    { label: '任务成功率', value: `${data.jobs.successRate}%`, hint: `成功 ${data.jobs.succeeded} · 失败 ${data.jobs.failed}`, icon: <CheckCircle2 size={20} />, tone: 'green' },
    { label: '累计处理页数', value: data.pagesProcessed, hint: `平均耗时 ${formatDuration(data.averageDurationMs)}`, icon: <Clock3 size={20} />, tone: 'gold' },
  ];
  return (
    <div className="admin-page-stack">
      <div className="admin-kpis">{kpis.map((k) => <div className="admin-kpi panel" key={k.label}><span className={`stat-card__icon stat-card__icon--${k.tone}`}>{k.icon}</span><div><small>{k.label}</small><strong>{k.value}</strong><p>{k.hint}</p></div></div>)}</div>
      <ProviderQuotaPanel />
      <div className="admin-two-col">
        <section className="panel chart-panel">
          <div className="panel-title"><div><span className="eyebrow">LAST 14 DAYS</span><h2><Activity size={18} /> 任务趋势</h2></div><span className="panel-meta">每日提交量</span></div>
          <div className="bar-chart">
            <div className="bar-chart__grid"><i /><i /><i /><i /></div>
            {data.timeline.map((d) => (
              <div className="bar-column" key={d.date} title={`${d.date}：共 ${d.total} 个（成功 ${d.succeeded}，失败 ${d.failed}）`}>
                <div className="bar-stack">
                  <span className="bar-total" style={{ height: `${Math.max(3, d.total / maxTimeline * 100)}%` }}>
                    {d.failed > 0 && d.total > 0 && <i className="bar-failed" style={{ height: `${Math.round(d.failed / d.total * 100)}%` }} />}
                    <em>{d.total || ''}</em>
                  </span>
                </div>
                <small>{d.date.slice(5)}</small>
              </div>
            ))}
          </div>
        </section>
        <section className="panel">
          <div className="panel-title"><div><span className="eyebrow">PROVIDER MIX</span><h2>供应商分布</h2></div></div>
          <div className="provider-stats">{data.providerSummary.map((p) => <div className="provider-stat" key={p.provider}><div className="provider-stat__top"><ProviderMark provider={p.provider} /><div><strong>{p.name}</strong><span>{p.total} 个任务 · 成功率 {p.successRate}%</span></div><b>{p.total}</b></div><div className="mini-bar"><i style={{ width: `${data.jobs.totalJobs ? p.total / data.jobs.totalJobs * 100 : 0}%`, background: p.provider === 'mineru' ? 'var(--coral)' : p.provider === 'paddle' ? 'var(--blue)' : 'var(--gold)' }} /></div></div>)}</div>
          <div className="storage-line"><Database size={16} /><span>结果与上传文件占用</span><strong>{formatBytes(data.storageBytes)}</strong></div>
        </section>
      </div>
      <div className="admin-two-col admin-two-col--wide">
        <section className="panel panel--flush">
          <div className="panel-title panel-title--padded"><div><span className="eyebrow">RECENT JOBS</span><h2>最新任务</h2></div><Link to="/admin/jobs" className="text-link">查看全部 <ArrowRight size={14} /></Link></div>
          <div className="table-wrap"><table className="data-table"><thead><tr><th>用户 / 文档</th><th>引擎</th><th>状态</th><th>时间</th></tr></thead><tbody>{data.recentJobs.map((job) => <tr key={job.id}><td><Link className="table-primary" to={`/app/jobs/${job.id}`}>{job.originalFilename || '远程 URL 文档'}</Link><small>{job.user?.email}</small></td><td><span className="engine-cell"><ProviderMark provider={job.provider} size="sm" /><span><strong>{featureLabel(job.provider, job.feature)}</strong><small>{job.model}</small></span></span></td><td><StatusBadge status={job.status} /></td><td className="muted-cell">{formatDate(job.createdAt)}</td></tr>)}</tbody></table></div>
        </section>
        <section className="panel">
          <div className="panel-title"><div><span className="eyebrow">NEW USERS</span><h2>最近注册</h2></div></div>
          <div className="recent-users">{data.recentUsers.map((user) => <div className="recent-user" key={user.id}><span className="avatar">{user.name.slice(0, 1).toUpperCase()}</span><div><strong>{user.name}{user.isAdmin && <em>管理员</em>}</strong><small>{user.email}</small></div><span className="recent-user__jobs">{user.jobCount} 个任务</span></div>)}</div>
        </section>
      </div>
      {data.modelBreakdown.length > 0 && (
        <section className="panel">
          <div className="panel-title"><div><span className="eyebrow">MODEL USAGE</span><h2>模型调用明细</h2></div></div>
          <div className="model-usage-grid">
            {data.modelBreakdown.slice(0, 16).map((m) => (
              <div key={`${m.provider}:${m.feature}:${m.model}:${m.status}`}>
                <ProviderMark provider={m.provider} size="sm" />
                <div>
                  <strong>{m.model}</strong>
                  <small>{featureLabel(m.provider, m.feature)} · {STATUS_LABEL[m.status] || m.status}</small>
                </div>
                <b>{m.count}</b>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
