import { request } from "@/api/client";

export type BrowserKind = "auto" | "fingerprint-chromium" | "chrome" | "edge" | "firefox";
export type ProxyMode = "service" | "custom" | "direct";
export type BrowserPublishPlatform = "youtube" | "tiktok" | "instagram";

export interface BrowserProfileRuntime {
  profile_id: number;
  running: boolean;
  pid: number;
  browser: string;
  cdp_port: number;
  cdp_local_url: string;
  local_proxy_port: number;
  fingerprint_seed: number;
  timezone: string;
  locale: string;
  headless: boolean;
  exit_ip: string;
  exit_country: string;
  exit_tz: string;
  started_at: number;
  profile_dir: string;
  supports_screen: boolean;
}

export interface BrowserProfile {
  id: number;
  name: string;
  account_id: number | null;
  browser: BrowserKind;
  cdp_port: number;
  proxy_mode: ProxyMode;
  proxy_configured: boolean;
  proxy_display: string;
  fingerprint_seed: number;
  timezone: string;
  locale: string;
  headless: boolean;
  notes: string;
  last_exit_ip: string;
  last_exit_country: string;
  last_exit_tz: string;
  strict_ip_guard: boolean;
  pinned_exit_ip: string;
  pinned_exit_country: string;
  autologin_enabled: boolean;
  autologin_login_hint: string;
  autologin_has_password: boolean;
  autologin_has_totp: boolean;
  daily_publish_limit: number;
  jitter_minutes: number;
  warmup_interval_hours: number;
  publishes_today: number;
  last_publish_at: string | null;
  warmed_at: string | null;
  created_at: string;
  updated_at: string;
  running?: boolean;
  runtime?: BrowserProfileRuntime | null;
}

export interface BrowserProfilesResponse {
  daemon: {
    ok: boolean;
    error: string;
    url: string;
    browsers: Record<string, string>;
  };
  profiles: BrowserProfile[];
}

export interface BrowserProfileCreate {
  name: string;
  account_id?: number | null;
  browser?: BrowserKind;
  cdp_port?: number | null;
  proxy_mode?: ProxyMode;
  proxy_url?: string;
  timezone?: string;
  locale?: string;
  headless?: boolean;
  notes?: string;
  strict_ip_guard?: boolean;
  daily_publish_limit?: number;
  jitter_minutes?: number;
  warmup_interval_hours?: number;
  auto_switch_method?: boolean;
}

export interface BrowserProfileCredentials {
  login?: string;
  password?: string;
  totp_secret?: string;
  enabled?: boolean;
  clear?: boolean;
}

export interface BrowserPublishJob {
  id: number;
  profile_id: number;
  daemon_job_id: string;
  platform: BrowserPublishPlatform;
  source_kind: string;
  source_id: string;
  video_name: string;
  title: string;
  description: string;
  visibility: string;
  draft_only: boolean;
  status: "queued" | "running" | "needs_human" | "done" | "failed" | "cancelled";
  step: string;
  human_reason: string;
  published_url: string;
  error: string;
  created_at: string;
  updated_at: string;
}

export interface BrowserPublishBody {
  platform: BrowserPublishPlatform;
  variant_id?: number | null;
  clip_id?: number | null;
  host_path?: string;
  title?: string;
  description?: string;
  visibility?: "public" | "unlisted" | "private";
  draft_only?: boolean;
}

export const browserProfilesApi = {
  list: () => request<BrowserProfilesResponse>("/api/browser-profiles"),
  create: (body: BrowserProfileCreate) => request<BrowserProfile>("/api/browser-profiles", { method: "POST", body }),
  patch: (id: number, body: Partial<BrowserProfileCreate>) =>
    request<BrowserProfile>(`/api/browser-profiles/${id}`, { method: "PATCH", body }),
  remove: (id: number, wipeData = false) =>
    request<{ ok: boolean; deleted: number }>(`/api/browser-profiles/${id}?wipe_data=${wipeData}`, { method: "DELETE" }),
  start: (id: number, body: { start_url?: string; verify_proxy?: boolean; headless?: boolean } = {}) =>
    request<BrowserProfile>(`/api/browser-profiles/${id}/start`, { method: "POST", body }),
  stop: (id: number) => request<BrowserProfile>(`/api/browser-profiles/${id}/stop`, { method: "POST" }),
  warmup: (id: number, body: { urls?: string[]; dwell_sec?: number } = {}) =>
    request<{ ok: boolean; cookie_count: number; visited: { url: string; ok: boolean }[]; profile: BrowserProfile }>(
      `/api/browser-profiles/${id}/warmup`,
      { method: "POST", body },
    ),
  confirmIp: (id: number, body: { exit_ip?: string; exit_country?: string } = {}) =>
    request<BrowserProfile>(`/api/browser-profiles/${id}/confirm-ip`, { method: "POST", body }),
  setCredentials: (id: number, body: BrowserProfileCredentials) =>
    request<BrowserProfile>(`/api/browser-profiles/${id}/credentials`, { method: "PUT", body }),
  publish: (id: number, body: BrowserPublishBody) =>
    request<{ ok: boolean; job: BrowserPublishJob }>(`/api/browser-profiles/${id}/publish`, { method: "POST", body }),
  listPublishJobs: () => request<{ jobs: BrowserPublishJob[] }>("/api/browser-profiles/publish-jobs"),
  resumePublishJob: (jobId: number) =>
    request<{ ok: boolean; job: BrowserPublishJob }>(`/api/browser-profiles/publish-jobs/${jobId}/resume`, { method: "POST" }),
  cancelPublishJob: (jobId: number) =>
    request<{ ok: boolean; job: BrowserPublishJob }>(`/api/browser-profiles/publish-jobs/${jobId}/cancel`, { method: "POST" }),
};
