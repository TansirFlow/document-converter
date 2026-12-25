import type {
  AccountOverview, AdminOverview, AdminSettings, AuditLogItem, Job, JobResult, PdfInspectResult, ProviderAdmin, ProviderDef, QuotaSnapshot, SiteInfo, User,
} from './types';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

let csrfToken = '';
let unauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string) { csrfToken = token || ''; }
export function setUnauthorizedHandler(handler: (() => void) | null) { unauthorizedHandler = handler; }
export function notifyUnauthorized() { unauthorizedHandler?.(); }

function extractErrorMessage(data: any, status: number): string {
  const fallback = status === 413 ? '文件过大' : '请求失败，请稍后重试';
  const rawDetail = data?.message ?? data?.detail;
  if (typeof rawDetail === 'string' && rawDetail.trim()) return rawDetail;
  if (Array.isArray(rawDetail)) {
    const parts = rawDetail
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (item && typeof item === 'object') {
          if (typeof item.msg === 'string') return item.msg.trim();
          if (typeof item.message === 'string') return item.message.trim();
        }
        return '';
      })
      .filter(Boolean);
    if (parts.length) return parts.join('；');
  } else if (rawDetail && typeof rawDetail === 'object') {
    if (typeof rawDetail.message === 'string' && rawDetail.message.trim()) return rawDetail.message;
    if (typeof rawDetail.msg === 'string' && rawDetail.msg.trim()) return rawDetail.msg;
  }
  return fallback;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || 'GET').toUpperCase();
  const headers = new Headers(options.headers || {});
  headers.set('Accept', 'application/json');
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) headers.set('X-CSRF-Token', csrfToken);
  let body: any = options.body;
  if (body && !(body instanceof FormData) && typeof body !== 'string') {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  }
  let response: Response;
  try {
    response = await fetch(path, { ...options, method, headers, body: body as BodyInit | null | undefined, credentials: 'include' });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
    throw new ApiError('无法连接服务器，请检查网络后重试', 0);
  }
  let data: any = null;
  const text = await response.text();
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (response.status === 401 && path !== '/api/auth/login') unauthorizedHandler?.();
  if (!response.ok) {
    throw new ApiError(extractErrorMessage(data, response.status), response.status);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: any, signal?: AbortSignal) => request<T>(path, { method: 'POST', body, signal }),
  patch: <T>(path: string, body?: any) => request<T>(path, { method: 'PATCH', body }),
  put: <T>(path: string, body?: any) => request<T>(path, { method: 'PUT', body }),
  delete: <T>(path: string, body?: any) => request<T>(path, { method: 'DELETE', body }),
};

export const authApi = {
  site: () => api.get<SiteInfo>('/api/site'),
  login: (email: string, password: string) => api.post<{ user: User; csrfToken: string; sessionId: number }>('/api/auth/login', { email, password }),
  register: (email: string, name: string, password: string) => api.post<{ user: User; csrfToken: string; sessionId: number }>('/api/auth/register', { email, name, password }),
  me: () => api.get<{ user: User; csrfToken: string; sessionId: number }>('/api/auth/me'),
  logout: () => api.post<{ ok: boolean }>('/api/auth/logout', {}),
};

export const accountApi = {
  overview: () => api.get<AccountOverview>('/api/account/overview'),
  updateProfile: (name: string) => api.patch<{ user: User }>('/api/account/profile', { name }),
  changePassword: (currentPassword: string, newPassword: string, logoutOtherSessions: boolean) =>
    api.post<{ ok: boolean; revokedOtherSessions: number }>('/api/account/password', { currentPassword, newPassword, logoutOtherSessions }),
  sessions: () => api.get<{ items: { id: number; current: boolean; ipAddress: string; userAgent: string; createdAt: string; lastSeenAt: string; expiresAt: string }[] }>('/api/account/sessions'),
  revokeSession: (id: number) => api.delete<{ ok: boolean }>(`/api/account/sessions/${id}`),
  revokeOthers: () => api.post<{ ok: boolean; revoked: number }>('/api/account/sessions/revoke-others', {}),
  deleteAccount: (password: string) => api.delete<{ ok: boolean }>('/api/account', { password }),
};

