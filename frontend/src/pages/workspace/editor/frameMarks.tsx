import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { chatApi, chatKeys } from "@/api/chat";
import { frameMarksApi, frameMarksKey, type FrameMark } from "@/api/frameMarks";
import { drawOrder, frameCameraMatrix, frameSize, groupedLayerBox, resolveShots, type Layer } from "@/motion";
import { addComposerRef } from "@/lib/agentPointers";
import { refTime, type AgentRef } from "@/lib/agentRefs";
import {
  drawMarks,
  layersUnder,
  markColor,
  markGeometry,
  nextMarkLabel,
  type LayerRect,
  type MarkSelection,
  type StyleIntent,
  type TextReplacement,
} from "@/lib/frameMarks";
import { boxExtent, layerTitle } from "@/pages/workspace/motion/edit";
import { browserEnv } from "@/pages/workspace/motion/runtime";
import { type DraftsEditorSession } from "@/pages/workspace/editor/draftsEditorSession";
import "@/styles/frame-marks.css";

/**
 * «✎ Пометить»: владелец рисует на кадре превью прямоугольники и точки, у каждой цели — метка 1A, 1B… (не
 * перенумеровываются), своя просьба, по желанию — стиль и замена текста. «Отправить ИИ» сохраняет пометку на сервере
 * (app/frame_marks.py: снимок кадра с метками, слои под целями) и шлёт её в чат клипа; агент правит «слой под 1A»
 * и отмечает цели сделанными — список здесь показывает статус.
 */

type Draft = {
  number: number;
  t: number;
  comment: string;
  selections: MarkSelection[];
  /** Все выданные метки, удалённые тоже: буква не переходит к новой цели. */
  issued: string[];
  styles: StyleIntent[];
  replacements: TextReplacement[];
};

const STYLE_PROPS = ["размер", "цвет", "позиция", "шрифт", "прозрачность", "анимация", "другое"];
const SHOT_W = 540;
const FOCUS_EVENT = "vvf-frame-marks-focus";

/** Плашка «Пометки №N» в чате: показать их в монтажке. */
export function focusFrameMarks(id: number) {
  window.dispatchEvent(new CustomEvent(FOCUS_EVENT, { detail: { id } }));
}

