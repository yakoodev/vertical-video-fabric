import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { officialApi, type OfficialApiStatus, type OfficialPlatformStatus, type PublishMethod } from "@/api/accounts";
import { qk } from "@/api/keys";
import type { Account } from "@/api/types";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";
import { DesktopPastePanel, YouTubeClientSetup } from "@/pages/settings/OfficialApiPersonal";

const OFFICIAL_KEY = ["official-api"] as const;

function errText(e: unknown, fallback: string) {
  return e instanceof ApiError ? e.message : fallback;
}

/** Адрес, который владелец копирует в консоль Google / TikTok. */
function CopyLine({ label, value }: { label: string; value: string }) {
  const toast = useToast();
  if (!value) return null;
  return (
    <div className="field">
      <span>{label}</span>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        <code style={{ flex: 1, minWidth: 200, wordBreak: "break-all", fontSize: 13 }}>{value}</code>
        <button
          className="btn ghost sm"
          onClick={() =>
            navigator.clipboard
              .writeText(value)
              .then(() => toast.success("Скопировано"))
              .catch(() => toast.error("Не удалось скопировать"))
          }
        >
          Копировать
        </button>
      </div>
    </div>
  );
}

/** Ключи приложения одной площадки: поля пустые — секрет обратно не показываем, пусто при сохранении — прежний. */
function KeysForm({
  platform,
  status,
}: {
  platform: "youtube" | "tiktok";
  status: OfficialPlatformStatus;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [ident, setIdent] = useState("");
  const [secret, setSecret] = useState("");
  const youtube = platform === "youtube";
  const save = useMutation({
    mutationFn: (clear: boolean) =>
      youtube
        ? officialApi.saveYouTube(clear ? { clear } : { client_id: ident.trim(), client_secret: secret.trim() })
        : officialApi.saveTikTok(clear ? { clear } : { client_key: ident.trim(), client_secret: secret.trim() }),
    onSuccess: (data: OfficialApiStatus, clear) => {
      toast.success(clear ? "Ключи удалены" : "Ключи сохранены");
      setIdent("");
      setSecret("");
      qc.setQueryData(OFFICIAL_KEY, data);
    },
    onError: (e) => toast.error(errText(e, "Не удалось сохранить ключи")),
  });
  const shown = youtube ? status.client_id : status.client_key;
  // Личный режим Google: адрес возврата — loopback своего компьютера, регистрировать его не нужно.
  const desktop = youtube && status.client_type === "desktop";
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <div className="muted" style={{ fontSize: 13 }}>
        {status.configured ? `Ключи заданы: ${shown} · секрет сохранён` : "Ключи ещё не заданы"}
      </div>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span>{youtube ? "Client ID" : "Client key"}</span>
          <input
            className="input"
            value={ident}
            onChange={(e) => setIdent(e.target.value)}
            placeholder={status.configured ? "пусто — оставить прежний" : youtube ? "…apps.googleusercontent.com" : ""}
            autoComplete="off"
          />
        </label>
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span>Client secret</span>
          <input
            className="input"
            type="password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            placeholder={status.secret_set ? "пусто — оставить прежний" : ""}
            autoComplete="new-password"
          />
        </label>
      </div>
      {desktop ? null : (
        <>
          <CopyLine label="Адрес возврата (Redirect URI) — зарегистрируйте его у площадки" value={status.redirect_uri} />
          <CopyLine label="Для локального запуска" value={status.redirect_uri_local} />
        </>
      )}
      {status.terms_url ? <CopyLine label="Terms of Service URL" value={status.terms_url} /> : null}
      {status.privacy_url ? <CopyLine label="Privacy Policy URL" value={status.privacy_url} /> : null}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <button
          className="btn primary sm"
          disabled={save.isPending || (!ident.trim() && !secret.trim())}
          onClick={() => save.mutate(false)}
        >
          Сохранить ключи
        </button>
        {status.configured ? (
          <button className="btn ghost sm" disabled={save.isPending} onClick={() => save.mutate(true)}>
            Удалить ключи
          </button>
        ) : null}
      </div>
    </div>
  );
}

