import { api } from "@/api/client";
import type { Account } from "@/api/types";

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
  remove:(id: number | string) => api.del<{ deleted: boolean }>(`/api/accounts/${id}`),
};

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
  saveYouTube: (body: { client_id?: string; client_secret?: string; clear?: boolean }) =>
    api.put<OfficialApiStatus>("/api/settings/official-api/youtube", body),
  saveTikTok: (body: { client_key?: string; client_secret?: string; clear?: boolean }) =>
    api.put<OfficialApiStatus>("/api/settings/official-api/tiktok", body),
  createAccount: (platform: "youtube" | "tiktok", label: string) =>
    api.post<Account>("/api/accounts/official", { platform, label }),
  start: (id: number, body: { use_method?: boolean; force_consent?: boolean }) =>
    api.post<{ auth_url: string; redirect_uri: string }>(`/api/accounts/${id}/oauth/start`, body),
  check: (id: number) => api.post<{ ok: boolean; message: string; account: Account }>(`/api/accounts/${id}/oauth/check`),
  disconnect: (id: number) => api.post<Account>(`/api/accounts/${id}/oauth/disconnect`),
  setMethod: (id: number, method: PublishMethod) =>
    api.put<Account>(`/api/accounts/${id}/publish-method`, { method }),
  setAiLabel: (id: number, enabled: boolean) => api.put<Account>(`/api/accounts/${id}/ai-label`, { enabled }),
};
