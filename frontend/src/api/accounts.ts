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
