import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { qk } from "@/api/keys";
import { tacksApi, tacksKey, takesApi, takesKey, type Tack, type TakeGroup, type TakeTarget } from "@/api/tacks";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import "@/styles/tacks.css";

/**
 * Метки агента на таймлайне (app/tacks.py): вопрос, заметка или проблема на отрезке клипа. Владелец видит метку над
 * дорожками, отвечает в ветке, жмёт предложенную кнопку-ответ или закрывает. Метка едет за своим слоем/куском и
 * помечается «устарела», когда его поправили.
 *
 * Дубли (app/takes.py): у слоя или куска несколько вариантов, в рендер идёт выбранный. T — следующий у выделенного
 * блока, Shift+T — предыдущий; «2/3» на блоке — то же мышью.
 */

const KIND: Record<Tack["kind"], { title: string; mark: string }> = {
  question: { title: "Вопрос", mark: "?" },
  note: { title: "Заметка", mark: "i" },
  problem: { title: "Проблема", mark: "!" },
};

function clock(t: number): string {
  const s = Math.max(0, t);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
}

function typingTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

// --------------------------------------------------------------------------- метки

export function useTacks(session: DraftsEditorSession) {
  const { activePlan, settingsNonce, qc, toast, seekClipTime } = session;
  const clipId = activePlan?.id ?? null;
  const [open, setOpen] = useState(false);
  const [focusId, setFocusId] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);
  const query = useQuery({
    // settingsNonce: клип перечитали (правка агента, шаг назад) — метки могли уехать или устареть.
    queryKey: [...tacksKey(clipId ?? 0), settingsNonce],
    queryFn: () => tacksApi.list(clipId as number),
    enabled: clipId != null,
    staleTime: 3_000,
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.status === "open") ? 20_000 : false),
  });
  const items = query.data?.items ?? [];
  const openItems = items.filter((i) => i.status === "open");
  const reload = () => (clipId != null ? qc.invalidateQueries({ queryKey: tacksKey(clipId) }) : Promise.resolve());

  const reply = useMutation({
    mutationFn: ({ id, body }: { id: number; body: { text?: string; choice?: string; status?: "open" | "resolved" } }) =>
      tacksApi.reply(clipId as number, id, body),
    onSuccess: () => void reload(),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось ответить"),
  });
  const remove = useMutation({
    mutationFn: (id: number) => tacksApi.remove(clipId as number, id),
    onSuccess: () => void reload(),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось удалить метку"),
  });

  const focus = (tack: Tack) => {
    setFocusId(tack.id);
    setOpen(true);
    if (tack.status !== "open") setShowAll(true);
    seekClipTime(tack.t0, false);
  };

  return { clipId, items, openItems, open, setOpen, focusId, setFocusId, showAll, setShowAll, focus, reply, remove };
}

export type TacksState = ReturnType<typeof useTacks>;

/** Над дорожками: открытые метки агента отрезками на линейке; клик — ветка метки в панели. */
export function TackTimelineBand({ tacks, pps, duration }: { tacks: TacksState; pps: number; duration: number }) {
  if (!pps || !tacks.openItems.length) return null;
  return (
    <>
      {tacks.openItems.map((t) => {
        const a = Math.min(t.t0, duration);
        const w = Math.max(16, (Math.min(t.t1, duration) - a) * pps);
        const cls = [
          "tk-mark",
          `tk-mark--${t.kind}`,
          t.stale ? "is-stale" : "",
          t.awaiting === "agent" ? "is-answered" : "",
          tacks.focusId === t.id && tacks.open ? "on" : "",
        ].join(" ");
        return (
          <Fragment key={t.id}>
            {t.awaiting === "owner" ? <div className="tk-line" style={{ left: a * pps }} aria-hidden /> : null}
            <button
              type="button"
              className={cls}
              style={{ left: a * pps, width: w }}
              onClick={() => tacks.focus(t)}
              title={`${KIND[t.kind].title} агента · ${clock(t.t0)}${t.stale ? ` · устарела: ${t.stale_why ?? "содержимое поменяли"}` : ""}\n${t.text}`}
            >
              <span className="tk-mark-ico" aria-hidden>
                {KIND[t.kind].mark}
              </span>
              <span className="tk-mark-text">{t.text}</span>
            </button>
          </Fragment>
        );
      })}
    </>
  );
}

