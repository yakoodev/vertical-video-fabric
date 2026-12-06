import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  browserProfilesApi,
  type BrowserKind,
  type BrowserProfile,
  type BrowserProfileCreate,
  type ProxyMode,
} from "@/api/browserProfiles";
import { ApiError } from "@/api/client";
import type { Account } from "@/api/types";
import { useToast } from "@/components/Toast";
import { Badge, Loading } from "@/components/ui";
import { BrowserPublishModal } from "@/pages/settings/BrowserPublishModal";
import { BrowserScreenModal } from "@/pages/settings/BrowserScreenModal";

const QK = ["browser-profiles"] as const;
const QK_JOBS = ["browser-publish-jobs"] as const;

export function BrowserProfilesPanel({ accounts }: { accounts: Account[] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const query = useQuery({
    queryKey: QK,
    queryFn: browserProfilesApi.list,
    refetchInterval: 10_000,
  });

  const [screenProfile, setScreenProfile] = useState<BrowserProfile | null>(null);
  const [publishProfile, setPublishProfile] = useState<BrowserProfile | null>(null);
  const jobsQuery = useQuery({
    queryKey: QK_JOBS,
    queryFn: browserProfilesApi.listPublishJobs,
    refetchInterval: 3_000,
  });

  const resumeJob = useMutation({
    mutationFn: (jobId: number) => browserProfilesApi.resumePublishJob(jobId),
    onSuccess: () => {
      toast.success("Скрипт публикации продолжен");
      qc.invalidateQueries({ queryKey: QK_JOBS });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось продолжить"),
  });

  const cancelJob = useMutation({
    mutationFn: (jobId: number) => browserProfilesApi.cancelPublishJob(jobId),
    onSuccess: () => {
      toast.success("Задача отменена");
      qc.invalidateQueries({ queryKey: QK_JOBS });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось отменить"),
  });
  const [name, setName] = useState("");
  const [accountId, setAccountId] = useState<string>("");
  const [browser, setBrowser] = useState<BrowserKind>("auto");
  const [proxyMode, setProxyMode] = useState<ProxyMode>("service");
  const [proxyUrl, setProxyUrl] = useState("");
  const [locale, setLocale] = useState("ru-RU");
  const [timezone, setTimezone] = useState("");
  const [cdpPort, setCdpPort] = useState("");
  const [headless, setHeadless] = useState(true);

  const create = useMutation({
    mutationFn: (body: BrowserProfileCreate) => browserProfilesApi.create(body),
    onSuccess: (p) => {
      toast.success(`Профиль «${p.name}» создан (порт CDP ${p.cdp_port})`);
      setName("");
      setProxyUrl("");
      setCdpPort("");
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось создать профиль"),
  });

  const start = useMutation({
    mutationFn: (p: BrowserProfile) => browserProfilesApi.start(p.id, { verify_proxy: true }),
    onSuccess: (p) => {
      toast.success(
        `Профиль «${p.name}» запущен (CDP :${p.cdp_port}${p.last_exit_ip ? ` · IP ${p.last_exit_ip}` : ""})`,
      );
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Ошибка запуска профиля"),
  });

  const stop = useMutation({
    mutationFn: (p: BrowserProfile) => browserProfilesApi.stop(p.id),
    onSuccess: (p) => {
      toast.success(`Профиль «${p.name}» остановлен`);
      if (screenProfile?.id === p.id) setScreenProfile(null);
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Ошибка остановки"),
  });

  const warmup = useMutation({
    mutationFn: (p: BrowserProfile) => browserProfilesApi.warmup(p.id),
    onSuccess: (res) => {
      const okCount = res.visited.filter((v) => v.ok).length;
      toast.success(`Прогрев готов: ${okCount}/${res.visited.length} сайтов, кук в профиле: ${res.cookie_count}`);
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Ошибка прогрева"),
  });

  const remove = useMutation({
    mutationFn: (p: BrowserProfile) => browserProfilesApi.remove(p.id, false),
    onSuccess: () => {
      toast.success("Профиль удалён");
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Ошибка удаления"),
  });

  const daemon = query.data?.daemon;
  const profiles = query.data?.profiles ?? [];
  const availableBrowsers = Object.keys(daemon?.browsers ?? {});

  return (
    <section className="card" style={{ display: "grid", gap: 12, padding: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <h3 style={{ margin: 0 }}>Профили браузера (Playwright / Антидетект)</h3>
          <div className="muted" style={{ fontSize: 13 }}>
            Постоянный профиль + свой CDP-порт + прокси с kill-switch + удалённый экран прямо здесь
          </div>
        </div>
        {daemon ? (
          <Badge status={daemon.ok ? "ok" : "warn"}>
            {daemon.ok
              ? `Хост-агент онлайн · ${availableBrowsers.join(", ") || "браузеры не найдены"}`
              : `Хост-агент офлайн (${daemon.error})`}
          </Badge>
        ) : null}
      </div>

      {/* Форма создания профиля */}
      <form
        style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))", alignItems: "end" }}
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) return;
          create.mutate({
            name: name.trim(),
            account_id: accountId ? Number(accountId) : null,
            browser,
            proxy_mode: proxyUrl.trim() ? "custom" : proxyMode,
            proxy_url: proxyUrl.trim(),
            locale: locale.trim() || "ru-RU",
            timezone: timezone.trim(),
            cdp_port: cdpPort.trim() ? Number(cdpPort.trim()) : null,
            headless,
          });
        }}
      >
        <label className="field">
          <span>Название профиля</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Напр. TikTok Витубика" />
        </label>
        <label className="field">
          <span>Аккаунт (необязательно)</span>
          <select className="input" value={accountId} onChange={(e) => setAccountId(e.target.value)}>
            <option value="">Без привязки</option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                #{a.id} {a.platform} · {a.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Браузер</span>
          <select className="input" value={browser} onChange={(e) => setBrowser(e.target.value as BrowserKind)}>
            <option value="auto">Авто (fingerprint-chromium → Chrome → Edge)</option>
            <option value="fingerprint-chromium">fingerprint-chromium (антидетект)</option>
            <option value="chrome">Chrome</option>
            <option value="edge">Edge</option>
            <option value="firefox">Firefox</option>
          </select>
        </label>
        <label className="field">
          <span>Прокси</span>
          <select className="input" value={proxyMode} onChange={(e) => setProxyMode(e.target.value as ProxyMode)}>
            <option value="service">Прокси сервиса / аккаунта</option>
            <option value="custom">Свой прокси ниже</option>
            <option value="direct">Напрямую (без прокси)</option>
          </select>
        </label>
        {proxyMode === "custom" ? (
          <label className="field" style={{ gridColumn: "span 2" }}>
            <span>URL прокси (http://u:p@h:p, socks5://u:p@h:p или u:p:h:p)</span>
            <input
              className="input"
              value={proxyUrl}
              onChange={(e) => setProxyUrl(e.target.value)}
              placeholder="http://login:pass@ip:port или login:pass:ip:port"
            />
          </label>
        ) : null}
        <label className="field">
          <span>Порт CDP (пусто = авто)</span>
          <input className="input" value={cdpPort} onChange={(e) => setCdpPort(e.target.value)} placeholder="9301" />
        </label>
        <label className="field">
          <span>Язык / Таймзона</span>
          <div style={{ display: "flex", gap: 4 }}>
            <input className="input" style={{ width: 78 }} value={locale} onChange={(e) => setLocale(e.target.value)} placeholder="ru-RU" />
            <input className="input" style={{ flex: 1 }} value={timezone} onChange={(e) => setTimezone(e.target.value)} placeholder="авто по IP" />
          </div>
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, paddingBottom: 8 }}>
          <input type="checkbox" checked={headless} onChange={(e) => setHeadless(e.target.checked)} />
          Фоновый режим (headless)
        </label>
        <button type="submit" className="btn primary" disabled={create.isPending || !name.trim()}>
          {create.isPending ? "Создаю…" : "+ Создать профиль"}
        </button>
      </form>

      {/* Список профилей */}
      {query.isLoading ? (
        <Loading />
      ) : profiles.length === 0 ? (
        <div className="muted" style={{ fontSize: 13 }}>
          Профилей пока нет — создай первый выше, он сразу закрепит за собой папку, порт CDP и прокси.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 8 }}>
          {profiles.map((p) => {
            const busy =
              (start.isPending && start.variables?.id === p.id) ||
              (stop.isPending && stop.variables?.id === p.id) ||
              (warmup.isPending && warmup.variables?.id === p.id);
            const acc = accounts.find((a) => a.id === p.account_id);
            return (
              <div
                key={p.id}
                style={{
                  border: "1px solid var(--border, rgba(255,255,255,0.12))",
                  borderRadius: 10,
                  padding: 10,
                  display: "grid",
                  gap: 6,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <strong>
                      #{p.id} {p.name}
                    </strong>
                    <Badge status={p.running ? "ok" : "muted"}>{p.running ? "Запущен" : "Остановлен"}</Badge>
                    <Badge status="muted">{p.runtime?.browser || p.browser}</Badge>
                    <span className="muted" style={{ fontSize: 12 }}>
                      CDP :{p.cdp_port} · seed {p.fingerprint_seed}
                    </span>
                    {acc ? (
                      <span className="muted" style={{ fontSize: 12 }}>
                        · {acc.platform}:{acc.label}
                      </span>
                    ) : null}
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {!p.running ? (
                      <button
                        className="btn primary sm"
                        disabled={busy || !daemon?.ok}
                        onClick={() => start.mutate(p)}
                      >
                        {start.isPending && start.variables?.id === p.id ? "Запускаю…" : "▶ Запустить"}
                      </button>
                    ) : (
                      <>
                        {p.runtime?.supports_screen !== false ? (
                          <button className="btn primary sm" onClick={() => setScreenProfile(p)}>
                            🖥 Открыть экран
                          </button>
                        ) : null}
                        <button
                          className="btn sm"
                          disabled={busy}
                          onClick={() => warmup.mutate(p)}
                          title="Пройтись по 6 обычным сайтам для нагуливания кук"
                        >
                          {warmup.isPending && warmup.variables?.id === p.id ? "Прогреваю…" : "🔥 Прогреть"}
                        </button>
                        <button className="btn ghost sm" disabled={busy} onClick={() => stop.mutate(p)}>
                          ■ Стоп
                        </button>
                      </>
                    )}
                    <button
                      className="btn sm"
                      disabled={busy || !daemon?.ok || p.browser === "firefox"}
                      onClick={() => setPublishProfile(p)}
                      title="Опубликовать видео через этот профиль браузера"
                    >
                      📤 Опубликовать
                    </button>
                    <button
                      className="btn ghost sm"
                      onClick={() => {
                        navigator.clipboard?.writeText(`http://127.0.0.1:${p.cdp_port}`);
                        toast.success(`Скопировано: http://127.0.0.1:${p.cdp_port}`);
                      }}
                      title="Скопировать CDP URL для Playwright connect_over_cdp"
                    >
                      Копировать CDP
                    </button>
                    <button
                      className="btn ghost sm"
                      disabled={busy}
                      onClick={() => {
                        if (window.confirm(`Удалить профиль «${p.name}»?`)) remove.mutate(p);
                      }}
                    >
                      Удалить
                    </button>
                  </div>
                </div>
                <div className="muted" style={{ fontSize: 12, display: "flex", gap: 12, flexWrap: "wrap" }}>
                  <span>Прокси: {p.proxy_display}</span>
                  {p.last_exit_ip ? (
                    <span>
                      Выход: {p.last_exit_ip}
                      {p.last_exit_country ? ` (${p.last_exit_country})` : ""}
                      {p.last_exit_tz ? ` · ${p.last_exit_tz}` : ""}
                    </span>
                  ) : null}
                  {p.warmed_at ? <span>Прогрет: {p.warmed_at}</span> : null}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Очередь CDP-публикаций + пауза «Нужен человек» */}
      {(jobsQuery.data?.jobs?.length ?? 0) > 0 ? (
        <div style={{ display: "grid", gap: 6, marginTop: 4 }}>
          <strong style={{ fontSize: 13 }}>Публикации через браузерные профили</strong>
          {jobsQuery.data!.jobs.slice(0, 6).map((j) => {
            const prof = profiles.find((x) => x.id === j.profile_id);
            const isHuman = j.status === "needs_human";
            const isActive = j.status === "queued" || j.status === "running" || isHuman;
            return (
              <div
                key={j.id}
                style={{
                  border: isHuman ? "1px solid var(--warn, #f59e0b)" : "1px solid var(--border, rgba(255,255,255,0.1))",
                  background: isHuman ? "rgba(245, 158, 11, 0.1)" : "transparent",
                  borderRadius: 8,
                  padding: "8px 10px",
                  display: "grid",
                  gap: 6,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 13 }}>
                    <strong>
                      #{j.id} · {j.platform}
                    </strong>
                    <span>{j.video_name || j.title}</span>
                    <Badge status={j.status === "done" ? "ok" : isHuman || j.status === "failed" ? "warn" : "muted"}>
                      {isHuman ? "⚠ Нужен человек" : `${j.status}${j.step ? ` · ${j.step}` : ""}`}
                    </Badge>
                    {j.draft_only ? <Badge status="muted">черновик</Badge> : null}
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {isHuman && prof ? (
                      <button className="btn primary sm" onClick={() => setScreenProfile(prof)}>
                        🖥 Открыть экран
                      </button>
                    ) : null}
                    {isHuman ? (
                      <button className="btn sm" disabled={resumeJob.isPending} onClick={() => resumeJob.mutate(j.id)}>
                        ▶ Продолжить
                      </button>
                    ) : null}
                    {isActive ? (
                      <button className="btn ghost sm" disabled={cancelJob.isPending} onClick={() => cancelJob.mutate(j.id)}>
                        ✕ Отмена
                      </button>
                    ) : null}
                    {j.published_url ? (
                      <a className="btn ghost sm" href={j.published_url} target="_blank" rel="noreferrer">
                        Открыть ↗
                      </a>
                    ) : null}
                  </div>
                </div>
                {j.human_reason ? <div style={{ fontSize: 12, color: "var(--warn, #f59e0b)" }}>{j.human_reason}</div> : null}
                {j.error ? <div style={{ fontSize: 12, color: "var(--danger, #f87171)" }}>{j.error}</div> : null}
              </div>
            );
          })}
        </div>
      ) : null}

      {screenProfile ? <BrowserScreenModal profile={screenProfile} onClose={() => setScreenProfile(null)} /> : null}
      {publishProfile ? (
        <BrowserPublishModal
          profile={publishProfile}
          onClose={() => setPublishProfile(null)}
          onStarted={() => {
            qc.invalidateQueries({ queryKey: QK });
            qc.invalidateQueries({ queryKey: QK_JOBS });
          }}
        />
      ) : null}
    </section>
  );
}
