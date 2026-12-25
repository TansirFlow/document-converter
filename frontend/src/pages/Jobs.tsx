import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, ChevronLeft, ChevronRight, FileSearch, Plus, RefreshCw, RotateCcw, Search, Trash2, XCircle } from 'lucide-react';
import { jobsApi } from '../api';
import { EmptyState, PageHeader, PageLoading, ProviderMark, StatusBadge, featureLabel, formatBytes, formatDate, formatDuration } from '../components/ui';
import type { Job } from '../types';

export default function JobsPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState('');
  const [provider, setProvider] = useState('');
  const [query, setQuery] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busyId, setBusyId] = useState('');
  const reqIdRef = useRef(0);

  const load = useCallback(async (quiet = false) => {
    const reqId = ++reqIdRef.current;
    if (!quiet) {
      setLoading(true);
      setError('');
    }
    try {
      const res = await jobsApi.list({ page, page_size: 10, status, provider, query });
      if (reqId !== reqIdRef.current) return;
      setItems(res.items);
      setTotal(res.total);
      if (!quiet) setError('');
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      if (!quiet) setError(err instanceof Error ? err.message : '无法读取任务记录');
    } finally {
      if (!quiet && reqId === reqIdRef.current) setLoading(false);
    }
  }, [page, status, provider, query]);

  useEffect(() => {
    void load();
  }, [load]);

  const hasActive = items.some((j) => j.isActive);
  useEffect(() => {
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void load(true);
    }, 3500);
    return () => {
      window.clearInterval(timer);
    };
  }, [hasActive, load]);

  const handleCancel = async (job: Job) => {
    if (!window.confirm('确认取消这个任务吗？')) return;
    setBusyId(job.id);
    setActionError('');
    try {
      const res = await jobsApi.cancel(job.id);
      setItems((prev) => prev.map((item) => (item.id === job.id ? res.job : item)));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '取消任务失败');
    } finally {
      setBusyId('');
    }
  };

  const handleRetry = async (job: Job) => {
    setBusyId(job.id);
    setActionError('');
    try {
      const res = await jobsApi.retry(job.id);
      navigate(`/app/jobs/${res.job.id}`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '重新提交失败');
    } finally {
      setBusyId('');
    }
  };

  const handleDelete = async (job: Job) => {
    if (!window.confirm('删除后将同时移除原始文件与识别结果，且无法恢复。确认继续？')) return;
    setBusyId(job.id);
    setActionError('');
    try {
      await jobsApi.remove(job.id);
      if (items.length <= 1 && page > 1) {
        setPage((prev) => Math.max(1, prev - 1));
      } else {
        await load(true);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '删除记录失败');
    } finally {
      setBusyId('');
    }
  };

  const clearFilters = () => {
    setSearchInput('');
    setQuery('');
    setStatus('');
    setProvider('');
    setPage(1);
  };

  const pages = Math.max(1, Math.ceil(total / 10));
  const hasFilters = Boolean(query || status || provider);

  return (
    <div className="page-stack">
      <PageHeader eyebrow="TASK HISTORY" title="任务记录" description="查看所有识别任务的进度、结果与下载文件。" actions={<Link to="/app/new" className="button button--primary"><Plus size={17} /> 新建识别</Link>} />
      <div className="filter-bar panel">
        <form className="search-box" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(searchInput.trim()); }}><Search size={17} /><input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="搜索文件名、模型或任务 ID" /><button type="submit">搜索</button></form>
        <select value={provider} onChange={(e) => { setProvider(e.target.value); setPage(1); }}><option value="">全部供应商</option><option value="mineru">MinerU</option><option value="paddle">PaddleOCR</option><option value="local">文档工具箱</option></select>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">全部状态</option><option value="queued">排队中</option><option value="submitting">提交中</option><option value="processing">识别中</option><option value="succeeded">已完成</option><option value="failed">失败</option><option value="cancelled">已取消</option></select>
        <button className="icon-button" type="button" onClick={() => { setActionError(''); void load(); }} title="刷新" aria-label="刷新任务列表"><RefreshCw size={17} /></button>
      </div>

      {actionError && (
        <div className="form-error form-error--box" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <span>{actionError}</span>
          <button type="button" className="button button--subtle button--small" onClick={() => setActionError('')}>关闭</button>
        </div>
      )}

      {error && (
        <div className="panel" style={{ padding: 16 }}>
          <div className="error-banner" style={{ marginTop: 0 }}>
            <AlertCircle size={18} />
            <div style={{ flex: 1 }}>
              <strong>加载任务记录失败</strong>
              <p>{error}</p>
            </div>
            <button type="button" className="button button--secondary button--small" onClick={() => void load()}>
              <RefreshCw size={14} /> 重试
            </button>
          </div>
        </div>
      )}

      {loading ? <PageLoading label="正在读取任务记录" /> : error && items.length === 0 ? null : items.length === 0 ? (
        <div className="panel">
          <EmptyState
            icon={<FileSearch size={27} />}
            title="暂无匹配的任务"
            description={hasFilters ? '试试调整筛选条件。' : '创建第一个识别任务，结果会保存在这里。'}
            action={hasFilters ? (
              <button type="button" className="button button--subtle" onClick={clearFilters}>清除筛选</button>
            ) : (
              <Link to="/app/new" className="button button--primary">新建识别任务</Link>
            )}
          />
        </div>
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
                    <td>
                      <div className="row-actions">
                        {job.isActive && (
                          <button type="button" className="row-action-btn row-action-btn--danger" title="取消任务" aria-label="取消任务" disabled={busyId === job.id} onClick={() => void handleCancel(job)}>
                            <XCircle size={15} />
                          </button>
                        )}
                        {job.taskType === 'recognition' && (job.status === 'failed' || job.status === 'cancelled') && (
                          <button type="button" className="row-action-btn" title="重新提交" aria-label="重新提交" disabled={busyId === job.id} onClick={() => void handleRetry(job)}>
                            <RotateCcw size={15} />
                          </button>
                        )}
                        {!job.isActive && (
                          <button type="button" className="row-action-btn row-action-btn--danger" title="删除记录" aria-label="删除记录" disabled={busyId === job.id} onClick={() => void handleDelete(job)}>
                            <Trash2 size={15} />
                          </button>
                        )}
                        <Link className="row-arrow" to={`/app/jobs/${job.id}`} title="查看详情" aria-label="查看详情"><ArrowRight size={16} /></Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pagination"><span>共 {total} 条记录 · 第 {page} / {pages} 页</span><div><button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft size={17} />上一页</button><button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页<ChevronRight size={17} /></button></div></div>
        </>
      )}
    </div>
  );
}
