import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, FileSearch, RefreshCw, Search } from 'lucide-react';
import { adminApi } from '../../api';
import { EmptyState, PageLoading, ProviderMark, StatusBadge, featureLabel, formatDate } from '../../components/ui';
import type { Job } from '../../types';

export default function AdminJobsPage() {
  const [items, setItems] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [input, setInput] = useState('');
  const [status, setStatus] = useState('');
  const [provider, setProvider] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const reqIdRef = useRef(0);

  const load = useCallback(async (mode: 'load' | 'manual' | 'silent' = 'load') => {
    const reqId = ++reqIdRef.current;
    if (mode === 'load') {
      setLoading(true);
      setError('');
    } else if (mode === 'manual') {
      setRefreshing(true);
      setError('');
    }
    try {
      const res = await adminApi.jobs({ page, page_size: 15, query, status, provider });
      if (reqId !== reqIdRef.current) return;
      setItems(res.items);
      setTotal(res.total);
      setError('');
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      if (mode !== 'silent') setError(err instanceof Error ? err.message : '读取全站任务失败');
    } finally {
      if (reqId === reqIdRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [page, query, status, provider]);

  useEffect(() => { void load('load'); }, [load]);

  const hasActive = items.some((j) => j.isActive);
  useEffect(() => {
    if (!hasActive) return;
    const tick = () => {
      if (!document.hidden) void load('silent');
    };
    const timer = window.setInterval(tick, 4000);
    const onVisibility = () => {
      if (!document.hidden) void load('silent');
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [hasActive, load]);

  const pages = Math.max(1, Math.ceil(total / 15));

  return (
    <div className="admin-page-stack">
      <div className="filter-bar panel">
        <form className="search-box" onSubmit={(e) => { e.preventDefault(); setPage(1); setQuery(input.trim()); }}>
          <Search size={17} />
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="搜索用户、文件名、模型或任务 ID" />
          <button type="submit">搜索</button>
        </form>
        <select value={provider} onChange={(e) => { setProvider(e.target.value); setPage(1); }}>
          <option value="">全部供应商</option>
          <option value="mineru">MinerU</option>
          <option value="paddle">PaddleOCR</option>
          <option value="local">文档工具箱</option>
        </select>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">全部状态</option>
          <option value="queued">排队中</option>
          <option value="submitting">提交中</option>
          <option value="processing">识别中</option>
          <option value="succeeded">已完成</option>
          <option value="failed">失败</option>
          <option value="cancelled">已取消</option>
        </select>
        <button
          className="icon-button"
          type="button"
          onClick={() => void load('manual')}
          disabled={loading || refreshing}
          title="刷新"
          aria-label="刷新任务列表"
        >
          <RefreshCw size={17} className={refreshing ? 'spin' : ''} />
        </button>
      </div>

      {error && (
        <div className="form-error" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <span>{error}</span>
          <button type="button" className="button button--subtle button--small" onClick={() => void load('load')}>
            <RefreshCw size={14} /> 重试
          </button>
        </div>
      )}

      {loading ? (
        <PageLoading label="正在读取全站任务" />
      ) : items.length === 0 ? (
        !error && (
          <div className="panel">
            <EmptyState
              icon={<FileSearch size={27} />}
              title="暂无匹配的任务"
              description={query || status || provider ? '试试调整搜索关键词或筛选条件。' : '当前全站还没有任务记录。'}
              action={(query || status || provider) ? (
                <button type="button" className="button button--subtle" onClick={() => { setInput(''); setQuery(''); setStatus(''); setProvider(''); setPage(1); }}>
                  清除筛选
                </button>
              ) : undefined}
            />
          </div>
        )
      ) : (
        <>
          <div className="panel panel--flush table-wrap">
            <table className="data-table">
              <thead><tr><th>用户 / 文档</th><th>识别引擎</th><th>状态</th><th>页数</th><th>创建时间</th><th /></tr></thead>
              <tbody>
                {items.map((job) => (
                  <tr key={job.id}>
                    <td>
                      <strong>{job.user?.name}</strong>
                      <small>{job.user?.email}</small>
                      <Link className="table-primary" to={`/app/jobs/${job.id}`}>{job.originalFilename || '远程 URL 文档'}</Link>
                    </td>
                    <td>
                      <span className="engine-cell">
                        <ProviderMark provider={job.provider} size="sm" />
                        <span><strong>{featureLabel(job.provider, job.feature)}</strong><small>{job.model}</small></span>
                      </span>
                    </td>
                    <td><StatusBadge status={job.status} /></td>
                    <td className="muted-cell">{job.pageCount || '—'}</td>
                    <td className="muted-cell">{formatDate(job.createdAt)}</td>
                    <td><Link className="row-arrow" to={`/app/jobs/${job.id}`} aria-label="查看任务详情"><ArrowRight size={16} /></Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pagination">
            <span>共 {total} 条任务 · 第 {page}/{pages} 页</span>
            <div>
              <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button>
              <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页</button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
