import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { accountsApi, type AccountCreate } from "@/api/accounts";
import { qk } from "@/api/keys";
import type { Account } from "@/api/types";
import { ApiError } from "@/api/client";
import { useDeleteMutation } from "@/hooks/useDeleteMutation";
import { useToast } from "@/components/Toast";
import { Badge, ErrorState, Loading } from "@/components/ui";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { AccountSessionPanel, BrowserLoginDialog } from "@/pages/settings/AccountSession";
import { BrowserProfilesPanel } from "@/pages/settings/BrowserProfilesPanel";
import { AccountOfficialRow, OfficialApiSettings } from "@/pages/settings/OfficialApiSettings";
import { YouTubeCookieGuide } from "@/pages/settings/OfficialApiPersonal";

/** Свёртка расширенных полей карточки аккаунта в FABRIC 2.0 (авто-раскрывается при проблемах входа/прокси). */
function AccountAdvancedFold({ uiV2, account, children }: { uiV2: boolean; account: Account; children: ReactNode }) {
  if (!uiV2) return <>{children}</>;
  const hasIssue =
    (!account.oauth_connected && !account.has_required_cookies) ||
    Boolean(account.missing_cookies) ||
    account.session_state === "needs_reauth" ||
    account.session_state === "captcha" ||
    account.gsession_state === "dead" ||
    account.gsession_state === "no_proxy";
  return (
    <details className="acc-v2-more" open={hasIssue}>
      <summary>{hasIssue ? "Настройки входа, канала и прокси (требует внимания)" : "Настройки входа, канала и прокси"}</summary>
      <div className="acc-v2-more-body">{children}</div>
    </details>
  );
}