export const catalogApi = {
  get: () => api.get<{ providers: ProviderDef[]; maxUploadMb?: number }>('/api/catalog'),
};

export const jobsApi = {
  list: (params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)); });
    return api.get<{ total: number; page: number; pageSize: number; items: Job[] }>(`/api/jobs?${qs.toString()}`);
  },
  create: (form: FormData) => api.post<{ job: Job }>('/api/jobs', form),
  get: (id: string) => api.get<{ job: Job }>(`/api/jobs/${id}`),
  result: (id: string) => api.get<JobResult>(`/api/jobs/${id}/result`),
  retry: (id: string) => api.post<{ job: Job }>(`/api/jobs/${id}/retry`, {}),
  exportWord: (id: string) => api.post<{ job: Job }>(`/api/jobs/${id}/export-word`, {}),
  cancel: (id: string) => api.post<{ job: Job }>(`/api/jobs/${id}/cancel`, {}),
  remove: (id: string) => api.delete<{ ok: boolean }>(`/api/jobs/${id}`),
};

export const pdfApi = {
  inspect: (file: File, signal?: AbortSignal) => {
    const form = new FormData(); form.set('file', file);
    return api.post<PdfInspectResult>('/api/pdf/inspect', form, signal);
  },
  createJob: (operation: string, options: Record<string, unknown>, files: File[]) => {
    const form = new FormData();
    form.set('operation', operation);
    form.set('options', JSON.stringify(options));
    files.forEach((file) => form.append('files', file));
    return api.post<{ job: Job }>('/api/pdf/jobs', form);
  },
};

export const adminApi = {
  overview: () => api.get<AdminOverview>('/api/admin/overview'),
  quotas: (refresh = false) => api.get<QuotaSnapshot>(`/api/admin/quotas?refresh=${refresh ? 'true' : 'false'}`),
  createUser: (payload: { email: string; name: string; password: string; role: 'user' | 'admin'; isActive: boolean }) => api.post<{ user: User }>('/api/admin/users', payload),
  users: (params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)); });
    return api.get<{ total: number; page: number; pageSize: number; items: (User & { jobCount: number; succeededCount: number })[] }>(`/api/admin/users?${qs.toString()}`);
  },
  updateUser: (id: number, payload: { isActive?: boolean; role?: 'user' | 'admin' }) => api.patch<{ user: User }>(`/api/admin/users/${id}`, payload),
  resetUserPassword: (id: number, newPassword: string) => api.post<{ ok: boolean; revokedSessions: number }>(`/api/admin/users/${id}/reset-password`, { newPassword }),
  jobs: (params: Record<string, string | number | undefined>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)); });
    return api.get<{ total: number; page: number; pageSize: number; items: Job[] }>(`/api/admin/jobs?${qs.toString()}`);
  },
  providers: () => api.get<{ items: ProviderAdmin[] }>('/api/admin/providers'),
  updateProvider: (provider: string, payload: { enabled: boolean; baseUrl: string; apiKey?: string | null; clearApiKey?: boolean; disabledModels: string[]; manualDailyQuotaPages?: number }) =>
    api.put<{ provider: ProviderAdmin }>(`/api/admin/providers/${provider}`, payload),
  testProvider: (provider: string, baseUrl?: string, apiKey?: string) =>
    api.post<{ ok: boolean; message: string }>(`/api/admin/providers/${provider}/test`, { baseUrl, apiKey }),
  settings: () => api.get<{ settings: AdminSettings }>('/api/admin/settings'),
  updateSettings: (payload: { siteName: string; siteTagline: string; allowRegistration: boolean; maxUploadMb: number }) =>
    api.put<{ settings: AdminSettings }>('/api/admin/settings', payload),
  audit: (page = 1, pageSize = 30) => api.get<{ total: number; page: number; pageSize: number; items: AuditLogItem[] }>(`/api/admin/audit?page=${page}&page_size=${pageSize}`),
};
