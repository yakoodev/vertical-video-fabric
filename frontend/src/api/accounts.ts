import { api } from "@/api/client";
import type { Account, AccountHealth, BrowserFrame, BrowserInputEvent, BrowserLoginStatus } from "@/api/types";

export interface AccountCreate {
  platform: string;
  label: string;
  cookie: string;
  proxy_url?: string;
  /** Убрать прокси у аккаунта (пустой proxy_url прежний прокси оставляет). */
  clear_proxy?: boolean;
}

export const accountsApi = {
  list: () => api.get<Account[]>("/api/accounts"),
  create: (body: AccountCreate) => api.post<Account>("/api/accounts", body),
  /** Только прокси, без повторной вставки cookie; пустая строка убирает прокси. */
  setProxy: (id: number, proxy_url: string) => api.put<Account>(`/api/accounts/${id}/proxy`, { proxy_url }),
  /** Канал YouTube для загрузки (UC… или @ник); пустая строка — канал по умолчанию у входа. */
  setChannel: (id: number, channel: string) => api.put<Account>(`/api/accounts/${id}/channel`, { channel }),
  /** Браузер аккаунта держит вход: true/false; null — по умолчанию (включён, если у аккаунта свой прокси). */
  setKeepalive: (id: number, enabled: boolean | null) =>
    api.put<Account>(`/api/accounts/${id}/keepalive`, { enabled }),
  /** YouTube по cookie: продлевать вход Google (RotateCookies) раз в ~10 мин; null — по умолчанию (включено). */
  setGoogleRotation: (id: number, enabled: boolean | null) =>
    api.put<Account>(`/api/accounts/${id}/google-rotation`, { enabled }),
  remove:(id: number | string) => api.del<{ deleted: boolean }>(`/api/accounts/${id}`),
  /** Здоровье входа всех аккаунтов: способ, адрес выхода, удачный вход, ротация, предупреждения. */
  health: () => api.get<AccountHealth[]>("/api/accounts/session-health"),
  /** Без своего прокси: '' — не ходить, global — общий прокси сервиса, direct — адрес сервера; пояс, язык, Studio. */
  setSession: (id: number, body: SessionSettingsBody) =>
    api.put<AccountHealth>(`/api/accounts/${id}/session-settings`, body),
  checkProxy: (id: number) => api.post<AccountHealth>(`/api/accounts/${id}/proxy-check`),
  /** «Войти в браузере сервиса»: окно Chromium через прокси аккаунта, владелец входит сам. */
  browserLogin: {
    start: (id: number) => api.post<BrowserLoginStatus>(`/api/accounts/${id}/browser-login`, { check_ip: true }),
    create: (body: { platform: string; label: string; proxy_url?: string }) =>
      api.post<{ account: Account; login: BrowserLoginStatus }>("/api/accounts/browser", body),
    status: (id: number) => api.get<BrowserLoginStatus>(`/api/accounts/${id}/browser-login`),
    frame: (id: number, after: number) =>
      api.get<BrowserFrame>(`/api/accounts/${id}/browser-login/frame?after=${after}&wait=2`),
    input: (id: number, events: BrowserInputEvent[]) =>
      api.post<{ sent: number }>(`/api/accounts/${id}/browser-login/input`, { events }),
    finish: (id: number) =>
      api.post<BrowserLoginStatus & { saved: boolean; error?: string }>(`/api/accounts/${id}/browser-login/finish`),
    cancel: (id: number) => api.del<BrowserLoginStatus>(`/api/accounts/${id}/browser-login`),
  },
};

export interface SessionSettingsBody {
  proxy_policy?: "" | "global" | "direct";
  browser_tz?: string;
  browser_locale?: string;
  studio_skip?: boolean;
}

/** Официальные API площадок (app/official_api.py): ключи приложения владельца — секреты обратно не приходят. */
export interface OfficialPlatformStatus {
  configured: boolean;
  secret_set: boolean;
  client_id?: string;
  client_key?: string;
  /** Адрес возврата, который нужно зарегистрировать у площадки. */
  redirect_uri: string;
  /** Тот же адрес для локального запуска (если сервис открыт не по публичному адресу). */
  redirect_uri_local: string;
  terms_url?: string;
  privacy_url?: string;
  /** YouTube: web — адрес возврата сервиса; desktop — личный режим Google (адрес вставляют руками). */
  client_type?: "web" | "desktop";
  /** YouTube, личный режим: куда Google вернёт после «Разрешить» (страница не откроется — так задумано). */
  desktop_redirect_uri?: string;
  personal_url?: string;
  personal_deep_link?: string;
  api_library?: { name: string; url: string }[];
}

export interface OfficialApiStatus {
  public_url: string;
  youtube: OfficialPlatformStatus;
  tiktok: OfficialPlatformStatus;
}

export type PublishMethod = "cookies" | "api" | "inbox";

export const officialApi = {
  status: () => api.get<OfficialApiStatus>("/api/settings/official-api"),
  savePublicUrl: (public_url: string) => api.put<OfficialApiStatus>("/api/settings/official-api", { public_url }),
  saveYouTube: (body: {
    client_id?: string;
    client_secret?: string;
    client_json?: string;
    client_type?: "web" | "desktop";
    clear?: boolean;
  }) => api.put<OfficialApiStatus>("/api/settings/official-api/youtube", body),
  saveTikTok: (body: { client_key?: string; client_secret?: string; clear?: boolean }) =>
    api.put<OfficialApiStatus>("/api/settings/official-api/tiktok", body),
  createAccount: (platform: "youtube" | "tiktok", label: string) =>
    api.post<Account>("/api/accounts/official", { platform, label }),
  start: (id: number, body: { use_method?: boolean; force_consent?: boolean }) =>
    api.post<{ auth_url: string; redirect_uri: string; mode?: "web" | "desktop" }>(
      `/api/accounts/${id}/oauth/start`,
      body,
    ),
  /** Личный режим Google: адрес из строки браузера после «Разрешить» → токены и канал. */
  finishDesktop: (url: string) =>
    api.post<{ ok: boolean; message: string; account: Account }>("/api/oauth/youtube/desktop", { url }),
  check: (id: number) => api.post<{ ok: boolean; message: string; account: Account }>(`/api/accounts/${id}/oauth/check`),
  disconnect: (id: number) => api.post<Account>(`/api/accounts/${id}/oauth/disconnect`),
  setMethod: (id: number, method: PublishMethod) =>
    api.put<Account>(`/api/accounts/${id}/publish-method`, { method }),
  setAiLabel: (id: number, enabled: boolean) => api.put<Account>(`/api/accounts/${id}/ai-label`, { enabled }),
};
