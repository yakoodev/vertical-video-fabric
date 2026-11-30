import { useCallback, useEffect, useRef, useState } from "react";
import type { ClipboardEvent as ReactClipboardEvent, KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, WheelEvent as ReactWheelEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { accountsApi, type SessionSettingsBody } from "@/api/accounts";
import { qk } from "@/api/keys";
import type { AccountHealth, BrowserInputEvent } from "@/api/types";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";

const FINISHED = ["saved", "failed", "cancelled", "expired", "idle"];
const SPECIAL_KEYS = new Set([
  "Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown",
  "Home", "End", "PageUp", "PageDown",
]);

const STATE_TEXT: Record<string, string> = {
  ok: "вход живой",
  needs_reauth: "нужен повторный вход",
  captcha: "площадка просит проверку (капча)",
  error: "проверка не удалась",
};

function when(at: string | null | undefined): string {
  return at ? `${at.slice(0, 16)} UTC` : "—";
}

function errorText(e: unknown, fallback: string): string {
  return e instanceof ApiError ? e.message : fallback;
}

/** Здоровье входа аккаунта: способ, адрес выхода, последний удачный вход и ротация, предупреждения,
 * «нужен повторный вход» с кнопкой входа в браузере сервиса. */
export function AccountSessionPanel({ health, onLogin }: { health: AccountHealth; onLogin: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [tz, setTz] = useState(health.browser.tz_own);
  const [locale, setLocale] = useState(health.browser.locale_own);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: qk.accountHealth });
    qc.invalidateQueries({ queryKey: qk.accounts });
  };
  const save = useMutation({
    mutationFn: (body: SessionSettingsBody) => accountsApi.setSession(health.account_id, body),
    onSuccess: () => {
      toast.success("Сохранено");
      refresh();
    },
    onError: (e) => toast.error(errorText(e, "Не удалось сохранить")),
  });
  const check = useMutation({
    mutationFn: () => accountsApi.checkProxy(health.account_id),
    onSuccess: (h) => {
      toast.success(`Адрес выхода: ${h.proxy.ip}${h.proxy.country ? ` (${h.proxy.country})` : ""}`);
      refresh();
    },
    onError: (e) => toast.error(errorText(e, "Адрес выхода не узнать")),
  });
  const state = health.session.state;
  const errors = health.warnings.filter((w) => w.level === "error");
  return (
    <div style={{ display: "grid", gap: 6, fontSize: 13 }}>
      <div className="muted" style={{ display: "grid", gap: 3 }}>
        <span>
          вход: <b>{health.method_text}</b>
          {health.browser.user_agent ? ` · ${health.browser.user_agent}` : ""}
        </span>
        <span>
          адрес: {health.proxy.display}
          {health.proxy.ip ? ` → ${health.proxy.ip}${health.proxy.country ? ` (${health.proxy.country})` : ""}` : ""}
          {" · "}пояс {health.browser.tz || "—"}, язык {health.browser.locale}
        </span>
        <span>
          удачный вход: {when(health.session.ok_at)} · ротация cookie: {when(health.session.rotated_at)}
        </span>
        {health.studio ? (
          <span>
            TikTok Studio: {health.studio.skip ? "не собирается" : `был ${when(health.studio.at)}, снова не раньше ${when(health.studio.next_at)}`}
          </span>
        ) : null}
      </div>
      {health.needs_login ? (
        <div style={{ color: "var(--warn)", display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <b>{state && state !== "ok" ? STATE_TEXT[state] ?? "нужен повторный вход" : "нужен вход"}</b>
          {health.session.reason ? <span className="muted">({health.session.reason})</span> : null}
        </div>
      ) : null}
      {health.warnings.map((w) => (
        <span key={w.key} style={{ color: w.level === "error" ? "var(--danger, var(--warn))" : "var(--warn)" }}>
          {w.text}
        </span>
      ))}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {health.can_browser_login ? (
          <button
            className={`btn sm ${health.needs_login ? "primary" : ""}`}
            disabled={errors.length > 0}
            title={errors.length ? errors[0].text : "Окно браузера сервиса через прокси аккаунта: входите сами"}
            onClick={onLogin}
          >
            {health.method === "browser" && !health.needs_login ? "Войти заново в браузере сервиса" : "Войти в браузере сервиса"}
          </button>
        ) : null}
        <button className="btn ghost sm" disabled={check.isPending || errors.length > 0} onClick={() => check.mutate()}>
          {check.isPending ? "Проверяю…" : "Проверить адрес выхода"}
        </button>
      </div>
      <details>
        <summary className="muted" style={{ cursor: "pointer" }}>Адрес и браузер аккаунта</summary>
        <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
          {!health.proxy.own ? (
            <label className="field">
              <span>Без своего прокси</span>
              <select
                className="input"
                value={health.proxy.policy}
                disabled={save.isPending}
                onChange={(e) => save.mutate({ proxy_policy: e.target.value as SessionSettingsBody["proxy_policy"] })}
              >
                <option value="">не ходить (рекомендуется — задайте свой прокси)</option>
                <option value="global">разрешаю общий прокси сервиса</option>
                <option value="direct">разрешаю адрес сервера</option>
              </select>
            </label>
          ) : null}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "flex-end" }}>
            <label className="field" style={{ flex: 1, minWidth: 140 }}>
              <span>Часовой пояс (пусто — по прокси)</span>
              <input className="input" value={tz} onChange={(e) => setTz(e.target.value)} placeholder={health.browser.tz || "Asia/Tbilisi"} />
            </label>
            <label className="field" style={{ width: 110 }}>
              <span>Язык</span>
              <input className="input" value={locale} onChange={(e) => setLocale(e.target.value)} placeholder="ru-RU" />
            </label>
            <button
              className="btn sm"
              disabled={save.isPending || (tz === health.browser.tz_own && locale === health.browser.locale_own)}
              onClick={() => save.mutate({ browser_tz: tz.trim(), browser_locale: locale.trim() })}
            >
              Сохранить
            </button>
          </div>
          {health.studio ? (
            <label className="check">
              <input
                type="checkbox"
                checked={health.studio.skip}
                disabled={save.isPending}
                onChange={(e) => save.mutate({ studio_skip: e.target.checked })}
              />
              <span>Хрупкий аккаунт — не собирать TikTok Studio</span>
            </label>
          ) : null}
        </div>
      </details>
    </div>
  );
}

