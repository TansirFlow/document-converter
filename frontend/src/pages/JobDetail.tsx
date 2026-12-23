import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import {
  ArrowLeft, Check, Clock3, Copy, Download, ExternalLink, FileJson2, FileText, Images, LoaderCircle, RotateCcw, Trash2, XCircle,
} from 'lucide-react';
import { jobsApi } from '../api';
import { PageLoading, ProviderMark, ProviderName, StatusBadge, featureLabel, formatBytes, formatDate, formatDuration } from '../components/ui';
import type { Job, JobResult } from '../types';

type Tab = 'preview' | 'pages' | 'json' | 'images';

export default function JobDetailPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [job, setJob] = useState<Job | null>(null);
  const [result, setResult] = useState<JobResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<Tab>('preview');
  const [pageIndex, setPageIndex] = useState(0);
  const [copied, setCopied] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);

  const load = async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const res = await jobsApi.get(id);
      setJob(res.job);
      if (res.job.status === 'succeeded' && res.job.taskType !== 'pdf') {
        const resultData = await jobsApi.result(id);
        setResult(resultData);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法读取任务');
    } finally { if (!quiet) setLoading(false); }
  };

  useEffect(() => { load(); }, [id]);
  useEffect(() => {
    if (!job?.isActive) return;
    const timer = window.setInterval(() => load(true), 2200);
    return () => window.clearInterval(timer);
  }, [job?.isActive, id]);

  const pages = result?.pages || [];
  const currentPage = pages[Math.min(pageIndex, Math.max(0, pages.length - 1))];
  const artifactList = useMemo(() => {
    const map = new Map<string, NonNullable<typeof result>['artifacts'][number]>();
    (result?.artifacts || []).forEach((item) => map.set(item.path, item));
    return Array.from(map.values());
  }, [result]);

  const copyMarkdown = async () => {
    if (!result) return;
    await navigator.clipboard.writeText(pages.map((p) => p.markdown).join('\n\n'));
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };
  const cancelJob = async () => {
    if (!job || !window.confirm('确认取消这个识别任务吗？供应商端可能仍会完成已提交的任务。')) return;
    setActionBusy(true);
    try { const res = await jobsApi.cancel(job.id); setJob(res.job); await load(true); } catch (err) { setError(err instanceof Error ? err.message : '取消失败'); } finally { setActionBusy(false); }
  };
  const deleteJob = async () => {
    if (!job || !window.confirm('删除后将同时移除原始文件与识别结果，且无法恢复。确认继续？')) return;
    setActionBusy(true);
    try { await jobsApi.remove(job.id); navigate('/app/jobs', { replace: true }); } catch (err) { setError(err instanceof Error ? err.message : '删除失败'); setActionBusy(false); }
  };

  if (loading) return <PageLoading label="正在读取任务详情" />;
  if (!job) return <div className="panel"><div className="form-error">{error || '任务不存在'}</div></div>;

  return (
    <div className="job-detail-page">
      <div className="job-detail__top">
        <Link to="/app/jobs" className="back-link"><ArrowLeft size={15} /> 返回任务记录</Link>
        <div className="job-detail__actions">
          {job.isActive && <button className="button button--ghost-danger" disabled={actionBusy} onClick={cancelJob}><XCircle size={16} /> 取消任务</button>}
          {!job.isActive && <button className="button button--ghost-danger" disabled={actionBusy} onClick={deleteJob}><Trash2 size={16} /> 删除记录</button>}
        </div>
      </div>

      <section className="job-hero panel">
        <div className="job-hero__main">
          <div className="job-hero__icon"><ProviderMark provider={job.provider} /></div>
          <div>
            <div className="job-hero__meta"><StatusBadge status={job.status} /><span>#{job.id.slice(0, 12)}</span></div>
            <h1>{job.originalFilename || '远程 URL 文档'}</h1>
            <p>{featureLabel(job.provider, job.feature)} · {job.model}</p>
          </div>
        </div>
        {job.isActive && (
          <div className="progress-block">
            <div className="progress-block__labels"><span>{job.progressMessage || '正在处理'}</span><strong>{job.progress}%</strong></div>
            <div className="progress-track"><i style={{ width: `${Math.max(4, job.progress)}%` }} /></div>
            <small><LoaderCircle size={13} className="spin" /> 页面会自动刷新任务状态</small>
          </div>
        )}
        {job.status === 'failed' && <div className="error-banner"><XCircle size={20} /><div><strong>任务未能完成</strong><p>{job.errorMessage || '供应商返回了未知错误'}</p></div></div>}
        {job.status === 'cancelled' && <div className="notice">该任务已取消，不会产生可下载结果。</div>}
        {job.status === 'succeeded' && (
          <div className="success-banner"><Check size={19} /><div><strong>{job.taskType === 'pdf' ? 'PDF 处理完成' : '文档识别完成'}</strong><span>{job.taskType === 'pdf' ? '生成的文件已保存在私有空间，可立即下载。' : '结果已保存在你的私有空间中，可预览或下载。'}</span></div></div>
        )}
      </section>

      <section className="detail-grid">
        <div className="panel job-info-panel">
          <div className="panel-title"><div><span className="eyebrow">METADATA</span><h2>任务信息</h2></div></div>
          <dl className="detail-list">
            <div><dt>{job.taskType === 'pdf' ? '处理引擎' : '供应商'}</dt><dd><ProviderName provider={job.provider} /></dd></div>
            <div><dt>{job.taskType === 'pdf' ? '处理类型' : '识别模型'}</dt><dd>{job.taskType === 'pdf' ? featureLabel(job.provider, job.feature) : job.model}</dd></div>
            <div><dt>输入方式</dt><dd>{job.inputMode === 'upload' ? '本地上传' : '远程 URL'}</dd></div>
            <div><dt>文件大小</dt><dd>{job.inputMode === 'upload' ? formatBytes(job.fileSize) : '由供应商读取'}</dd></div>
            <div><dt>{job.taskType === 'pdf' ? '输出页数' : '识别页数'}</dt><dd>{job.pageCount ? `${job.pageCount} 页` : '—'}</dd></div>
            <div><dt>创建时间</dt><dd>{formatDate(job.createdAt)}</dd></div>
            <div><dt>完成时间</dt><dd>{formatDate(job.completedAt)}</dd></div>
            <div><dt>处理耗时</dt><dd>{formatDuration(job.durationMs)}</dd></div>
          </dl>
        </div>

        {job.status === 'succeeded' && (
          <div className="panel download-panel">
            <div className="panel-title"><div><span className="eyebrow">EXPORTS</span><h2>下载结果</h2></div></div>
            <div className="download-grid">
              {job.downloads.map((item, index) => (
                <a className={`download-card download-card--${index === 0 ? 'primary' : 'default'}`} href={`/api/jobs/${job.id}/download?format=${item.format}`} key={item.format}>
                  <span>{item.format === 'md' || item.format === 'docx' ? <FileText size={19} /> : item.format === 'json' ? <FileJson2 size={19} /> : <Download size={19} />}</span>
                  <div><strong>{item.label}</strong><small>{item.filename ? `${item.pageCount ? `${item.pageCount} 页 · ` : ''}${formatBytes(item.size || 0)}` : `.${item.format === 'provider-zip' ? 'zip（原始）' : item.format}`}</small></div>
                </a>
              ))}
            </div>
            {job.inputMode === 'url' && <div className="source-url"><span>来源 URL</span><a href={job.sourceUrl || undefined} target="_blank" rel="noreferrer">{job.originalFilename || '远程文档'} <ExternalLink size={13} /></a></div>}
          </div>
        )}
      </section>

      {job.status === 'succeeded' && job.taskType === 'pdf' && (
        <section className="panel pdf-result-panel">
          <div className="panel-title"><div><span className="eyebrow">PDF OUTPUT</span><h2>PDF 处理结果</h2></div><span className="badge badge--success">已完成</span></div>
          <div className="pdf-result-summary">
            <div><strong>{String((job.resultSummary.output_count as number) || job.downloads.filter((d) => d.format.startsWith('file-')).length || 1)}</strong><small>输出文件</small></div>
            <div><strong>{job.pageCount || '—'}</strong><small>输出页数</small></div>
            <div><strong>{formatDuration(job.durationMs)}</strong><small>处理耗时</small></div>
            <div><strong>{formatBytes(job.fileSize)}</strong><small>输入文件大小</small></div>
          </div>
          <div className="pdf-result-files">
            {job.downloads.filter((d) => d.format.startsWith('file-')).map((item) => (
              <a key={item.format} href={`/api/jobs/${job.id}/download?format=${item.format}`} className="pdf-result-file">
                <span><FileText size={21} /></span><div><strong>{item.filename || item.label}</strong><small>{item.pageCount ? `${item.pageCount} 页 · ` : ''}{formatBytes(item.size || 0)}</small></div><Download size={18} />
              </a>
            ))}
          </div>
        </section>
      )}

      {job.status === 'succeeded' && job.taskType !== 'pdf' && result && (
        <section className="panel result-panel">
          <div className="result-toolbar">
            <div><div className="eyebrow">RECOGNITION RESULT</div><h2>识别结果</h2></div>
            <div className="result-tabs">
              <button className={tab === 'preview' ? 'active' : ''} onClick={() => setTab('preview')}><FileText size={15} /> Markdown</button>
              <button className={tab === 'pages' ? 'active' : ''} onClick={() => setTab('pages')}><FileJson2 size={15} /> 分页文本</button>
              {artifactList.length > 0 && <button className={tab === 'images' ? 'active' : ''} onClick={() => setTab('images')}><Images size={15} /> 图片 {artifactList.length}</button>}
              <button className={tab === 'json' ? 'active' : ''} onClick={() => setTab('json')}><FileJson2 size={15} /> 原始 JSON</button>
            </div>
          </div>

          {tab === 'preview' && (
            <div className="result-preview">
              <div className="result-preview__bar"><span>{pages.length} 个结果页</span><button className="button button--subtle" onClick={copyMarkdown}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? '已复制' : '复制 Markdown'}</button></div>
              <article className="markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={{ a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noreferrer" /> }}>{pages.map((p) => p.markdown).join('\n\n') || '_没有可展示的文本内容_'}</ReactMarkdown>
              </article>
            </div>
          )}
          {tab === 'pages' && (
            <div className="pages-reader">
              <div className="page-pills">{pages.map((p, idx) => <button key={p.index} className={idx === pageIndex ? 'active' : ''} onClick={() => setPageIndex(idx)}>第 {p.index} 页</button>)}</div>
              {currentPage && <div className="page-content"><div className="page-content__head"><span>第 {currentPage.index} 页</span>{currentPage.average_score && <small>平均置信度 {(currentPage.average_score * 100).toFixed(1)}%</small>}</div><pre>{currentPage.markdown || '（本页无文本）'}</pre></div>}
            </div>
          )}
          {tab === 'json' && <div className="raw-json"><pre>{JSON.stringify(result, null, 2)}</pre></div>}
          {tab === 'images' && <div className="gallery-grid">{artifactList.map((item) => <a href={item.url} target="_blank" rel="noreferrer" key={item.path} className="gallery-item"><img src={item.url} alt={item.label} loading="lazy" /><span>{item.label}</span></a>)}</div>}
        </section>
      )}

      {error && <div className="form-error form-error--box">{error}</div>}
    </div>
  );
}
