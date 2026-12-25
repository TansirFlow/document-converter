export interface User {
  id: number;
  email: string;
  name: string;
  role: 'admin' | 'user';
  isAdmin: boolean;
  isActive: boolean;
  createdAt: string;
  lastLoginAt?: string | null;
}

export interface OptionChoice { value: string; label: string }
export interface ModelOption {
  key: string; label: string; type: 'boolean' | 'select' | 'multi_select' | 'number' | 'text';
  default: unknown; help?: string; choices?: OptionChoice[]; min?: number; max?: number; step?: number;
  modes?: string[]; advanced?: boolean; placeholder?: string;
}
export interface ModelDef {
  id: string; name: string; tag?: string; description: string; extensions: string[]; options: ModelOption[];
  disabled?: boolean; available?: boolean; unavailableReason?: string;
}
export interface FeatureDef {
  id: string; name: string; tag?: string; description: string; requires_token?: boolean; input_modes: string[];
  max_file_mb: number; max_pages?: number; output_formats: string[]; models: ModelDef[];
}
export interface ProviderDef {
  id: string; name: string; eyebrow: string; description: string; accent: string; enabled?: boolean; hasKey?: boolean; features: FeatureDef[];
}
export interface Job {
  id: string; taskType: string; provider: 'mineru' | 'paddle' | 'local'; feature: string; model: string; inputMode: 'upload' | 'url';
  originalFilename?: string | null; sourceUrl?: string | null; fileSize: number; pageCount?: number | null;
  status: 'queued' | 'submitting' | 'processing' | 'succeeded' | 'failed' | 'cancelled';
  progress: number; progressMessage: string; errorMessage?: string | null; cancelRequested: boolean;
  createdAt: string; submittedAt?: string | null; completedAt?: string | null; durationMs?: number | null;
  resultSummary: Record<string, unknown>; isActive: boolean; downloads: { format: string; label: string; filename?: string; size?: number; pageCount?: number }[];
  user?: { id: number; email: string; name: string };
}
export interface ResultArtifact { label: string; path: string; url: string; type: string; page?: number }
export interface ResultPage {
  index: number; markdown: string; plain_text?: string; artifacts?: ResultArtifact[]; text_count?: number; average_score?: number | null;
}
export interface JobResult {
  version: number; provider: string; feature: string; model: string; pages: ResultPage[]; artifacts: ResultArtifact[]; meta: Record<string, unknown>;
}
export interface SiteInfo {
  siteName: string; tagline: string; allowRegistration: boolean; providers: { id: string; name: string; description: string }[];
}
export interface AccountOverview {
  user: User; stats: { totalJobs: number; succeeded: number; failed: number; active: number; successRate: number }; recentJobs: Job[];
}
export interface ProviderAdmin {
  provider: string; name: string; eyebrow: string; description: string; enabled: boolean; baseUrl: string; hasKey: boolean; maskedKey: string; disabledModels: string[]; manualDailyQuotaPages?: number | null;
  models: { key: string; provider: string; featureId: string; featureName: string; requiresToken: boolean; modelId: string; modelName: string; disabled: boolean }[];
  updatedAt?: string;
}
export interface AdminOverview {
  users: { total: number; active: number; new7d: number };
  jobs: { totalJobs: number; succeeded: number; failed: number; cancelled: number; active: number; jobsToday: number; successRate: number };
  pagesProcessed: number; averageDurationMs: number; storageBytes: number;
  providerSummary: { provider: string; name: string; total: number; succeeded: number; successRate: number }[];
  modelBreakdown: { provider: string; feature: string; model: string; status: string; count: number }[];
  timeline: { date: string; total: number; succeeded: number; failed: number }[];
  recentJobs: Job[]; recentUsers: (User & { jobCount: number })[];
}

export interface ProviderQuotaItem {
  provider: string; name: string; source: string; status: 'ok' | 'manual' | 'unsupported' | 'unconfigured' | 'error'; message: string;
  cached?: boolean; externalUrl?: string;
  official: {
    dailyUsed: number; dailyRemaining: number; dailyTotal: number;
    dailyFileUsed: number; dailyFileLimit: number; totalUsed: number;
    isPro: boolean; versions: Record<string, string>; overQuota: boolean; overQuotaPages: number;
  } | null;
  manual?: {
    dailyTotal: number; siteTodayUsed: number; siteTodayRemaining: number; siteUsagePercent: number;
  } | null;
  local: { totalJobs: number; todayJobs: number; totalPages: number; todayPages: number };
  checkedAt: string;
}
export interface QuotaSnapshot {
  items: ProviderQuotaItem[]; cacheTtlSeconds: number; checkedAt: string;
}

export interface AuditLogItem {
  id: number;
  actorUserId?: number | null;
  actorEmail?: string | null;
  actorName?: string | null;
  action: string;
  targetType: string;
  targetId: string;
  detail?: Record<string, unknown>;
  ipAddress: string;
  createdAt: string;
}

export interface AdminSettings {
  siteName: string;
  siteTagline: string;
  allowRegistration: boolean;
  maxUploadMb: number;
  serverMaxUploadMb?: number;
}

export interface PdfPageInfo {
  index: number; widthPt: number; heightPt: number; widthMm: number; heightMm: number; rotation: number;
}
export interface PdfInspectResult {
  previewId: string; previewExpiresAt: string; filename: string; size: number; pageCount: number; pages: PdfPageInfo[];
}