const newId = () => `s${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

function layerText(l: Layer): string {
  const props = (l as { props?: { text?: unknown } }).props;
  return typeof props?.text === "string" ? props.text : "";
}

export function useFrameMarks(session: DraftsEditorSession) {
  const live = useRef(session);
  live.current = session;
  const clipId = session.activePlan?.id ?? null;
  const [markMode, setMarkModeRaw] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [focusId, setFocusId] = useState<number | null>(null);
  const [listOpen, setListOpen] = useState(false);
  // Кадр без меток в момент первой цели: снимок для агента (метки дорисуются при сохранении).
  const baseShot = useRef<HTMLCanvasElement | null>(null);

  const list = useQuery({
    queryKey: frameMarksKey(clipId ?? 0),
    queryFn: () => frameMarksApi.list(clipId!),
    enabled: clipId != null,
    staleTime: 30_000,
  });
  const items = list.data?.items ?? [];
  const openCount = items.filter((i) => i.status === "open").length;

  useEffect(() => {
    setMarkModeRaw(false);
    setDraft(null);
    setFocusId(null);
    baseShot.current = null;
  }, [clipId]);

  useEffect(() => {
    const onFocus = (e: Event) => {
      const id = (e as CustomEvent<{ id: number }>).detail?.id;
      const item = (list.data?.items ?? []).find((i) => i.id === id);
      if (id == null) return;
      setFocusId(id);
      setListOpen(true);
      if (item) live.current.seekClipTime(item.t, false);
    };
    window.addEventListener(FOCUS_EVENT, onFocus);
    return () => window.removeEventListener(FOCUS_EVENT, onFocus);
  }, [list.data]);

  const pause = () => {
    const s = live.current;
    if (s.montageWant) s.montagePause();
    s.stopPlayback();
  };

  const setMarkMode = (on: boolean) => {
    if (on) {
      pause();
      // Рамка выделенного слоя рисуется на холсте кадра — в снимок агенту она не нужна.
      if (live.current.tlSelected?.kind === "layer") live.current.setTlSelected(null);
      setFocusId(null);
    }
    setMarkModeRaw(on);
  };

  /** Рамки видимых слоёв в момент t (пиксели кадра), снизу вверх — как попадание мышью (layerCanvasHandlers). */
  const layerRects = (t: number): LayerRect[] => {
    const s = live.current;
    const ov = s.phoneOverlayRef.current;
    const ctx = ov?.getContext("2d");
    if (!ov || !ctx) return [];
    const env = browserEnv(ov.width, ov.height, s.aspect);
    const view = resolveShots(s.motionViewRef.current, ctx, env);
    const cam = view.camera?.length ? frameCameraMatrix(view.camera, t, ov.width, ov.height) : null;
    const data = { words: view.words, chat: view.chat, voice: view.voice, levels: view.levels };
    const { w: fw } = frameSize(s.aspect);
    const k = fw / ov.width;
    const out: LayerRect[] = [];
    for (const l of drawOrder(view.layers, t)) {
      if (l.type === "audio" || l.type === "fx" || l.hidden) continue;
      const box = groupedLayerBox(ctx, view.layers, l, t, env, data, cam);
      if (!box) continue;
      const { ex, ey } = boxExtent(box);
      out.push({
        id: l.id,
        type: l.type,
        label: layerTitle(l),
        text: layerText(l) || undefined,
        x0: (box.cx - ex) * k,
        y0: (box.cy - ey) * k,
        x1: (box.cx + ex) * k,
        y1: (box.cy + ey) * k,
      });
    }
    return out;
  };

  /** Кадр превью как видит владелец: основа (с луком и зеркалом) + слои, субтитры, баннер. */
  const grabFrame = (): HTMLCanvasElement | null => {
    const s = live.current;
    const cv = s.phoneRef.current;
    if (!cv) return null;
    const { w: fw, h: fh } = frameSize(s.aspect);
    const c = document.createElement("canvas");
    c.width = SHOT_W;
    c.height = Math.round((SHOT_W * fh) / fw);
    const ctx = c.getContext("2d");
    if (!ctx) return null;
    ctx.save();
    if (s.lookCss) ctx.filter = s.lookCss;
    if (s.mirror) {
      ctx.translate(c.width, 0);
      ctx.scale(-1, 1);
    }
    ctx.drawImage(cv, 0, 0, c.width, c.height);
    ctx.restore();
    const ov = s.phoneOverlayRef.current;
    if (ov) ctx.drawImage(ov, 0, 0, c.width, c.height);
    return c;
  };

  /** Новая цель из протяга по превью (доли экрана превью). */
  const addMark = (a: { x: number; y: number }, b: { x: number; y: number }) => {
    const s = live.current;
    const { w: fw, h: fh } = frameSize(s.aspect);
    const now = Number(s.clipTimeExact().toFixed(3));
    if (draft && draft.selections.length && Math.abs(now - draft.t) > 0.05) {
      s.seekClipTime(draft.t, false);
      s.toast.push(`Пометки одной отправки — на одном кадре: вернул курсор на ${refTime(draft.t)}`, "info");
      return;
    }
    const geo = markGeometry(a, b, fw, fh);
    const number = draft?.number ?? list.data?.next_number ?? 1;
    const issued = draft?.issued ?? [];
    const label = nextMarkLabel(number, issued);
    const t = draft?.selections.length ? draft.t : now;
    if (!draft?.selections.length) baseShot.current = grabFrame();
    const sel: MarkSelection = { id: newId(), label, ...geo, note: "", layers: layersUnder(geo, layerRects(t)) };
    setDraft({
      number,
      t,
      comment: draft?.comment ?? "",
      selections: [...(draft?.selections ?? []), sel],
      issued: [...issued, label],
      styles: draft?.styles ?? [],
      replacements: draft?.replacements ?? [],
    });
  };

  const updateSel = (id: string, patch: Partial<MarkSelection>) =>
    setDraft((d) => (d ? { ...d, selections: d.selections.map((x) => (x.id === id ? { ...x, ...patch } : x)) } : d));

  const removeSel = (id: string) =>
    setDraft((d) => {
      if (!d) return d;
      const selections = d.selections.filter((x) => x.id !== id);
      // Метки остальных не меняются; выданные буквы остаются выданными.
      return {
        ...d,
        selections,
        styles: d.styles.filter((x) => x.selection_id !== id),
        replacements: d.replacements.filter((x) => x.selection_id !== id),
      };
    });

  const setStyle = (selId: string, property: string, value: string) =>
    setDraft((d) => {
      if (!d) return d;
      const rest = d.styles.filter((x) => x.selection_id !== selId);
      // Пустое значение держим (выбранное свойство не теряется), на сервер уходят только заполненные.
      return { ...d, styles: [...rest, { selection_id: selId, property, value }] };
    });

  const setReplacement = (selId: string, rep: TextReplacement | null) =>
    setDraft((d) => {
      if (!d) return d;
      const rest = d.replacements.filter((x) => x.selection_id !== selId);
      return { ...d, replacements: rep ? [...rest, rep] : rest };
    });

  const discard = () => {
    setDraft(null);
    baseShot.current = null;
  };

  const screenshot = (d: Draft): string | null => {
    const base = baseShot.current;
    if (!base) return null;
    const { w: fw, h: fh } = frameSize(live.current.aspect);
    const c = document.createElement("canvas");
    c.width = base.width;
    c.height = base.height;
    const ctx = c.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(base, 0, 0);
    drawMarks(ctx, d.selections, fw, fh, c.width, c.height, markColor("draft"));
    try {
      return c.toDataURL("image/png");
    } catch {
      return null; // холст «испорчен» чужим кадром — пометка уйдёт без снимка, агент посмотрит view_frame
    }
  };

  const save = useMutation({
    mutationFn: async ({ send }: { send: boolean }) => {
      const s = live.current;
      if (!draft || clipId == null) throw new Error("нет пометок");
      const { w: fw, h: fh } = frameSize(s.aspect);
      const item = await frameMarksApi.create(clipId, {
        number: draft.number,
        t: draft.t,
        fw,
        fh,
        format: s.aspect,
        comment: draft.comment.trim(),
        selections: draft.selections.map((x) => ({ ...x, note: x.note.trim() })),
        style_intents: draft.styles.filter((x) => x.value.trim()),
        text_replacements: draft.replacements,
        screenshot: screenshot(draft),
      });
      const ref: AgentRef = { kind: "marks", id: item.id, number: item.number, t: item.t, count: item.selections.length };
      let sent = false;
      if (send) {
        try {
          const thread = await chatApi.clipThread(clipId);
          await chatApi.send(thread.id, item.comment, [ref]);
          void s.qc.invalidateQueries({ queryKey: chatKeys.thread(thread.id) });
          sent = true;
        } catch (e) {
          // Агент ещё отвечает (или чат недоступен): пометка ждёт плашкой в поле чата клипа.
          addComposerRef(clipId, ref);
          s.toast.push(`${errText(e, "Чат не принял")} — пометки №${item.number} ждут в поле чата клипа`, "info");
        }
        if (s.moduleOn("editor_agent")) s.setLibTab("ai");
      }
      return { item, sent };
    },
    onSuccess: ({ item, sent }) => {
      const s = live.current;
      discard();
      setMarkModeRaw(false);
      setFocusId(item.id);
      setListOpen(true);
      void s.qc.invalidateQueries({ queryKey: frameMarksKey(item.clip_plan_id) });
      s.toast.push(sent ? `Пометки №${item.number} отправлены ИИ` : `Пометки №${item.number} сохранены`, "success");
    },
    onError: (e) => live.current.toast.push(errText(e, "Не удалось сохранить пометки"), "error"),
  });

  const refresh = () => clipId != null && live.current.qc.invalidateQueries({ queryKey: frameMarksKey(clipId) });
  const setStatus = useMutation({
    mutationFn: ({ id, status, labels }: { id: number; status: "open" | "resolved"; labels?: string[] }) =>
      frameMarksApi.setStatus(clipId!, id, status, labels),
    onSuccess: () => void refresh(),
    onError: (e) => live.current.toast.push(errText(e, "Не удалось отметить"), "error"),
  });
  const remove = useMutation({
    mutationFn: (id: number) => frameMarksApi.remove(clipId!, id),
    onSuccess: () => void refresh(),
    onError: (e) => live.current.toast.push(errText(e, "Не удалось удалить"), "error"),
  });

  const show = (item: FrameMark) => {
    pause();
    setFocusId(item.id);
    live.current.seekClipTime(item.t, false);
  };

  const toChat = (item: FrameMark) => {
    if (clipId == null) return;
    addComposerRef(clipId, { kind: "marks", id: item.id, number: item.number, t: item.t, count: item.selections.length });
    if (live.current.moduleOn("editor_agent")) live.current.setLibTab("ai");
  };

  return {
    clipId, markMode, setMarkMode, draft, setDraft, addMark, updateSel, removeSel, setStyle, setReplacement, discard,
    save, items, openCount, focusId, setFocusId, listOpen, setListOpen, setStatus, remove, show, toChat,
    loading: list.isLoading,
  };
}

export type FrameMarks = ReturnType<typeof useFrameMarks>;

type Pt = { x: number; y: number };

/** Поверх кадра превью: протяг «✎ Пометить» и метки (черновик и показанная сохранённая пометка). */
export function FrameMarksOverlay({ session, marks }: { session: DraftsEditorSession; marks: FrameMarks }) {
  const { w: fw, h: fh } = frameSize(session.aspect);
  const [drag, setDrag] = useState<{ a: Pt; b: Pt } | null>(null);
  const { markMode, setMarkMode, draft, focusId, items } = marks;

  useEffect(() => {
    if (!markMode) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setDrag(null);
        setMarkMode(false);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [markMode, setMarkMode]);

  const point = (e: React.PointerEvent<HTMLDivElement>): Pt => {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: (e.clientX - r.left) / (r.width || 1), y: (e.clientY - r.top) / (r.height || 1) };
  };
  const focused = focusId != null && !draft ? items.find((i) => i.id === focusId) : null;
  const shown: { sel: MarkSelection; state: "draft" | "open" | "resolved" }[] = draft
    ? draft.selections.map((sel) => ({ sel, state: "draft" as const }))
    : focused
      ? focused.selections.map((sel) => ({ sel, state: sel.status === "resolved" ? ("resolved" as const) : ("open" as const) }))
      : [];
  if (!markMode && !shown.length) return null;

  return (
    <div
      className={`fm-layer${markMode ? " fm-layer--catch" : ""}`}
      title={markMode ? "Обведите место или кликните точку — у цели будет метка 1A, 1B… (Esc — выйти)" : undefined}
      onPointerDown={
        markMode
          ? (e) => {
              e.preventDefault();
              e.currentTarget.setPointerCapture?.(e.pointerId);
              const p = point(e);
              setDrag({ a: p, b: p });
            }
          : undefined
      }
      onPointerMove={markMode ? (e) => drag && e.buttons & 1 && setDrag({ ...drag, b: point(e) }) : undefined}
      onPointerUp={
        markMode
          ? (e) => {
              const d = drag ? { ...drag, b: point(e) } : null;
              setDrag(null);
              if (d) marks.addMark(d.a, d.b);
            }
          : undefined
      }
    >
      {markMode ? <span className="fm-hint">Обведите или кликните · Esc — выйти</span> : null}
      {shown.map(({ sel, state }) => (
        <MarkBox key={sel.id} sel={sel} fw={fw} fh={fh} color={markColor(state)} />
      ))}
      {drag && (Math.abs(drag.b.x - drag.a.x) > 0.01 || Math.abs(drag.b.y - drag.a.y) > 0.01) ? (
        <div
          className="fm-rect fm-rect--drag"
          style={{
            left: `${Math.min(drag.a.x, drag.b.x) * 100}%`,
            top: `${Math.min(drag.a.y, drag.b.y) * 100}%`,
            width: `${Math.abs(drag.b.x - drag.a.x) * 100}%`,
            height: `${Math.abs(drag.b.y - drag.a.y) * 100}%`,
          }}
        />
      ) : null}
    </div>
  );
}

function MarkBox({ sel, fw, fh, color }: { sel: MarkSelection; fw: number; fh: number; color: string }) {
  const style = { "--fm-c": color } as React.CSSProperties;
  if (sel.kind === "point") {
    return (
      <div className="fm-point" style={{ ...style, left: `${(sel.x / fw) * 100}%`, top: `${(sel.y / fh) * 100}%` }}>
        <span className="fm-tag">{sel.label}</span>
      </div>
    );
  }
  return (
    <div
      className={`fm-rect${sel.y / fh < 0.03 ? " fm-rect--top" : ""}`}
      style={{
        ...style,
        left: `${(sel.x / fw) * 100}%`,
        top: `${(sel.y / fh) * 100}%`,
        width: `${(sel.w / fw) * 100}%`,
        height: `${(sel.h / fh) * 100}%`,
      }}
    >
      <span className="fm-tag">{sel.label}</span>
    </div>
  );
}

/** Кнопка в панели плеера. */
export function FrameMarksButton({ marks }: { marks: FrameMarks }) {
  const { markMode, setMarkMode, openCount, setListOpen, listOpen, items } = marks;
  return (
    <span className="fm-btns">
      <button
        type="button"
        className={`btn sm ghost${markMode ? " active" : ""}`}
        aria-pressed={markMode}
        onClick={() => setMarkMode(!markMode)}
        title="Пометить на кадре для ИИ: обведите места (1A, 1B…), напишите, что сделать, — ассистент получит кадр, метки и слои под ними (Esc — выйти)"
      >
        ✎ Пометить
      </button>
      {items.length ? (
        <button
          type="button"
          className={`btn sm ghost fm-count${listOpen ? " active" : ""}`}
          aria-pressed={listOpen}
          onClick={() => setListOpen(!listOpen)}
          title={`Пометки этого клипа: открытых ${openCount} из ${items.length}`}
        >
          {openCount ? `${openCount} откр.` : "✓ все"}
        </button>
      ) : null}
    </span>
  );
}

/** Под плеером: черновик пометок (цели, просьбы, стиль, текст) и список сохранённых со статусом. */
export function FrameMarksPanel({ marks }: { marks: FrameMarks }) {
  const { draft, markMode, listOpen, items } = marks;
  if (!draft && !markMode && !(listOpen && items.length)) return null;
  return (
    <section className="fm-panel" aria-label="Пометки на кадре для ИИ">
      {draft || markMode ? <DraftEditor marks={marks} /> : null}
      {listOpen && items.length ? <SavedList marks={marks} /> : null}
    </section>
  );
}

function DraftEditor({ marks }: { marks: FrameMarks }) {
  const { draft, setDraft, updateSel, removeSel, setStyle, setReplacement, discard, save, setMarkMode } = marks;
  if (!draft) {
    return <p className="fm-empty muted">Обведите место на кадре или кликните точку — появится цель 1A. Пауза уже стоит.</p>;
  }
  const busy = save.isPending;
  return (
    <div className="fm-draft">
      <div className="fm-head">
        <b>Пометки №{draft.number}</b>
        <span className="muted mono">{refTime(draft.t)}</span>
        <span className="fm-spacer" />
        <button type="button" className="btn sm ghost" disabled={busy} onClick={() => { discard(); setMarkMode(false); }}>
          Отмена
        </button>
      </div>
      <ul className="fm-sels">
        {draft.selections.map((sel) => {
          const style = draft.styles.find((x) => x.selection_id === sel.id);
          const rep = draft.replacements.find((x) => x.selection_id === sel.id);
          const textLayer = sel.layers.find((l) => l.text);
          return (
            <li key={sel.id} className="fm-sel">
              <div className="fm-sel-row">
                <span className="fm-chip" style={{ "--fm-c": markColor("draft") } as React.CSSProperties}>
                  {sel.label}
                </span>
                <input
                  className="input sm fm-note"
                  value={sel.note}
                  placeholder={sel.kind === "point" ? "что здесь сделать (например, «убери»)" : "что сделать (например, «сделай крупнее»)"}
                  onChange={(e) => updateSel(sel.id, { note: e.target.value })}
                  onKeyDown={(e) => e.stopPropagation()}
                />
                <button type="button" className="btn sm ghost" title={`Убрать цель ${sel.label} (метки остальных не изменятся)`} onClick={() => removeSel(sel.id)}>
                  ✕
                </button>
              </div>
              <div className="fm-sel-meta muted">
                {sel.layers.length
                  ? `Под меткой: ${sel.layers.slice(0, 3).map((l) => `«${l.label || l.id}»`).join(", ")}${sel.layers.length > 3 ? "…" : ""}`
                  : "Под меткой слоёв нет — само видео"}
              </div>
              <div className="fm-sel-row fm-sel-extra">
                <select
                  className="input sm"
                  value={style?.property ?? STYLE_PROPS[0]}
                  onChange={(e) => setStyle(sel.id, e.target.value, style?.value ?? "")}
                  title="Какое свойство поменять"
                  aria-label={`Свойство для ${sel.label}`}
                >
                  {STYLE_PROPS.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
                <input
                  className="input sm"
                  value={style?.value ?? ""}
                  placeholder="каким сделать (#ffd400, ×1.5, вверх…)"
                  onChange={(e) => setStyle(sel.id, style?.property ?? STYLE_PROPS[0], e.target.value)}
                  onKeyDown={(e) => e.stopPropagation()}
                />
              </div>
              {textLayer ? (
                <div className="fm-sel-row fm-sel-extra">
                  <input
                    className="input sm"
                    value={rep ? rep.after : ""}
                    placeholder={`новый текст вместо «${(textLayer.text ?? "").slice(0, 24)}»`}
                    onChange={(e) =>
                      setReplacement(
                        sel.id,
                        e.target.value ? { selection_id: sel.id, layer_id: textLayer.id, before: textLayer.text ?? "", after: e.target.value } : null,
                      )
                    }
                    onKeyDown={(e) => e.stopPropagation()}
                  />
                  <button
                    type="button"
                    className={`btn sm ghost${rep && rep.after === "" ? " active" : ""}`}
                    title="Убрать этот текст"
                    onClick={() =>
                      setReplacement(sel.id, rep && rep.after === "" ? null : { selection_id: sel.id, layer_id: textLayer.id, before: textLayer.text ?? "", after: "" })
                    }
                  >
                    убрать текст
                  </button>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      <textarea
        className="input fm-comment"
        rows={2}
        value={draft.comment}
        placeholder="Общая просьба (необязательно)"
        onChange={(e) => setDraft({ ...draft, comment: e.target.value })}
        onKeyDown={(e) => e.stopPropagation()}
      />
      <div className="fm-actions">
        <button type="button" className="btn primary sm" disabled={busy || !draft.selections.length} onClick={() => save.mutate({ send: true })}>
          {busy ? "Отправляю…" : "Отправить ИИ"}
        </button>
        <button
          type="button"
          className="btn sm"
          disabled={busy || !draft.selections.length}
          onClick={() => save.mutate({ send: false })}
          title="Сохранить без отправки: пометки ждут в списке, агенты по MCP читают их инструментом frame_marks"
        >
          Сохранить
        </button>
      </div>
    </div>
  );
}

function SavedList({ marks }: { marks: FrameMarks }) {
  const { items, focusId, show, toChat, setStatus, remove, setListOpen } = marks;
  return (
    <div className="fm-list">
      <div className="fm-head">
        <b>Пометки клипа</b>
        <span className="fm-spacer" />
        <button type="button" className="btn sm ghost" onClick={() => setListOpen(false)} aria-label="Свернуть список пометок">
          Свернуть
        </button>
      </div>
      <ul>
        {[...items].reverse().map((item) => (
          <li key={item.id} className={`fm-item${item.id === focusId ? " is-focus" : ""}${item.status === "resolved" ? " is-done" : ""}`}>
            <div className="fm-sel-row">
              <button type="button" className="fm-item-title" onClick={() => show(item)} title="Показать на кадре">
                №{item.number} · <span className="mono">{refTime(item.t)}</span>
              </button>
              <span className={`fm-status fm-status--${item.status}`}>{item.status === "resolved" ? "сделано" : "открыта"}</span>
              <span className="fm-spacer" />
              <button type="button" className="btn sm ghost" onClick={() => toChat(item)} title="Плашкой в поле чата клипа">
                В чат
              </button>
              <button
                type="button"
                className="btn sm ghost"
                disabled={setStatus.isPending}
                onClick={() => setStatus.mutate({ id: item.id, status: item.status === "resolved" ? "open" : "resolved" })}
              >
                {item.status === "resolved" ? "Открыть" : "✓ Сделано"}
              </button>
              <button
                type="button"
                className="btn sm ghost"
                disabled={remove.isPending}
                aria-label={`Удалить пометки №${item.number}`}
                onClick={() => window.confirm(`Удалить пометки №${item.number}?`) && remove.mutate(item.id)}
              >
                ✕
              </button>
            </div>
            {item.comment ? <div className="fm-sel-meta">{item.comment}</div> : null}
            <div className="fm-chips">
              {item.selections.map((sel) => (
                <button
                  key={sel.id}
                  type="button"
                  className={`fm-chip fm-chip--btn${sel.status === "resolved" ? " is-done" : ""}`}
                  style={{ "--fm-c": markColor(sel.status === "resolved" ? "resolved" : "open") } as React.CSSProperties}
                  title={`${sel.note || "без просьбы"} — клик: ${sel.status === "resolved" ? "снова открыть" : "отметить сделанной"}`}
                  onClick={() =>
                    setStatus.mutate({ id: item.id, status: sel.status === "resolved" ? "open" : "resolved", labels: [sel.label] })
                  }
                >
                  {sel.status === "resolved" ? "✓ " : ""}
                  {sel.label}
                  {sel.note ? <span className="fm-chip-note">{sel.note}</span> : null}
                </button>
              ))}
            </div>
            {item.reply ? <div className="fm-sel-meta">ИИ: {item.reply}</div> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