/** Окно браузера сервиса: кадры экрана и ввод владельца. Сервис ничего не вводит сам. */
export function BrowserLoginDialog({ accountId, label, onClose }: { accountId: number; label: string; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [src, setSrc] = useState("");
  const [state, setState] = useState("starting");
  const [page, setPage] = useState<{ url?: string; title?: string }>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const queue = useRef<BrowserInputEvent[]>([]);
  const timer = useRef<number | null>(null);
  const pressed = useRef(false);
  const lastMove = useRef(0);

  useEffect(() => {
    let alive = true;
    let after = 0;
    (async () => {
      while (alive) {
        try {
          const frame = await accountsApi.browserLogin.frame(accountId, after);
          if (!alive) break;
          if (frame.data) {
            setSrc(`data:image/jpeg;base64,${frame.data}`);
            after = frame.seq;
          }
          setState(frame.state);
          if (frame.page) setPage(frame.page);
          if (FINISHED.includes(frame.state)) break;
        } catch {
          await new Promise((r) => setTimeout(r, 1500));
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [accountId]);

  const flush = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
    const events = queue.current.splice(0, 60);
    if (!events.length) return;
    accountsApi.browserLogin.input(accountId, events).catch((e) => setMessage(errorText(e, "Окно входа не отвечает")));
    if (queue.current.length) flush();
  }, [accountId]);

  const push = useCallback(
    (event: BrowserInputEvent, now = false) => {
      const last = queue.current[queue.current.length - 1];
      if (event.t === "text" && last && last.t === "text") last.text += event.text;
      else queue.current.push(event);
      if (now) flush();
      else if (timer.current === null) timer.current = window.setTimeout(flush, 60);
    },
    [flush],
  );

  const point = (e: { clientX: number; clientY: number }) => {
    const rect = imgRef.current?.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return { x: 0, y: 0 };
    return { x: (e.clientX - rect.left) / rect.width, y: (e.clientY - rect.top) / rect.height };
  };
  const button = (b: number): "left" | "right" | "middle" => (b === 2 ? "right" : b === 1 ? "middle" : "left");

  const onPointerDown = (e: ReactPointerEvent<HTMLImageElement>) => {
    e.preventDefault();
    (e.currentTarget.parentElement as HTMLElement | null)?.focus();
    pressed.current = true;
    push({ t: "mouse", kind: "down", ...point(e), button: button(e.button) }, true);
  };
  const onPointerUp = (e: ReactPointerEvent<HTMLImageElement>) => {
    e.preventDefault();
    pressed.current = false;
    push({ t: "mouse", kind: "up", ...point(e), button: button(e.button) }, true);
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLImageElement>) => {
    const now = Date.now();
    if (now - lastMove.current < (pressed.current ? 50 : 250)) return;
    lastMove.current = now;
    push({ t: "mouse", kind: "move", ...point(e) });
  };
  const onWheel = (e: ReactWheelEvent<HTMLImageElement>) => {
    push({ t: "wheel", ...point(e), dx: e.deltaX, dy: e.deltaY });
  };
  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "v") return; // вставка — событием paste ниже
    if (mod && "acxz".includes(e.key.toLowerCase()) && e.key.length === 1) {
      e.preventDefault();
      push({ t: "press", key: `${e.shiftKey ? "Shift+" : ""}Control+${e.key.toLowerCase()}` });
      return;
    }
    if (SPECIAL_KEYS.has(e.key)) {
      e.preventDefault();
      push({ t: "press", key: e.shiftKey && e.key === "Tab" ? "Shift+Tab" : e.key });
      return;
    }
    if (e.key.length === 1 && !mod && !e.altKey) {
      e.preventDefault();
      push({ t: "text", text: e.key });
    }
  };
  const onPaste = (e: ReactClipboardEvent<HTMLDivElement>) => {
    const text = e.clipboardData.getData("text");
    if (text) {
      e.preventDefault();
      push({ t: "text", text }, true);
    }
  };

  const finish = async () => {
    setBusy(true);
    flush();
    try {
      const out = await accountsApi.browserLogin.finish(accountId);
      if (out.saved) {
        toast.success("Вход сохранён: cookie и UA браузера сервиса у аккаунта");
        qc.invalidateQueries({ queryKey: qk.accounts });
        qc.invalidateQueries({ queryKey: qk.accountHealth });
        onClose();
      } else {
        setMessage(out.error || "Входа ещё нет");
      }
    } catch (e) {
      setMessage(errorText(e, "Не удалось сохранить вход"));
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => {
    try {
      await accountsApi.browserLogin.cancel(accountId);
    } catch {
      /* уже закрыто */
    }
    qc.invalidateQueries({ queryKey: qk.accountHealth });
    onClose();
  };
  const running = state === "running";

  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" style={{ width: "min(1100px, 96vw)", maxWidth: "96vw", display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
          <strong>Вход в «{label}» в браузере сервиса</strong>
          <span className="muted" style={{ fontSize: 13 }}>
            {page.title || page.url || (state === "starting" ? "запускаю браузер…" : "")}
          </span>
        </div>
        <div className="muted" style={{ fontSize: 12 }}>
          Браузер сервиса идёт через прокси аккаунта. Входите сами: щёлкните по полю, печатайте или вставляйте (Ctrl+V).
          Нажатия уходят только в это окно и нигде не сохраняются — у аккаунта останутся только cookie входа и UA этого
          браузера. Когда увидите ленту или профиль, нажмите «Готово».
        </div>
        <div
          tabIndex={0}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          style={{ outline: "1px solid var(--line, #444)", background: "#111", minHeight: 240, display: "grid", placeItems: "center" }}
        >
          {src ? (
            <img
              ref={imgRef}
              src={src}
              alt="Экран браузера сервиса"
              draggable={false}
              onPointerDown={onPointerDown}
              onPointerUp={onPointerUp}
              onPointerMove={onPointerMove}
              onWheel={onWheel}
              onContextMenu={(e) => e.preventDefault()}
              style={{ width: "100%", height: "auto", cursor: "default", userSelect: "none", touchAction: "none" }}
            />
          ) : (
            <span className="muted">{FINISHED.includes(state) ? "окно закрыто" : "жду первый кадр…"}</span>
          )}
        </div>
        {message ? <span style={{ color: "var(--warn)", fontSize: 13 }}>{message}</span> : null}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
          <button className="btn ghost sm" disabled={!running} onClick={() => push({ t: "back" }, true)}>
            Назад
          </button>
          <button className="btn ghost sm" disabled={!running} onClick={() => push({ t: "reload" }, true)}>
            Обновить
          </button>
          <button className="btn ghost" onClick={cancel}>
            Закрыть без сохранения
          </button>
          <button className="btn primary" disabled={!running || busy} onClick={finish}>
            {busy ? "Сохраняю…" : "Готово — сохранить вход"}
          </button>
        </div>
      </div>
    </div>
  );
}
