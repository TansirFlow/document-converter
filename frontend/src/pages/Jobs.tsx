import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, ChevronLeft, ChevronRight, FileSearch, Plus, RefreshCw, Search } from 'lucide-react';
import { jobsApi } from '../api';
import { EmptyState, PageHeader, PageLoading, ProviderMark, StatusBadge, featureLabel, formatBytes, formatDate, formatDuration } from '../components/ui';
import type { Job } from '../types';

export default function JobsPage() {
  const [items, setItems] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState('');
  const [provider, setProvider] = useState('');
  const [query, setQuery] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    jobsApi.list({ page, page_size: 10, status, provider, query })
      .then((res) => { setItems(res.items); setTotal(res.total); })
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, [page, status, provider, query]);
  const pages = Math.max(1, Math.ceil(total / 10));

  return (
    <div className="page-stack">
      <PageHeader eyebrow="TASK HISTORY" title="任务记录" description="查看所有识别任务的进度、结果与下载文件。" actions={<Link to="/app/new" className="button button--primary"><Plus size={17} /> 新建识别</Link>} />
      <div className="filter-bar panel">
        <form className="search-box" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(searchInput.trim()); }}><Search size={17} /><input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="搜索文件名、模型或任务 ID" /><button type="submit">搜索</button></form>
        <select value={provider} onChange={(e) => { setProvider(e.target.value); setPage(1); }}><option value="">全部供应商</option><option value="mineru">MinerU</option><option value="paddle">PaddleOCR</option><option value="local">PDF 工具箱</option></select>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">全部状态</option><option value="queued">排队中</option><option value="processing">识别中</option><option value="succeeded">已完成</option><option value="failed">失败</option><option value="cancelled">已取消</option></select>
        <button className="icon-button" type="button" onClick={load} title="刷新"><RefreshCw size={17} /></button>
      </div>

      {loading ? <PageLoading label="正在读取任务记录" /> : items.length === 0 ? (
        <div className="panel"><EmptyState icon={<FileSearch size={27} />} title="暂无匹配的任务" description={query || status || provider ? '试试调整筛选条件。' : '创建第一个识别任务，结果会保存在这里。'} action={<Link to="/app/new" className="button button--primary">新建识别任务</Link>} /></div>
      ) : (
        <>
          <div className="panel panel--flush table-wrap">
            <table className="data-table">
              <thead><tr><th>文档 / 任务</th><th>供应商与模型</th><th>大小 / 页数</th><th>状态</th><th>耗时</th><th>创建时间</th><th /></tr></thead>
              <tbody>
                {items.map((job) => (
                  <tr key={job.id}>
                    <td><Link className="table-primary" to={`/app/jobs/${job.id}`}>{job.originalFilename || '远程 URL 文档'}</Link><small>#{job.id.slice(0, 10)} · {job.inputMode === 'upload' ? '本地上传' : 'URL 输入'}</small></td>
                    <td><span className="engine-cell"><ProviderMark provider={job.provider} size="sm" /><span><strong>{featureLabel(job.provider, job.feature)}</strong><small>{job.model}</small></span></span></td>
                    <td className="muted-cell">{job.inputMode === 'upload' ? formatBytes(job.fileSize) : '—'}<small>{job.pageCount ? `${job.pageCount} 页` : '页数待解析'}</small></td>
                    <td><StatusBadge status={job.status} /></td>
                    <td className="muted-cell">{formatDuration(job.durationMs)}</td>
                    <td className="muted-cell">{formatDate(job.createdAt)}</td>
                    <td><Link className="row-arrow" to={`/app/jobs/${job.id}`}><ArrowRight size={16} /></Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pagination"><span>共 {total} 条记录 · 第 {page} / {pages} 页</span><div><button disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft size={17} />上一页</button><button disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页<ChevronRight size={17} /></button></div></div>
        </>
      )}
    </div>
  );
}
