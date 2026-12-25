import 'katex/dist/katex.min.css';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import {
  ArrowLeft, Check, Code2, Copy, Download, ExternalLink, FileJson2, FileText, Images, LoaderCircle, RotateCcw, Trash2, XCircle,
} from 'lucide-react';
import { jobsApi } from '../api';
import { PageLoading, ProviderMark, ProviderName, StatusBadge, copyText, featureLabel, formatBytes, formatDate, formatDuration } from '../components/ui';
import type { Job, JobResult } from '../types';

type Tab = 'preview' | 'source' | 'pages' | 'json' | 'images';

function isSafeImageSrc(src: string): boolean {
  return src.startsWith('/api/jobs/') || src.startsWith('http://') || src.startsWith('https://');
}

function formatMarkdownImage(src: string, alt: string): string {
  const safeSrc = src.replace(/\s/g, '%20').replace(/\(/g, '%28').replace(/\)/g, '%29');
  const safeAlt = alt.replace(/[\r\n]+/g, ' ').replace(/[\[\]]/g, '').trim();
  return `![${safeAlt}](${safeSrc})`;
}

function escapeGfmPipes(text: string): string {
  return text.replace(/(\\*)\|/g, (_m, slashes: string) => (slashes.length % 2 === 1 ? `${slashes}|` : `${slashes}\\|`));
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function extractNodeMarkdown(node: ChildNode): string {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent || '';
  if (node.nodeType !== Node.ELEMENT_NODE) return '';
  const el = node as Element;
  const tag = el.tagName.toUpperCase();
  if (tag === 'SCRIPT' || tag === 'STYLE') return '';
  if (tag === 'BR') return ' ';
  if (tag === 'IMG') {
    const src = (el.getAttribute('src') || '').trim();
    if (!isSafeImageSrc(src)) return '';
    return ` ${formatMarkdownImage(src, el.getAttribute('alt') || '')} `;
  }
  const inner = Array.from(el.childNodes).map(extractNodeMarkdown).join('');
  if (tag === 'P' || tag === 'DIV' || tag === 'LI' || tag === 'TR' || tag === 'TD' || tag === 'TH' || tag === 'BLOCKQUOTE' || /^H[1-6]$/.test(tag)) {
    return ` ${inner} `;
  }
  return inner;
}

function replaceBalancedTables(input: string, convert: (block: string) => string): string {
  const tagRe = /<\/?table\b[^>]*>/gi;
  let out = '';
  let cursor = 0;
  let depth = 0;
  let blockStart = -1;
  let match: RegExpExecArray | null;

  while ((match = tagRe.exec(input)) !== null) {
    const raw = match[0];
    const isClose = raw.startsWith('</');
    const isSelfClose = !isClose && /\/>\s*$/.test(raw);
    if (isSelfClose) continue;

    if (!isClose) {
      if (depth === 0) {
        out += input.slice(cursor, match.index);
        blockStart = match.index;
      }
      depth += 1;
    } else if (depth > 0) {
      depth -= 1;
      if (depth === 0 && blockStart >= 0) {
        const block = input.slice(blockStart, tagRe.lastIndex);
        out += convert(block);
        cursor = tagRe.lastIndex;
        blockStart = -1;
      }
    }
  }

  if (depth > 0 && blockStart >= 0) {
    out += input.slice(blockStart);
  } else {
    out += input.slice(cursor);
  }
  return out;
}

function convertTableBlock(block: string, restoreInCell: (text: string) => string): string {
  if (typeof DOMParser === 'undefined') return block;
  const doc = new DOMParser().parseFromString(block, 'text/html');
  const table = doc.querySelector('table');
  if (!table) return '';

  const trList: Element[] = [];
  Array.from(table.children).forEach((child) => {
    const tag = child.tagName.toUpperCase();
    if (tag === 'TR') {
      trList.push(child);
    } else if (tag === 'THEAD' || tag === 'TBODY' || tag === 'TFOOT') {
      Array.from(child.children).forEach((sub) => {
        if (sub.tagName.toUpperCase() === 'TR') trList.push(sub);
      });
    }
  });

  const validRows = trList.filter((tr) =>
    Array.from(tr.children).some((el) => el.tagName === 'TD' || el.tagName === 'TH'),
  );
  if (!validRows.length) return '';

  const grid: string[][] = [];
  const occupied: boolean[][] = [];

  validRows.forEach((tr, rowIdx) => {
    if (!grid[rowIdx]) grid[rowIdx] = [];
    if (!occupied[rowIdx]) occupied[rowIdx] = [];
    let colIdx = 0;
    const cells = Array.from(tr.children).filter((el) => el.tagName === 'TD' || el.tagName === 'TH');
    cells.forEach((cell) => {
      while (occupied[rowIdx][colIdx]) colIdx += 1;
      const rawColspan = Number.parseInt(cell.getAttribute('colspan') || '1', 10);
      const rawRowspan = Number.parseInt(cell.getAttribute('rowspan') || '1', 10);
      const colspan = Number.isFinite(rawColspan) ? Math.min(Math.max(1, rawColspan), 50) : 1;
      const rowspan = Number.isFinite(rawRowspan)
        ? Math.min(Math.max(1, rawRowspan), Math.max(1, validRows.length - rowIdx), 50)
        : 1;
      const rawText = extractNodeMarkdown(cell).replace(/\s+/g, ' ').trim();
      const text = escapeGfmPipes(restoreInCell(rawText));
      for (let r = 0; r < rowspan; r += 1) {
        const targetRow = rowIdx + r;
        if (!grid[targetRow]) grid[targetRow] = [];
        if (!occupied[targetRow]) occupied[targetRow] = [];
        for (let c = 0; c < colspan; c += 1) {
          const targetCol = colIdx + c;
          occupied[targetRow][targetCol] = true;
          grid[targetRow][targetCol] = r === 0 && c === 0 ? text : '';
        }
      }
      colIdx += colspan;
    });
  });

  const colCount = Math.max(0, ...grid.map((r) => r.length));
  if (!grid.length || colCount === 0) return '';
  const pad = (row: string[]) => Array.from({ length: colCount }, (_, idx) => row[idx] ?? '');
  const header = `| ${pad(grid[0]).join(' | ')} |`;
  const divider = `| ${Array.from({ length: colCount }, () => '---').join(' | ')} |`;
  const body = grid.slice(1).map((row) => `| ${pad(row).join(' | ')} |`);
  return `\n\n${[header, divider, ...body].join('\n')}\n\n`;
}

function imgTagToMarkdown(imgHtml: string): string | null {
  if (typeof DOMParser === 'undefined') return null;
  const doc = new DOMParser().parseFromString(imgHtml, 'text/html');
  const img = doc.querySelector('img');
  if (!img) return null;
  const src = (img.getAttribute('src') || '').trim();
  if (!isSafeImageSrc(src)) return null;
  return formatMarkdownImage(src, img.getAttribute('alt') || '');
}

export function htmlTablesToMarkdown(md: string): string {
  if (!md || (!/<table\b/i.test(md) && !/<img\b/i.test(md))) return md;

  let sentinel = '\uE000';
  while (md.includes(sentinel)) sentinel += '\uE000';
  const tokenOpen = `${sentinel}P`;
  const tokenClose = sentinel;
  const placeholders: string[] = [];
  const stash = (value: string) => {
    const idx = placeholders.length;
    placeholders.push(value);
    return `${tokenOpen}${idx}${tokenClose}`;
  };

  let working = md;
  // 1. Protect fenced code blocks
  working = working.replace(
    /(^|\n)(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n\2[ \t]*(?=\n|$)|$)/g,
    (full, lead: string) => `${lead}${stash(full.slice(lead.length))}`,
  );
  // 2. Protect inline code spans
  working = working.replace(
    /(`+)(?!`)(?:(?!\n\n)[\s\S])+?(?<!`)\1(?!`)/g,
    (full) => stash(full),
  );
  // 3. Protect display math ($$...$$)
  working = working.replace(
    /(?<!\\)\$\$[\s\S]+?(?<!\\)\$\$/g,
    (full) => stash(full),
  );
  // 4. Protect inline math ($...$)
  working = working.replace(
    /(?<!\\)\$(?!\$)(?!\s)(?:\\.|[^$\\\n])+(?<!\s)(?<!\\)\$(?!\$)/g,
    (full) => stash(full),
  );

  const tokenRe = new RegExp(`${escapeRegExp(tokenOpen)}(\\d+)${escapeRegExp(tokenClose)}`, 'g');
  const restoreInCell = (text: string) =>
    text.replace(tokenRe, (_m, idxStr: string) => (placeholders[Number(idxStr)] ?? '').replace(/[\r\n]+/g, ' '));

  if (/<table\b/i.test(working)) {
    working = replaceBalancedTables(working, (block) => convertTableBlock(block, restoreInCell));
  }

  if (/<img\b/i.test(working)) {
    working = working.replace(
      /<(?:div|p|figure)\b[^>]*>\s*((?:<img\b[^>]*>\s*)+)<\/(?:div|p|figure)>/gi,
      (full, imgsHtml: string) => {
        const imgTags = imgsHtml.match(/<img\b[^>]*>/gi) || [];
        const converted = imgTags.map(imgTagToMarkdown);
        if (!converted.length || converted.some((item) => item === null)) return full;
        return `\n\n${converted.join('\n\n')}\n\n`;
      },
    );
    working = working.replace(/<img\b[^>]*>/gi, (tag) => imgTagToMarkdown(tag) ?? tag);
  }

  return working.replace(tokenRe, (_m, idxStr: string) => placeholders[Number(idxStr)] ?? '');
}

export default function JobDetailPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [job, setJob] = useState<Job | null>(null);
  const [result, setResult] = useState<JobResult | null>(null);
  const [resultError, setResultError] = useState('');
  const [reloadingResult, setReloadingResult] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<Tab>('preview');
  const [pageIndex, setPageIndex] = useState(0);
  const [copied, setCopied] = useState(false);
  const [copiedPage, setCopiedPage] = useState<number | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [exportingWord, setExportingWord] = useState(false);
  const reqIdRef = useRef(0);
  const pollingRef = useRef(false);
  const copyTimerRef = useRef<number | null>(null);
  const copyPageTimerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    if (copyPageTimerRef.current !== null) window.clearTimeout(copyPageTimerRef.current);
  }, []);

  const load = useCallback(async (quiet = false) => {
    if (quiet && pollingRef.current) return;
    const reqId = ++reqIdRef.current;
    if (quiet) pollingRef.current = true;
    else setLoading(true);
    try {
      const res = await jobsApi.get(id);
      if (reqId !== reqIdRef.current) return;
      setJob(res.job);
      if (!quiet) setError('');
      if (res.job.status === 'succeeded' && res.job.taskType !== 'pdf') {
        try {
          const resultData = await jobsApi.result(id);
          if (reqId !== reqIdRef.current) return;
          setResult(resultData);
          setResultError('');
        } catch (resErr) {
          if (reqId !== reqIdRef.current) return;
          setResultError(resErr instanceof Error ? resErr.message : '无法加载识别结果');
        }
      }
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      if (!quiet) setError(err instanceof Error ? err.message : '无法读取任务');
    } finally {
      if (quiet) pollingRef.current = false;
      if (!quiet && reqId === reqIdRef.current) setLoading(false);
    }
  }, [id]);

  const reloadResult = useCallback(async () => {
    const reqId = reqIdRef.current;
    setReloadingResult(true);
    setResultError('');
    try {
      const resultData = await jobsApi.result(id);
      if (reqId !== reqIdRef.current) return;
      setResult(resultData);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setResultError(err instanceof Error ? err.message : '无法加载识别结果');
    } finally {
      if (reqId === reqIdRef.current) setReloadingResult(false);
    }
  }, [id]);

  useEffect(() => {
    pollingRef.current = false;
    setJob(null);
    setResult(null);
    setResultError('');
    setError('');
    setTab('preview');
    setPageIndex(0);
    setCopied(false);
    setCopiedPage(null);
    void load();
  }, [id, load]);

  useEffect(() => {
    if (!job?.isActive) return;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void load(true);
    }, 2200);
    return () => window.clearInterval(timer);
  }, [job?.isActive, id, load]);

  const pages = result?.pages || [];
  const currentPage = pages[Math.min(pageIndex, Math.max(0, pages.length - 1))];
  const combinedMarkdown = useMemo(() => pages.map((p) => p.markdown).join('\n\n'), [pages]);
  const renderedMarkdown = useMemo(() => htmlTablesToMarkdown(combinedMarkdown), [combinedMarkdown]);
  const rawJson = useMemo(() => (tab === 'json' && result ? JSON.stringify(result, null, 2) : ''), [tab, result]);
  const artifactList = useMemo(() => {
    const map = new Map<string, NonNullable<typeof result>['artifacts'][number]>();
    (result?.artifacts || []).forEach((item) => map.set(item.path, item));
    return Array.from(map.values());
  }, [result]);

  const copyMarkdown = async () => {
    if (!result) return;
    const ok = await copyText(combinedMarkdown);
    if (ok) {
      setError('');
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopied(false);
        copyTimerRef.current = null;
      }, 1600);
    } else {
      setError('复制失败，请检查浏览器剪贴板权限或手动选中复制');
    }
  };

  const copyCurrentPage = async () => {
    if (!currentPage) return;
    const ok = await copyText(currentPage.markdown || '');
    if (ok) {
      setError('');
      const idx = currentPage.index;
      setCopiedPage(idx);
      if (copyPageTimerRef.current !== null) window.clearTimeout(copyPageTimerRef.current);
      copyPageTimerRef.current = window.setTimeout(() => {
        setCopiedPage((prev) => (prev === idx ? null : prev));
        copyPageTimerRef.current = null;
      }, 1600);
    } else {
      setError('复制失败，请检查浏览器剪贴板权限或手动选中复制');
    }
  };

  const retryJob = async () => {
    if (!job) return;
    setActionBusy(true);
    setError('');
    try {
      const res = await jobsApi.retry(job.id);
      navigate(`/app/jobs/${res.job.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : '重新提交失败');
    } finally {
      setActionBusy(false);
    }
  };

  const exportWord = async () => {
    if (!job) return;
    setExportingWord(true);
    setError('');
    try {
      const res = await jobsApi.exportWord(job.id);
      setJob(res.job);
    } catch (err) {
      setError(err instanceof Error ? err.message : '生成 Word 失败');
    } finally {
      setExportingWord(false);
    }
  };

  const cancelJob = async () => {
    if (!job || !window.confirm('确认取消这个识别任务吗？供应商端可能仍会完成已提交的任务。')) return;
    setActionBusy(true);
    setError('');
    try { const res = await jobsApi.cancel(job.id); setJob(res.job); await load(true); } catch (err) { setError(err instanceof Error ? err.message : '取消失败'); } finally { setActionBusy(false); }
  };
  const deleteJob = async () => {
    if (!job || !window.confirm('删除后将同时移除原始文件与识别结果，且无法恢复。确认继续？')) return;
    setActionBusy(true);
    setError('');
    try { await jobsApi.remove(job.id); navigate('/app/jobs', { replace: true }); } catch (err) { setError(err instanceof Error ? err.message : '删除失败'); setActionBusy(false); }
  };

  if (loading) return <PageLoading label="正在读取任务详情" />;
  if (!job) return <div className="panel"><div className="form-error">{error || '任务不存在'}</div></div>;

  return (
    <div className="job-detail-page">
      <div className="job-detail__top">
        <Link to="/app/jobs" className="back-link"><ArrowLeft size={15} /> 返回任务记录</Link>
        <div className="job-detail__actions">
          {job.taskType === 'recognition' && (job.status === 'failed' || job.status === 'cancelled') && (
            <button type="button" className="button button--primary" disabled={actionBusy} onClick={() => void retryJob()}><RotateCcw size={16} /> 重新提交</button>
          )}
          {job.isActive && <button type="button" className="button button--ghost-danger" disabled={actionBusy} onClick={() => void cancelJob()}><XCircle size={16} /> 取消任务</button>}
          {!job.isActive && <button type="button" className="button button--ghost-danger" disabled={actionBusy} onClick={() => void deleteJob()}><Trash2 size={16} /> 删除记录</button>}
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

      {error && <div className="form-error form-error--box">{error}</div>}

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
            {job.taskType === 'recognition' && !job.downloads.some((d) => d.format === 'docx') && (
              <button type="button" className="word-export-cta" disabled={exportingWord} onClick={() => void exportWord()}>
                {exportingWord ? <LoaderCircle size={16} className="spin" /> : <FileText size={16} />}
                {exportingWord ? '正在生成 Word…' : '生成 Word (.docx)'}
              </button>
            )}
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

      {job.status === 'succeeded' && job.taskType !== 'pdf' && !result && (
        <section className="panel result-panel">
          {resultError ? (
            <div className="error-banner" style={{ marginTop: 0 }}>
              <XCircle size={20} />
              <div style={{ flex: 1 }}>
                <strong>识别结果加载失败</strong>
                <p>{resultError}</p>
              </div>
              <button type="button" className="button button--secondary button--small" disabled={reloadingResult} onClick={() => void reloadResult()}>
                <RotateCcw size={14} className={reloadingResult ? 'spin' : ''} /> {reloadingResult ? '正在加载…' : '重新加载结果'}
              </button>
            </div>
          ) : (
            <PageLoading label="正在加载识别结果" />
          )}
        </section>
      )}

      {job.status === 'succeeded' && job.taskType !== 'pdf' && result && (
        <section className="panel result-panel">
          <div className="result-toolbar">
            <div><div className="eyebrow">RECOGNITION RESULT</div><h2>识别结果</h2></div>
            <div className="result-tabs">
              <button type="button" className={tab === 'preview' ? 'active' : ''} onClick={() => setTab('preview')}><FileText size={15} /> Markdown</button>
              <button type="button" className={tab === 'source' ? 'active' : ''} onClick={() => setTab('source')}><Code2 size={15} /> Markdown 源码</button>
              <button type="button" className={tab === 'pages' ? 'active' : ''} onClick={() => setTab('pages')}><FileJson2 size={15} /> 分页文本</button>
              {artifactList.length > 0 && <button type="button" className={tab === 'images' ? 'active' : ''} onClick={() => setTab('images')}><Images size={15} /> 图片 {artifactList.length}</button>}
              <button type="button" className={tab === 'json' ? 'active' : ''} onClick={() => setTab('json')}><FileJson2 size={15} /> 原始 JSON</button>
            </div>
          </div>

          {tab === 'preview' && (
            <div className="result-preview">
              <div className="result-preview__bar"><span>{pages.length} 个结果页</span><button type="button" className="button button--subtle" onClick={() => void copyMarkdown()}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? '已复制' : '复制 Markdown'}</button></div>
              <article className="markdown-body">
                <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={{ a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noreferrer" /> }}>{renderedMarkdown || '_没有可展示的文本内容_'}</ReactMarkdown>
              </article>
            </div>
          )}
          {tab === 'source' && (
            <div className="result-preview">
              <div className="result-preview__bar"><span>{pages.length} 个结果页 · {combinedMarkdown.length} 字符</span><button type="button" className="button button--subtle" onClick={() => void copyMarkdown()}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? '已复制' : '复制 Markdown'}</button></div>
              <div className="source-code-view"><pre>{combinedMarkdown}</pre></div>
            </div>
          )}
          {tab === 'pages' && (
            <div className="pages-reader">
              <div className="page-pills">{pages.map((p, idx) => <button type="button" key={p.index} className={idx === pageIndex ? 'active' : ''} onClick={() => setPageIndex(idx)}>第 {p.index} 页</button>)}</div>
              {currentPage && (
                <div className="page-content">
                  <div className="page-content__head">
                    <span>第 {currentPage.index} 页</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      {Boolean(currentPage.average_score) && <small>平均置信度 {((currentPage.average_score || 0) * 100).toFixed(1)}%</small>}
                      <button type="button" className="button button--subtle button--small" onClick={() => void copyCurrentPage()}>
                        {copiedPage === currentPage.index ? <Check size={13} /> : <Copy size={13} />}
                        {copiedPage === currentPage.index ? '已复制' : '复制本页'}
                      </button>
                    </div>
                  </div>
                  <pre>{currentPage.markdown || '（本页无文本）'}</pre>
                </div>
              )}
            </div>
          )}
          {tab === 'json' && <div className="raw-json"><pre>{rawJson}</pre></div>}
          {tab === 'images' && <div className="gallery-grid">{artifactList.map((item) => <a href={item.url} target="_blank" rel="noreferrer" key={item.path} className="gallery-item"><img src={item.url} alt={item.label} loading="lazy" /><span>{item.label}</span></a>)}</div>}
        </section>
      )}
    </div>
  );
}
