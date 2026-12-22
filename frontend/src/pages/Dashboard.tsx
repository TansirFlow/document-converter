import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Clock3, FileCheck2, Layers3, ScanText, Sparkles, UploadCloud } from 'lucide-react';
import { accountApi, catalogApi } from '../api';
import { useAuth } from '../auth';
import { EmptyState, PageLoading, ProviderMark, StatusBadge, featureLabel, formatDate } from '../components/ui';
import type { AccountOverview, ProviderDef } from '../types';

export default function DashboardPage() {
  const { user } = useAuth();
  const [data, setData] = useState<AccountOverview | null>(null);
  const [providers, setProviders] = useState<ProviderDef[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([accountApi.overview(), catalogApi.get()])
      .then(([overview, catalog]) => { setData(overview); setProviders(catalog.providers); })
      .finally(() => setLoading(false));
  }, []);

  if (loading || !data) return <PageLoading label="正在整理工作台" />;

  const { stats, recentJobs } = data;
  const cards = [
    { label: '累计任务', value: stats.totalJobs, hint: '所有识别记录', icon: <Layers3 size={20} />, tone: 'pine' },
    { label: '成功完成', value: stats.succeeded, hint: `成功率 ${stats.successRate}%`, icon: <FileCheck2 size={20} />, tone: 'gold' },
    { label: '正在处理', value: stats.active, hint: '实时刷新查看进度', icon: <Clock3 size={20} />, tone: 'blue' },
  ];

  return (
    <div className="page-stack">
      <section className="welcome-strip">
        <div>
          <div className="eyebrow"><Sparkles size={14} /> YOUR DOCUMENT DESK</div>
          <h1>{user?.name}，今天要处理哪份文档？</h1>
          <p>上传 PDF，选择熟悉的识别引擎，剩下的交给 MinerU 与 PaddleOCR。</p>
        </div>
        <Link to="/app/new" className="button button--primary button--lg"><UploadCloud size={18} /> 新建识别任务</Link>
      </section>

      <section className="stat-grid">
        {cards.map((card) => (
          <div className="stat-card" key={card.label}>
            <div className={`stat-card__icon stat-card__icon--${card.tone}`}>{card.icon}</div>
            <div><span>{card.label}</span><strong>{card.value}</strong><small>{card.hint}</small></div>
          </div>
        ))}
      </section>

      <section className="section-block">
        <div className="section-heading"><div><div className="eyebrow">QUICK START</div><h2>选择你的识别通道</h2></div><Link to="/app/new" className="text-link">查看全部参数 <ArrowRight size={15} /></Link></div>
        <div className="provider-grid">
          {providers.map((provider) => (
            <Link to={`/app/new?provider=${provider.id}`} className={`provider-card provider-card--${provider.id}`} key={provider.id}>
              <div className="provider-card__top">
                <ProviderMark provider={provider.id} />
                <div><div className="eyebrow">{provider.eyebrow}</div><h3>{provider.name}</h3></div>
                <span className="provider-card__arrow"><ArrowRight size={18} /></span>
              </div>
              <p>{provider.description}</p>
              <div className="provider-card__features">
                {provider.features.map((feature) => (
                  <span key={feature.id}><ScanText size={14} />{feature.name}</span>
                ))}
              </div>
              <div className="provider-card__foot">
                <span>{provider.enabled ? '已启用' : '已停用'}</span>
                <span>{provider.features.reduce((sum, f) => sum + f.models.length, 0)} 个识别模型</span>
              </div>
            </Link>
          ))}
        </div>
      </section>

      <section className="section-block">
        <div className="section-heading"><div><div className="eyebrow">RECENT ACTIVITY</div><h2>最近任务</h2></div><Link to="/app/jobs" className="text-link">全部记录 <ArrowRight size={15} /></Link></div>
        {recentJobs.length === 0 ? (
          <div className="panel"><EmptyState icon={<UploadCloud size={25} />} title="还没有识别记录" description="上传第一份 PDF，体验多模型文档解析。" action={<Link to="/app/new" className="button button--primary">开始第一次识别</Link>} /></div>
        ) : (
          <div className="table-wrap panel panel--flush">
            <table className="data-table">
              <thead><tr><th>文档</th><th>引擎</th><th>状态</th><th>创建时间</th><th /></tr></thead>
              <tbody>
                {recentJobs.map((job) => (
                  <tr key={job.id}>
                    <td><Link className="table-primary" to={`/app/jobs/${job.id}`}>{job.originalFilename || '远程 URL 文档'}</Link><small>{job.model}</small></td>
                    <td><span className="engine-cell"><ProviderMark provider={job.provider} size="sm" />{featureLabel(job.provider, job.feature)}</span></td>
                    <td><StatusBadge status={job.status} /></td>
                    <td className="muted-cell">{formatDate(job.createdAt)}</td>
                    <td><Link to={`/app/jobs/${job.id}`} className="row-arrow"><ArrowRight size={16} /></Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