function TackCard({ tack, tacks, focused }: { tack: Tack; tacks: TacksState; focused: boolean }) {
  const [draft, setDraft] = useState("");
  const ref = useRef<HTMLLIElement>(null);
  const busy = tacks.reply.isPending || tacks.remove.isPending;
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest" });
  }, [focused]);
  const send = (body: { text?: string; choice?: string; status?: "open" | "resolved" }) =>
    tacks.reply.mutate({ id: tack.id, body }, { onSuccess: () => setDraft("") });
  return (
    <li ref={ref} className={`tk-card tk-card--${tack.kind}${focused ? " on" : ""}${tack.status === "resolved" ? " is-done" : ""}`}>
      <div className="tk-card-head">
        <span className={`tk-kind tk-kind--${tack.kind}`}>{KIND[tack.kind].title}</span>
        <button className="tk-time mono" onClick={() => tacks.focus(tack)} title="Перейти к этому месту">
          {clock(tack.t0)}
          {tack.t1 > tack.t0 + 0.05 ? `–${clock(tack.t1)}` : ""}
        </button>
        {tack.anchor.type === "layer" ? <span className="muted tk-anchor">слой {String(tack.anchor.id)}</span> : null}
        <button
          className="btn ghost sm tk-del"
          disabled={busy}
          onClick={() => tacks.remove.mutate(tack.id)}
          title="Удалить метку"
          aria-label="Удалить метку"
        >
          ✕
        </button>
      </div>
      {tack.stale ? (
        <p className="tk-stale">Устарела: {tack.stale_why ?? "содержимое под меткой поменяли"}</p>
      ) : null}
      <p className="tk-text">{tack.text}</p>
      {tack.thread.length ? (
        <ol className="tk-thread">
          {tack.thread.map((e, i) => (
            <li key={i} className={`tk-msg tk-msg--${e.by}`}>
              <span className="tk-who">{e.by === "owner" ? "Вы" : "Агент"}</span>
              <span>{e.text}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {tack.choices.length ? (
        <div className="tk-choices" role="group" aria-label="Ответы на выбор">
          {tack.choices.map((c) => (
            <button
              key={c.id}
              className={`btn sm${tack.chosen === c.id ? " primary" : ""}`}
              disabled={busy}
              onClick={() => send({ choice: c.id })}
            >
              {c.label}
            </button>
          ))}
        </div>
      ) : null}
      <div className="tk-reply">
        <textarea
          className="input"
          rows={1}
          value={draft}
          placeholder={tack.awaiting === "owner" ? "Ответить агенту…" : "Дописать…"}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && draft.trim()) {
              e.preventDefault();
              send({ text: draft.trim() });
            }
          }}
        />
        <button className="btn sm" disabled={busy || !draft.trim()} onClick={() => send({ text: draft.trim() })}>
          Ответить
        </button>
        <button
          className="btn ghost sm"
          disabled={busy}
          onClick={() => send({ status: tack.status === "open" ? "resolved" : "open" })}
          title={tack.status === "open" ? "Вопрос решён — убрать с таймлайна" : "Вернуть на таймлайн"}
        >
          {tack.status === "open" ? "Закрыть" : "Открыть"}
        </button>
      </div>
      {tack.awaiting === "agent" ? <p className="muted tk-wait">Агент увидит ответ при следующем ходе</p> : null}
    </li>
  );
}

/** Кнопка в шапке таймлайна и панель меток агента. */
export function TacksButton({ tacks }: { tacks: TacksState }) {
  const { items, openItems, open, setOpen, showAll, setShowAll, focusId, clipId } = tacks;
  if (clipId == null || !items.length) return null;
  const waiting = openItems.filter((i) => i.awaiting === "owner").length;
  const shown = showAll ? items : openItems;
  return (
    <>
      <button
        type="button"
        className={`btn sm tk-btn${open ? " on" : ""}${waiting ? " is-waiting" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title="Метки агента на таймлайне: вопросы, заметки и проблемы в нужной секунде"
      >
        Метки агента <span className="tk-btn-count mono">{waiting ? `${waiting} ждут` : openItems.length}</span>
      </button>
      {open ? (
        <aside className="tk-dock" aria-label="Метки агента">
          <div className="tk-dock-head">
            <strong>Метки агента</strong>
            <label className="muted tk-all">
              <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> закрытые тоже
            </label>
            <button className="btn ghost sm" onClick={() => setOpen(false)} title="Свернуть" aria-label="Свернуть">
              ✕
            </button>
          </div>
          {shown.length ? (
            <ul className="tk-list">
              {shown.map((t) => (
                <TackCard key={t.id} tack={t} tacks={tacks} focused={focusId === t.id} />
              ))}
            </ul>
          ) : (
            <p className="muted tk-empty">Открытых меток нет — агент ни о чём не спрашивает.</p>
          )}
        </aside>
      ) : null}
    </>
  );
}

// --------------------------------------------------------------------------- дубли

/** Ключ блока таймлайна: слой — layer:<id>, кусок — piece:<номер>. */
export type TakeBadges = Record<string, { index: number; count: number; label: string }>;

export function useTakes(session: DraftsEditorSession) {
  const { activePlan, settingsNonce, qc, toast, sourceId, setSettingsNonce, flushSettings } = session;
  const clipId = activePlan?.id ?? null;
  const query = useQuery({
    queryKey: [...takesKey(clipId ?? 0), settingsNonce],
    queryFn: () => takesApi.list(clipId as number),
    enabled: clipId != null,
    staleTime: 3_000,
  });
  const groups = query.data?.groups ?? [];

  const blockKey = (g: TakeGroup) => (g.target === "layer" ? `layer:${g.id}` : `piece:${g.piece ?? -1}`);
  const badges = useMemo<TakeBadges>(() => {
    const out: TakeBadges = {};
    for (const g of groups) {
      if (g.target === "piece" && (g.piece == null || g.lost)) continue;
      out[blockKey(g)] = { index: g.index, count: g.count, label: g.items[g.index]?.label ?? "" };
    }
    return out;
  }, [groups]);
  const byKey = (key: string) => groups.find((g) => blockKey(g) === key) ?? null;
  const targetOf = (key: string): TakeTarget | null => {
    const g = byKey(key);
    if (!g) return null;
    return g.target === "layer" ? { target: "layer", id: String(g.id) } : { target: "piece", piece: g.piece as number };
  };

  const reload = async () => {
    if (clipId == null) return;
    await qc.invalidateQueries({ queryKey: takesKey(clipId) });
    await qc.invalidateQueries({ queryKey: qk.source(sourceId) });
    await qc.invalidateQueries({ queryKey: ["plan-subtitles"] });
    setSettingsNonce((n) => n + 1);
  };
  const fail = (e: unknown, fallback: string) => {
    toast.error(e instanceof ApiError ? e.message : fallback);
    void reload();
  };

  const select = useMutation({
    mutationFn: async ({ target, pick }: { target: TakeTarget; pick: { take?: string; step?: 1 | -1 } }) => {
      // Незаписанная правка панели сначала уезжает на сервер, иначе автосохранение вернуло бы прежний вариант.
      await flushSettings();
      return takesApi.select(clipId as number, target, pick);
    },
    onSuccess: async (r) => {
      const g = r.group;
      const item = g?.items[g.index];
      if (g && item) toast.success(`Дубль ${item.n}/${g.count}: «${item.label}» · Ctrl+Z вернёт`);
      await reload();
    },
    onError: (e) => fail(e, "Не удалось сменить дубль"),
  });
  const keep = useMutation({
    mutationFn: async (target: TakeTarget) => {
      await flushSettings();
      return takesApi.keep(clipId as number, target);
    },
    onSuccess: async (r) => {
      toast.success(`Нынешний вариант сохранён — правите копию (${r.group?.count ?? 2} дубля)`);
      await reload();
    },
    onError: (e) => fail(e, "Не удалось сохранить вариант"),
  });
  const remove = useMutation({
    mutationFn: async ({ target, take }: { target: TakeTarget; take: string }) => {
      await flushSettings();
      return takesApi.remove(clipId as number, target, take);
    },
    onSuccess: () => void reload(),
    onError: (e) => fail(e, "Не удалось убрать дубль"),
  });

  const busy = select.isPending || keep.isPending || remove.isPending;
  const step = (key: string, dir: 1 | -1) => {
    const target = targetOf(key);
    if (target && !busy) select.mutate({ target, pick: { step: dir } });
  };

  // Ключ выделенного блока (слой или кусок) — для клавиши T и полоски дублей в шапке.
  const sel = session.tlSelected;
  const selectedKey = sel?.kind === "layer" ? `layer:${sel.id}` : sel?.kind === "piece" ? `piece:${sel.index}` : null;
  const selectedTarget: TakeTarget | null =
    sel?.kind === "layer" ? { target: "layer", id: sel.id } : sel?.kind === "piece" ? { target: "piece", piece: sel.index } : null;

  const live = useRef({ selectedKey, step, has: (k: string) => !!badges[k] });
  live.current = { selectedKey, step, has: (k: string) => !!badges[k] };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
      if (e.code !== "KeyT" && !["t", "е"].includes(e.key.toLowerCase())) return;
      if (typingTarget(e.target) || document.querySelector(".modal-backdrop, .drawer-backdrop")) return;
      const { selectedKey: key, step: go, has } = live.current;
      if (!key || !has(key)) return;
      e.preventDefault();
      go(key, e.shiftKey ? -1 : 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return {
    clipId, groups, badges, step, busy, select, keep, remove, selectedKey, selectedTarget,
    selectedGroup: selectedKey ? byKey(selectedKey) : null,
  };
}

export type TakesState = ReturnType<typeof useTakes>;

/** Полоска дублей выделенного блока в шапке таймлайна: варианты, выбрать, «＋ Дубль», убрать вариант. */
export function TakesBar({ takes }: { takes: TakesState }) {
  const { selectedGroup: g, selectedTarget: target, busy } = takes;
  if (!target) return null;
  if (!g) {
    return (
      <button
        type="button"
        className="btn ghost sm tk-take-new"
        disabled={busy}
        onClick={() => takes.keep.mutate(target)}
        title="Сохранить нынешний вариант и править копию: потом переключаться между ними клавишей T"
      >
        ＋ Дубль
      </button>
    );
  }
  return (
    <span className="tk-takes" role="group" aria-label="Дубли выделенного">
      <span className="muted tk-takes-title" title="T — следующий дубль, Shift+T — предыдущий; в рендер идёт выбранный">
        Дубли · T
      </span>
      {g.items.map((it) => (
        <span key={it.id} className={`tk-take${it.selected ? " on" : ""}`}>
          <button
            type="button"
            className="tk-take-pick"
            disabled={busy || it.selected}
            onClick={() => takes.select.mutate({ target, pick: { take: it.id } })}
            title={`${it.summary}${it.note ? ` · ${it.note}` : ""}${it.origin === "ai" ? " · предложил ИИ" : ""}`}
          >
            <span className="mono">{it.n}</span> {it.label}
          </button>
          {!it.selected ? (
            <button
              type="button"
              className="tk-take-x"
              disabled={busy}
              onClick={() => takes.remove.mutate({ target, take: it.id })}
              title="Убрать этот дубль"
              aria-label={`Убрать дубль ${it.label}`}
            >
              ×
            </button>
          ) : null}
        </span>
      ))}
      {g.count < 8 ? (
        <button type="button" className="btn ghost sm" disabled={busy} onClick={() => takes.keep.mutate(target)} title="Ещё дубль: копия нынешнего">
          ＋
        </button>
      ) : null}
    </span>
  );
}