/** «Публикации → Аккаунты»: ключи официальных API (YouTube Data API, TikTok «во входящие») и аккаунт без cookie. */
export function OfficialApiSettings() {
  const qc = useQueryClient();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const query = useQuery({ queryKey: OFFICIAL_KEY, queryFn: officialApi.status });
  const [publicUrl, setPublicUrl] = useState("");
  const [newPlatform, setNewPlatform] = useState<"youtube" | "tiktok">("youtube");
  const [newLabel, setNewLabel] = useState("");

  // Возврат с площадки после «Подключить»: итог тостом, параметры из адреса убрать.
  useEffect(() => {
    const status = params.get("oauth_status");
    if (!status) return;
    const message = params.get("oauth_message") ?? "";
    if (status === "ok") toast.success(message || "Подключено");
    else toast.error(message || "Подключить не удалось");
    const next = new URLSearchParams(params);
    ["oauth", "oauth_status", "oauth_message", "account"].forEach((k) => next.delete(k));
    setParams(next, { replace: true });
    qc.invalidateQueries({ queryKey: qk.accounts });
  }, [params, setParams, toast, qc]);

  const saveUrl = useMutation({
    mutationFn: (value: string) => officialApi.savePublicUrl(value),
    onSuccess: (data) => {
      toast.success("Адрес сохранён");
      setPublicUrl("");
      qc.setQueryData(OFFICIAL_KEY, data);
    },
    onError: (e) => toast.error(errText(e, "Не удалось сохранить адрес")),
  });
  const create = useMutation({
    mutationFn: () => officialApi.createAccount(newPlatform, newLabel.trim()),
    onSuccess: () => {
      toast.success("Аккаунт добавлен — теперь нажмите «Подключить» у него");
      setNewLabel("");
      qc.invalidateQueries({ queryKey: qk.accounts });
    },
    onError: (e) => toast.error(errText(e, "Не удалось добавить аккаунт")),
  });

  if (!query.data) return null;
  const data = query.data;
  return (
    <details className="panel" style={{ display: "grid", gap: 12, maxWidth: 760 }}>
      <summary style={{ cursor: "pointer" }}>
        <strong>Официальные API площадок</strong>{" "}
        <span className="muted" style={{ fontSize: 13 }}>
          — YouTube Data API и TikTok «во входящие»; cookie-способ остаётся и выбирается у аккаунта
        </span>
      </summary>
      <div style={{ display: "grid", gap: 18, marginTop: 12 }}>
        <section style={{ display: "grid", gap: 8 }}>
          <strong>YouTube API (официальный)</strong>
          <span className="muted" style={{ fontSize: 13 }}>
            Проще всего — личный режим Google (ключ «для компьютера»). Веб-ключ — OAuth client типа «Web
            application». Пошагово: docs/official-publishing.md
          </span>
          <YouTubeClientSetup status={data.youtube} />
          <span className="muted" style={{ fontSize: 13 }}>…или впишите Client ID и секрет руками:</span>
          <KeysForm platform="youtube" status={data.youtube} />
        </section>
        <section style={{ display: "grid", gap: 8 }}>
          <strong>TikTok API (официальный, во входящие)</strong>
          <span className="muted" style={{ fontSize: 13 }}>
            Ролик приходит черновиком в приложение TikTok — опубликовать нужно самому в течение 24 часов, не больше 5
            черновиков за сутки. Подпись придёт в Telegram.
          </span>
          <KeysForm platform="tiktok" status={data.tiktok} />
        </section>
        <section style={{ display: "grid", gap: 8 }}>
          <strong>Адрес сервиса</strong>
          <span className="muted" style={{ fontSize: 13 }}>
            Сейчас: {data.public_url}. Из него собирается адрес возврата.
          </span>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: 1, minWidth: 200 }}
              value={publicUrl}
              onChange={(e) => setPublicUrl(e.target.value)}
              placeholder="https://your-domain.example"
            />
            <button
              className="btn sm"
              disabled={saveUrl.isPending || !publicUrl.trim()}
              onClick={() => saveUrl.mutate(publicUrl.trim())}
            >
              Сохранить адрес
            </button>
          </div>
        </section>
        <section style={{ display: "grid", gap: 8 }}>
          <strong>Аккаунт только для API (без cookie)</strong>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <select
              className="input"
              style={{ width: 130 }}
              value={newPlatform}
              onChange={(e) => setNewPlatform(e.target.value as "youtube" | "tiktok")}
            >
              <option value="youtube">youtube</option>
              <option value="tiktok">tiktok</option>
            </select>
            <input
              className="input"
              style={{ flex: 1, minWidth: 160 }}
              value={newLabel}
              onChange={(e) => setNewLabel(e.target.value)}
              placeholder="метка, например main-api"
            />
            <button
              className="btn sm"
              disabled={create.isPending || !newLabel.trim()}
              onClick={() => create.mutate()}
            >
              Добавить
            </button>
          </div>
        </section>
      </div>
    </details>
  );
}

const STATE_TEXT: Record<string, string> = {
  ok: "API подключён",
  revoked: "API отключён — переподключите",
  error: "последняя попытка не удалась",
};