export function AccountsSettings() {
  const qc = useQueryClient();
  const toast = useToast();
  const { uiV2 } = useWorkspacePrefs();
  const query = useQuery({ queryKey: qk.accounts, queryFn: accountsApi.list });
  // Здоровье входа (способ, адрес выхода, предупреждения): только владельцу; нет ответа — карточки как раньше.
  const health = useQuery({ queryKey: qk.accountHealth, queryFn: accountsApi.health, retry: false });
  const healthOf = (id: number) => health.data?.find((h) => h.account_id === id);
  const [login, setLogin] = useState<{ id: number; label: string } | null>(null);
  const [platform, setPlatform] = useState("youtube");
  const [label, setLabel] = useState("");
  const [proxy, setProxy] = useState("");
  const [cookie, setCookie] = useState("");
  const [clearProxy, setClearProxy] = useState(false);
  // Та же площадка и метка — это обновление cookie: пустой прокси прежний прокси не трогает.
  const existing = query.data?.find((a) => a.platform === platform && a.label === label.trim());

  const create = useMutation({
    mutationFn: (body: AccountCreate) => accountsApi.create(body),
    onSuccess: () => {
      toast.success("Аккаунт сохранён");
      setLabel("");
      setProxy("");
      setCookie("");
      setClearProxy(false);
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить аккаунт"),
  });

  // Новый аккаунт без cookie: владелец сам входит в браузере сервиса через прокси аккаунта.
  const createInBrowser = useMutation({
    mutationFn: () =>
      accountsApi.browserLogin.create({ platform, label: label.trim(), proxy_url: proxy.trim() || undefined }),
    onSuccess: (out) => {
      setLogin({ id: out.account.id, label: out.account.label });
      setLabel("");
      setProxy("");
      qc.invalidateQueries({ queryKey: qk.accounts });
      qc.invalidateQueries({ queryKey: qk.accountHealth });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось открыть браузер сервиса"),
  });
  const startLogin = useMutation({
    mutationFn: (acc: { id: number; label: string }) => accountsApi.browserLogin.start(acc.id).then(() => acc),
    onSuccess: (acc) => setLogin(acc),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось открыть браузер сервиса"),
  });

  const del = useDeleteMutation<Account>({
    listKey: qk.accounts,
    mutationFn: accountsApi.remove,
    successMessage: () => "Аккаунт удалён",
  });

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <BrowserProfilesPanel accounts={query.data ?? []} />
      <OfficialApiSettings />
      <div className="panel" style={{ display: "grid", gap: 12, maxWidth: 640 }}>
        <strong>Добавить аккаунт</strong>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <label className="field" style={{ flex: 1, minWidth: 140 }}>
            <span>Платформа</span>
            <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value)}>
              <option value="youtube">youtube</option>
              <option value="tiktok">tiktok</option>
              <option value="instagram">instagram</option>
            </select>
          </label>
          <label className="field" style={{ flex: 2, minWidth: 180 }}>
            <span>Метка</span>
            <input className="input" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="main" />
          </label>
        </div>
        <label className="field">
          <span>Прокси (необязательно)</span>
          <input
            className="input"
            value={proxy}
            onChange={(e) => setProxy(e.target.value)}
            placeholder="http://user:pass@host:port"
          />
          {existing?.proxy_configured ? (
            <span className="muted" style={{ fontSize: 12 }}>
              Сейчас: {existing.proxy_display}. Пусто — прокси останется прежним.
            </span>
          ) : null}
        </label>
        {existing?.proxy_configured && !proxy.trim() ? (
          <label className="check">
            <input type="checkbox" checked={clearProxy} onChange={(e) => setClearProxy(e.target.checked)} />
            <span>Убрать прокси: публиковать с адреса сервера</span>
          </label>
        ) : null}
        <label className="field">
          <span>Cookies</span>
          <textarea
            className="input"
            rows={4}
            value={cookie}
            onChange={(e) => setCookie(e.target.value)}
            placeholder="Вставьте экспортированные cookies (Netscape или JSON)"
          />
        </label>
        {platform === "youtube" ? <YouTubeCookieGuide /> : null}
        <div>
          <button
            className="btn primary"
            disabled={create.isPending || !label.trim() || !cookie.trim()}
            onClick={() =>
              create.mutate({
                platform,
                label: label.trim(),
                cookie: cookie.trim(),
                proxy_url: proxy.trim() || undefined,
                clear_proxy: clearProxy && !proxy.trim() ? true : undefined,
              })
            }
          >
            {create.isPending ? "Сохранение…" : "Сохранить аккаунт"}
          </button>{" "}
          <button
            className="btn"
            disabled={createInBrowser.isPending || !label.trim() || Boolean(cookie.trim())}
            title="Без cookie: окно браузера сервиса через прокси аккаунта, входите сами"
            onClick={() => createInBrowser.mutate()}
          >
            {createInBrowser.isPending ? "Открываю…" : "…или войти в браузере сервиса"}
          </button>
        </div>
        <span className="muted" style={{ fontSize: 12 }}>
          Вход в браузере сервиса надёжнее cookie: тот же браузер, прокси и UA потом и загружают, и заходят. Нужен свой
          прокси аккаунта.
        </span>
      </div>

      {query.isLoading ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data?.length ? (
        <span className="muted">Аккаунтов пока нет</span>
      ) : (
        <div className="card-grid">
          {query.data.map((acc) => (
            <div key={acc.id} className="panel" style={{ display: "grid", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>
                  {acc.platform} · {acc.label}
                </strong>
                {acc.oauth_connected && (acc.publish_method === "api" || acc.publish_method === "inbox") ? (
                  <Badge status="ok">готов · API</Badge>
                ) : (
                  <Badge status={acc.has_required_cookies ? "ok" : "needs_reauth"}>
                    {acc.has_required_cookies ? "готов" : "re-auth"}
                  </Badge>
                )}
              </div>
              <div className="muted" style={{ fontSize: 13, display: "grid", gap: 3 }}>
                <span>cookies: {acc.cookie_count}</span>
                <span>прокси: {acc.proxy_display}</span>
                {acc.missing_cookies ? <span style={{ color: "var(--warn)" }}>не хватает: {acc.missing_cookies}</span> : null}
              </div>
              {healthOf(acc.id) ? (
                <AccountSessionPanel
                  health={healthOf(acc.id)!}
                  onLogin={() => startLogin.mutate({ id: acc.id, label: acc.label })}
                />
              ) : null}
              <AccountAdvancedFold uiV2={uiV2} account={acc}>
                {acc.platform === "youtube" || acc.platform === "tiktok" ? <AccountSessionRow account={acc} /> : null}
                {acc.platform === "youtube" ? <AccountChannelForm account={acc} /> : null}
                {acc.platform === "youtube" || acc.platform === "tiktok" ? <AccountOfficialRow account={acc} /> : null}
                <AccountProxyForm account={acc} />
                <div>
                  <button className="btn ghost sm" onClick={() => del.mutate(acc.id)}>
                    Удалить
                  </button>
                </div>
              </AccountAdvancedFold>
            </div>
          ))}
        </div>
      )}
      {login ? <BrowserLoginDialog accountId={login.id} label={login.label} onClose={() => setLogin(null)} /> : null}
    </div>
  );
}

const SESSION_TEXT: Record<string, string> = {
  ok: "вход живой",
  needs_reauth: "вылетел — обнови куки расширением или войди в браузере сервиса",
  captcha: "просит проверку (капча)",
  error: "проверка не удалась",
  suspect: "под вопросом — проверка раз ответила без входа, перепроверка через 5 мин",
};

const ROTATION_TEXT: Record<string, string> = {
  ok: "вход продлевается",
  warn: "вход под вопросом (Google не продлил или проверка без входа) — следим, перепроверка",
  error: "продление не удалось (сеть) — повтор",
  dead: "вход умер — сними новые куки в приватном окне",
  no_google: "в куках нет google.com — сними куки заново по подсказке у поля Cookies",
  no_proxy: "нет прокси аккаунта — продление не идёт",
};

/** Вход аккаунта: что увидела проверка сервиса и переключатель «держать вход».
 * TikTok — браузер сервиса, YouTube — без браузера (тем же клиентом, что загрузка). */
function AccountSessionRow({ account }: { account: Account }) {
  const qc = useQueryClient();
  const toast = useToast();
  const state = account.session_state ?? "";
  const viaBrowser = account.platform !== "youtube";
  const save = useMutation({
    mutationFn: (enabled: boolean) => accountsApi.setKeepalive(account.id, enabled),
    onSuccess: (acc) => {
      toast.success(acc.keepalive_on ? "Вход будет проверяться" : "Вход больше не проверяется");
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить"),
  });
  const bad = state === "needs_reauth" || state === "captcha";
  // YouTube по cookie: сервис раз в ~10 мин продлевает вход Google (RotateCookies).
  const rotation = useMutation({
    mutationFn: (enabled: boolean) => accountsApi.setGoogleRotation(account.id, enabled),
    onSuccess: (acc) => {
      toast.success(acc.gsession_on ? "Вход будет продлеваться" : "Продление выключено");
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить"),
  });
  const cookieYouTube = account.platform === "youtube" && (account.publish_method ?? "") !== "api";
  const rotationState = account.gsession_state ?? "";
  return (
    <div className="muted" style={{ fontSize: 13, display: "grid", gap: 4 }}>
      {state ? (
        <span style={bad ? { color: "var(--warn)" } : undefined} title={account.session_reason || undefined}>
          {SESSION_TEXT[state] ?? state}
          {account.session_checked_at ? ` · ${account.session_checked_at} UTC` : ""}
        </span>
      ) : null}
      <label className="check">
        <input
          type="checkbox"
          checked={Boolean(account.keepalive_on)}
          disabled={save.isPending}
          onChange={(e) => save.mutate(e.target.checked)}
        />
        <span>
          {viaBrowser
            ? "Держать вход живым (браузер сервиса заходит раз в 4–6 ч)"
            : "Держать вход живым (сервис проверяет вход раз в 4–6 ч, без браузера)"}
        </span>
      </label>
      {cookieYouTube ? (
        <>
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(account.gsession_on)}
              disabled={rotation.isPending}
              onChange={(e) => rotation.mutate(e.target.checked)}
            />
            <span>Продлевать вход Google каждые ~10 мин (через прокси аккаунта)</span>
          </label>
          {account.gsession_on && rotationState ? (
            <span
              style={rotationState === "ok" ? undefined : { color: "var(--warn)" }}
              title={account.gsession_reason || undefined}
            >
              {ROTATION_TEXT[rotationState] ?? rotationState}
              {account.gsession_at ? ` · ${account.gsession_at} UTC` : ""}
            </span>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

/** Канал YouTube: у одного входа Google их бывает несколько, без выбора ролик уходит на канал по умолчанию. */
function AccountChannelForm({ account }: { account: Account }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [value, setValue] = useState(account.handle ?? "");
  const current = account.handle ?? "";
  const save = useMutation({
    mutationFn: (channel: string) => accountsApi.setChannel(account.id, channel),
    onSuccess: (acc) => {
      toast.success(acc.handle ? "Канал сохранён" : "Канал по умолчанию");
      setValue(acc.handle ?? "");
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить канал"),
  });

  return (
    <div className="field">
      <span>Канал YouTube (UC… или @ник)</span>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <input
          className="input"
          style={{ flex: 1, minWidth: 160 }}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="пусто — канал по умолчанию"
          aria-label={`Канал YouTube для ${account.label}`}
        />
        <button
          className="btn sm"
          disabled={save.isPending || value.trim() === current}
          onClick={() => save.mutate(value.trim())}
        >
          Сохранить канал
        </button>
      </div>
    </div>
  );
}

/** Прокси у готового аккаунта: без повторной вставки cookie. */
function AccountProxyForm({ account }: { account: Account }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [value, setValue] = useState("");
  const save = useMutation({
    mutationFn: (proxyUrl: string) => accountsApi.setProxy(account.id, proxyUrl),
    onSuccess: (_acc, proxyUrl) => {
      toast.success(proxyUrl ? "Прокси сохранён" : "Прокси убран");
      setValue("");
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить прокси"),
  });

  return (
    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
      <input
        className="input"
        style={{ flex: 1, minWidth: 160 }}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="логин:пароль:хост:порт"
        aria-label={`Прокси для ${account.label}`}
      />
      <button className="btn sm" disabled={save.isPending || !value.trim()} onClick={() => save.mutate(value.trim())}>
        Сохранить прокси
      </button>
      {account.proxy_configured ? (
        <button className="btn ghost sm" disabled={save.isPending} onClick={() => save.mutate("")}>
          Убрать
        </button>
      ) : null}
    </div>
  );
}