/** У карточки аккаунта: способ публикации и вход через официальный API. */
export function AccountOfficialRow({ account }: { account: Account }) {
  const qc = useQueryClient();
  const toast = useToast();
  const youtube = account.platform === "youtube";
  const official: PublishMethod = youtube ? "api" : "inbox";
  const method = (account.publish_method === official ? official : "cookies") as PublishMethod;
  const [useAfter, setUseAfter] = useState(!account.has_required_cookies);
  // Личный режим Google: окно согласия отдельно, адрес после «Разрешить» владелец вставляет сам.
  const [desktopUrl, setDesktopUrl] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: qk.accounts });

  const start = useMutation({
    mutationFn: (force: boolean) => officialApi.start(account.id, { use_method: useAfter, force_consent: force }),
    onSuccess: (res) => {
      if (res.mode === "desktop") setDesktopUrl(res.auth_url);
      else window.location.assign(res.auth_url);
    },
    onError: (e) => toast.error(errText(e, "Не удалось начать вход")),
  });
  const setMethod = useMutation({
    mutationFn: (m: PublishMethod) => officialApi.setMethod(account.id, m),
    onSuccess: (acc) => {
      toast.success(acc.publish_method === official ? "Публикация через официальный API" : "Публикация по cookie");
      refresh();
    },
    onError: (e) => toast.error(errText(e, "Не удалось сменить способ")),
  });
  const check = useMutation({
    mutationFn: () => officialApi.check(account.id),
    onSuccess: (res) => {
      if (res.ok) toast.success(res.message);
      else toast.error(res.message);
      refresh();
    },
    onError: (e) => toast.error(errText(e, "Проверка не удалась")),
  });
  const disconnect = useMutation({
    mutationFn: () => officialApi.disconnect(account.id),
    onSuccess: () => {
      toast.success("Токен забыт. Доступ в Google/TikTok можно отозвать в их настройках");
      refresh();
    },
    onError: (e) => toast.error(errText(e, "Не удалось отключить")),
  });
  const aiLabel = useMutation({
    mutationFn: (enabled: boolean) => officialApi.setAiLabel(account.id, enabled),
    onSuccess: refresh,
    onError: (e) => toast.error(errText(e, "Не удалось сохранить")),
  });

  const state = account.oauth_state ?? "";
  const connected = Boolean(account.oauth_connected);
  const hadToken = connected || state === "revoked";
  const busy = start.isPending || setMethod.isPending || check.isPending || disconnect.isPending;
  return (
    <div className="muted" style={{ fontSize: 13, display: "grid", gap: 6, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
      <label className="field">
        <span>Способ публикации</span>
        <select
          className="input"
          value={method}
          disabled={busy}
          onChange={(e) => setMethod.mutate(e.target.value as PublishMethod)}
        >
          <option value="cookies">cookie (как раньше)</option>
          <option value={official} disabled={!connected}>
            {youtube ? "YouTube Data API (официальный)" : "TikTok API: черновик во входящие"}
          </option>
        </select>
      </label>
      {state ? (
        <span style={state === "ok" ? undefined : { color: "var(--warn)" }} title={account.oauth_reason || undefined}>
          {STATE_TEXT[state] ?? state}
          {account.oauth_remote_name || account.oauth_remote_id
            ? ` · ${account.oauth_remote_name || account.oauth_remote_id}`
            : ""}
          {account.oauth_reason && state !== "ok" ? ` — ${account.oauth_reason}` : ""}
        </span>
      ) : null}
      {!hadToken ? (
        <label className="check">
          <input type="checkbox" checked={useAfter} onChange={(e) => setUseAfter(e.target.checked)} />
          <span>После подключения публиковать через API</span>
        </label>
      ) : null}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <button className="btn sm" disabled={busy} onClick={() => start.mutate(state === "revoked")}>
          {hadToken ? "Переподключить" : youtube ? "Подключить канал" : "Подключить TikTok (во входящие)"}
        </button>
        {connected ? (
          <>
            <button className="btn ghost sm" disabled={busy} onClick={() => check.mutate()}>
              Проверить
            </button>
            <button className="btn ghost sm" disabled={busy} onClick={() => disconnect.mutate()}>
              Отключить API
            </button>
          </>
        ) : null}
      </div>
      {desktopUrl ? (
        <DesktopPastePanel
          authUrl={desktopUrl}
          onDone={() => {
            setDesktopUrl("");
            refresh();
          }}
          onCancel={() => setDesktopUrl("")}
        />
      ) : null}
      {youtube && connected ? (
        <label className="check">
          <input
            type="checkbox"
            checked={Boolean(account.ai_label)}
            disabled={aiLabel.isPending}
            onChange={(e) => aiLabel.mutate(e.target.checked)}
          />
          <span>Помечать ролики как созданные ИИ (YouTube «изменённый или синтетический контент»)</span>
        </label>
      ) : null}
    </div>
  );
}
